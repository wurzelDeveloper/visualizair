import type { ResolvedStyle, Rgb } from '../types.ts';
import type { LabelBoard } from './board.ts';
import { LETTER, LINE, type Piece, rgb } from './labels.ts';
import { type ProcedureSet, procedureColor } from './procedureSet.ts';
import type { Region } from './region.ts';
import type { PlacedSymbol } from './symbols.ts';
import type { LegRule, ProcedureKind } from './types.ts';

interface Room {
  style: ResolvedStyle;
  region: Region;
  board: LabelBoard;
}

/** Before that the names of an airport would cover the lines. Those that pilots fly by sight are shorter and fewer. */
const NAMES_FROM: Record<ProcedureKind, number> = { sid: 9, star: 9, approach: 9, vfr_route: 8, other: 8 };
/** The same if only few are on the map. At this level those of one airport fit into the picture. */
const NAMES_OF_FEW_FROM = 8;
/** So many times the length of its name a procedure must have on the map. */
const ROOMY = 3;
/** On a long way the name stands again after so many pixels, or it would not be in the picture. */
const AGAIN = 900;
/** Pixels beside a name, and above and below it. */
const MARGIN = [8, 4] as const;
/** Pixels from a fix to its name. */
const AWAY = 9;
/** Pixels of the symbol of a fix, with the empty edge around it. */
const FIX_SIZE = 16;
/** In this order they get their names. */
const NAMED: readonly ProcedureKind[] = ['vfr_route', 'other', 'star', 'sid', 'approach'];
/**
 * Where a name may stand, as parts of the way. Departures are apart from each other at their end, arrivals and approaches
 * at their beginning.
 */
const SPOTS: Record<ProcedureKind, readonly number[]> = {
  sid: [0.8, 0.9, 0.65, 0.5],
  star: [0.2, 0.1, 0.35, 0.5],
  approach: [0.1, 0.25],
  vfr_route: [0.5, 0.35, 0.65],
  other: [0.5, 0.35, 0.65],
};

/** The names of the procedures on their lines, where there is room. */
export function procedureNames(set: ProcedureSet, room: Room, isFew = false): Piece[] {
  return NAMED.filter((kind) => room.region.zoom >= (isFew ? NAMES_OF_FEW_FROM : NAMES_FROM[kind]))
    .flatMap((kind) => set.shown(kind))
    .flatMap((i) => namesOnLine(set, i, room, ROOMY));
}

function namesOnLine(
  set: ProcedureSet,
  procedure: number,
  { style, region, board }: Room,
  roomy: number,
): Piece[] {
  const { table, paths } = set;
  const text = table.names[procedure]!;
  const kind = table.kinds[procedure]!;
  const size = style.procedures.label_size;
  const width = text.length * size * LETTER;
  const legs = set.drawnLegsOf(procedure);
  const lengths = legs.map((leg) => paths.lengthOf(leg));
  const whole = lengths.reduce((sum, length) => sum + length, 0);
  const pixels = whole * 2 ** region.zoom;
  if (width === 0 || pixels < roomy * width) return [];
  const color = readable(procedureColor(style, kind), style);
  const pieceAt = (spot: number): Piece | null => {
    let rest = spot * whole;
    let i = 0;
    while (i < legs.length - 1 && rest > lengths[i]!) rest -= lengths[i++]!;
    const at = paths.placeOn(legs[i]!, lengths[i]! > 0 ? rest / lengths[i]! : 0);
    const place = region.contains(at[0], at[1]) ? board.place(...at) : null;
    if (!place) return null;
    const [x, y] = place;
    const [half, up] = [0.5 * width + MARGIN[0], 0.5 * LINE * size + MARGIN[1]];
    if (!board.take(x - half, y - up, x + half, y + up)) return null;
    return { at, text, offset: [0, 0], align: 'middle', size, color };
  };
  const firstOf = (spots: readonly number[]): Piece[] => {
    for (const spot of spots) {
      const piece = pieceAt(spot);
      if (piece) return [piece];
    }
    return [];
  };
  const stretches = Math.round(pixels / AGAIN);
  if (stretches < 2) return firstOf(SPOTS[kind] ?? SPOTS.other);
  return Array.from({ length: stretches }, (_, i) =>
    firstOf(SPOTS.other.map((spot) => (i + spot) / stretches)),
  ).flat();
}

/** A colour for letters, which are thinner than lines: nearer to that of the texts. */
function readable(color: string, { page }: ResolvedStyle): Rgb {
  const ink = rgb(String(page.text));
  return rgb(color).map((value, i) => Math.round(0.65 * value + 0.35 * ink[i]!)) as Rgb;
}

interface Fix {
  at: [longitude: number, latitude: number, metres: number];
  name: string | null;
  height: string | null;
  speed: string | null;
}

/** The selected procedure: its name, and its fixes with heights and speeds. */
export function selectedLabels(
  set: ProcedureSet,
  procedure: number,
  room: Room,
): { symbols: PlacedSymbol[]; pieces: Piece[] } {
  const { style, region, board } = room;
  const pieces = namesOnLine(set, procedure, room, 1);
  const symbols: PlacedSymbol[] = [];
  const size = style.procedures.label_size;
  const color = rgb(String(style.page.text));
  for (const { at, name, height, speed } of fixesOf(set, set.legsOf(procedure))) {
    const place = region.contains(at[0], at[1]) ? board.place(...at) : null;
    if (!place) continue;
    symbols.push({ at, symbol: 'dot', size: FIX_SIZE });
    const lines = [name, height, speed].filter((line) => line !== null);
    // If there is no room for all of it, the name alone may find some.
    const spot = freeSpot(board, place, lines, size) ?? freeSpot(board, place, lines.slice(0, 1), size);
    if (!spot) continue;
    lines.slice(0, spot.lines).forEach((text, i) =>
      pieces.push({
        ...{ at, text, offset: [spot.x, spot.y + i * LINE * size], align: spot.align },
        ...{ size: i === 0 ? size : 0.9 * size, color },
      }),
    );
  }
  return { symbols, pieces };
}

/** Beside, above or below a place, wherever there is room. `x` and `y` are for the first line. */
function freeSpot(
  board: LabelBoard,
  [x, y]: readonly [number, number],
  lines: string[],
  size: number,
): { x: number; y: number; align: Piece['align']; lines: number } | null {
  if (lines.length === 0) return null;
  const width = Math.max(...lines.map((line) => line.length)) * size * LETTER;
  const height = lines.length * LINE * size;
  const middle = -0.5 * height;
  const spots = [
    { left: AWAY, top: middle, align: 'start' },
    { left: -AWAY - width, top: middle, align: 'end' },
    { left: -width / 2, top: -AWAY - height, align: 'middle' },
    { left: -width / 2, top: AWAY, align: 'middle' },
  ] as const;
  for (const { left, top, align } of spots) {
    if (!board.take(x + left, y + top, x + left + width, y + top + height)) continue;
    const at = align === 'start' ? left : align === 'end' ? left + width : 0;
    return { x: at, y: top + 0.5 * LINE * size, align, lines: lines.length };
  }
  return null;
}

/** Each fix once, although one leg ends where the next one begins, and parts share their fixes. */
export function fixesOf({ table, paths }: ProcedureSet, legs: readonly number[]): Fix[] {
  const { fixes, corners, firstCorner, endHeights } = table;
  const [starts, ends, lower, upper, rules, speeds] = [
    ...['start_fix', 'end_fix', 'lower_text', 'upper_text', 'height_rule', 'speed_text'],
  ].map((name) => table.legTexts(name)) as (string | null)[][];
  const found = new Map<string, Fix>();
  const add = (fix: Fix): void => {
    if (!Number.isFinite(fix.at[0]) || !Number.isFinite(fix.at[1])) return;
    if (!Number.isFinite(fix.at[2]) || fix.at[2] < 0) fix.at[2] = 0;
    const key = fix.name ?? fix.at.map((value) => value.toFixed(4)).join();
    const known = found.get(key);
    if (!known) return void found.set(key, fix);
    // What is known of a height goes together with the place of that height.
    if (known.height === null && fix.height !== null) known.at = fix.at;
    known.height ??= fix.height;
    known.speed ??= fix.speed;
  };
  for (const leg of legs) {
    const first = firstCorner[leg]!;
    if (table.isDrawn(leg) && starts![leg] !== null)
      add({
        at: [corners[2 * first]!, corners[2 * first + 1]!, paths.heights[first]!],
        ...{ name: starts![leg]!, height: null, speed: null },
      });
    const height = heightLabel(rules![leg] as LegRule | null, lower![leg]!, upper![leg]!);
    // The end of a leg that is no fix is only worth a word if something happens there.
    if (ends![leg] === null && height === null) continue;
    add({
      at: [fixes[2 * leg]!, fixes[2 * leg + 1]!, endHeights[leg]!],
      ...{ name: ends![leg]!, height, speed: speeds![leg]! },
    });
  }
  return [...found.values()];
}

/** "≥ 4000 ft". Without a rule the publisher has only calculated it, see `LegRule`: "calculated 4000 ft". */
export function heightLabel(rule: LegRule | null, lower: string | null, upper: string | null): string | null {
  const [low, high] = [lower, upper].map((text) => text?.replace(/ MSL$/, '') ?? null);
  const one = low ?? high;
  if (!one) return null;
  if (rule === 'between' && low && high) return `${low} to ${high}`;
  if (rule === 'at_or_above') return `≥ ${one}`;
  if (rule === 'at_or_below') return `≤ ${high ?? one}`;
  return rule === null ? `calculated ${one}` : one;
}
