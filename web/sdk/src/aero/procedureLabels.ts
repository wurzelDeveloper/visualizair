import type { ResolvedStyle, Rgb } from '../types.ts';
import type { LabelBoard } from './board.ts';
import { isHold } from './kinds.ts';
import { LETTER, LINE, type Piece, rgb } from './labels.ts';
import { type ProcedureSet, procedureColor } from './procedureSet.ts';
import type { Place } from './procedureTable.ts';
import type { Region } from './region.ts';
import type { PlacedSymbol } from './symbols.ts';
import type { LegRule, ProcedureKind } from './types.ts';

interface Room {
  style: ResolvedStyle;
  region: Region;
  board: LabelBoard;
}

interface Chosen {
  symbols: PlacedSymbol[];
  pieces: Piece[];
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
/** Pixels from a fix to its name, and from one in a circle, which is wider around a navaid. */
const AWAY = 9;
const AWAY_FROM_CIRCLE = 14;
/** Pixels of the symbol of a fix, with the empty edge around it. A dot is for those of which nothing is known. */
const FIX_SIZE = 20;
const DOT_SIZE = 16;
/** The circle of a fly-over fix around the symbol of a navaid. */
const RING_SIZE = 34;
/** Degrees of latitude, about 100 m, in which a fix and a point of a set are the same: they may come from two sources. */
const SAME_PLACE = 0.001;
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
  isClear: IsClear = () => true,
): Piece[] {
  const { table, paths } = set;
  const text = table.names[procedure]!;
  const kind = table.kinds[procedure]!;
  const size = style.procedures.label_size;
  const width = text.length * size * LETTER;
  const lines = set.flownLinesOf(procedure);
  const lengths = lines.map((line) => paths.lengthOf(line));
  const whole = lengths.reduce((sum, length) => sum + length, 0);
  const pixels = whole * 2 ** region.zoom;
  if (width === 0 || pixels < roomy * width) return [];
  const color = readable(procedureColor(style, kind), style);
  const pieceAt = (spot: number, isWanted: IsClear): Piece | null => {
    let rest = spot * whole;
    let i = 0;
    while (i < lines.length - 1 && rest > lengths[i]!) rest -= lengths[i++]!;
    const at = paths.placeOn(lines[i]!, lengths[i]! > 0 ? rest / lengths[i]! : 0);
    const place = region.contains(at[0], at[1]) ? board.place(...at) : null;
    if (!place) return null;
    const [x, y] = place;
    const [half, up] = [0.5 * width + MARGIN[0], 0.5 * LINE * size + MARGIN[1]];
    const box = [x - half, y - up, x + half, y + up] as const;
    if (!isWanted(box) || !board.take(...box)) return null;
    return { at, text, offset: [0, 0], align: 'middle', size, color };
  };
  const firstOf = (spots: readonly number[]): Piece[] => {
    for (const isWanted of [isClear, () => true])
      for (const spot of spots) {
        const piece = pieceAt(spot, isWanted);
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
  at: Place;
  name: string | null;
  height: string | null;
  speed: string | null;
  /** null: the source does not say. */
  flyOver: boolean | null;
  /** Whether a line leads to it. Parts repeat a fix at their beginning, and some files contradict themselves there. */
  isReached: boolean;
}

/** The selected procedure: its name, and its fixes with heights and speeds. */
export function selectedLabels(set: ProcedureSet, procedure: number, room: Room): Chosen {
  const { style, region, board } = room;
  const isClear = clearOfTurns(set, procedure, room);
  const pieces = namesOnLine(set, procedure, room, 1, isClear);
  const symbols: PlacedSymbol[] = [];
  const size = style.procedures.label_size;
  const color = rgb(String(style.page.text));
  for (const { at, name, height, speed, flyOver } of fixesOf(set, set.legsOf(procedure))) {
    const place = region.contains(at[0], at[1]) ? board.place(...at) : null;
    if (!place) continue;
    if (flyOver === null) symbols.push({ at, symbol: 'dot', size: DOT_SIZE });
    else symbols.push({ at, symbol: flyOver ? 'fly_over' : 'waypoint', size: FIX_SIZE });
    const lines = [name, height, speed].filter((line) => line !== null);
    // If there is no room for all of it, the name alone may find some.
    const spotFor = (some: string[]) =>
      freeSpot(board, place, flyOver ? AWAY_FROM_CIRCLE : AWAY, some, size, isClear);
    const spot = spotFor(lines) ?? spotFor(lines.slice(0, 1));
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

/** Left, top, right and bottom in pixels. */
type Box = readonly [left: number, top: number, right: number, bottom: number];
/** Whether nothing in a box would be covered that has to be seen. */
type IsClear = (box: Box) => boolean;

/** Clear are the estimated turns of a procedure, the dotted corners beside them and its holds: a name would hide them. */
function clearOfTurns(set: ProcedureSet, procedure: number, { board }: Room): IsClear {
  const { lines, paths } = set;
  const edges: Edge[] = [];
  for (const line of set.linesOf(procedure)) {
    if (lines.kinds[line] === 'solid') continue;
    let old: Edge[0] | null = null;
    for (let i = lines.firstCorner[line]!; i < lines.firstCorner[line + 1]!; i++) {
      const place = board.place(lines.corners[2 * i]!, lines.corners[2 * i + 1]!, paths.heights[i]!);
      if (old && place) edges.push([old, place]);
      old = place;
    }
  }
  return (box) => !edges.some((edge) => crosses(edge, box));
}

type Edge = readonly [from: readonly [x: number, y: number], to: readonly [x: number, y: number]];

/** Whether a part of an edge is in a box. */
function crosses([from, to]: Edge, [left, top, right, bottom]: Box): boolean {
  let [enters, leaves] = [0, 1];
  for (const [axis, low, high] of [
    [0, left, right],
    [1, top, bottom],
  ] as const) {
    const step = to[axis] - from[axis];
    if (step === 0 && (from[axis] < low || from[axis] > high)) return false;
    if (step === 0) continue;
    const [a, b] = [(low - from[axis]) / step, (high - from[axis]) / step];
    enters = Math.max(enters, Math.min(a, b));
    leaves = Math.min(leaves, Math.max(a, b));
  }
  return enters <= leaves;
}

/**
 * The fixes of the selected procedure, and the points and navaids of the sets. Where a fix lies at the place of another one,
 * there is one symbol and one name: those of the fix, but the symbol of the point if nothing is known of the fix. A navaid
 * keeps its symbol, as on charts, and has a circle around it if one has to fly over it.
 */
export function mergedPlaces(fixes: Chosen, points: Chosen, navaids: Chosen): Chosen {
  const at = <T extends { at: PlacedSymbol['at'] }>(entries: T[], place: { at: PlacedSymbol['at'] }) =>
    entries.find((entry) => isSamePlace(entry.at, place.at));
  const isElsewhere = (place: { at: PlacedSymbol['at'] }): boolean => !at(fixes.symbols, place);
  return {
    symbols: [
      ...navaids.symbols.map((navaid) => ({ ...navaid, at: at(fixes.symbols, navaid)?.at ?? navaid.at })),
      ...fixes.symbols.flatMap((fix): PlacedSymbol[] => {
        if (at(navaids.symbols, fix))
          return fix.symbol === 'fly_over' ? [{ ...fix, symbol: 'ring', size: RING_SIZE }] : [];
        const point = fix.symbol === 'dot' ? at(points.symbols, fix) : undefined;
        return [point ? { ...point, at: fix.at } : fix];
      }),
      ...points.symbols.filter(isElsewhere),
    ],
    pieces: [
      ...fixes.pieces,
      ...[...navaids.pieces, ...points.pieces].filter((place) => !at(fixes.pieces, place)),
    ],
  };
}

function isSamePlace([x, y]: PlacedSymbol['at'], [otherX, otherY]: PlacedSymbol['at']): boolean {
  const across = Math.abs(x - otherX) * Math.cos((y * Math.PI) / 180);
  return Math.abs(y - otherY) < SAME_PLACE && across < SAME_PLACE;
}

/**
 * Beside, above or below a place or in between, wherever there is room, first where it is clear. `x` and `y` are for the first
 * line.
 */
function freeSpot(
  board: LabelBoard,
  [x, y]: readonly [number, number],
  away: number,
  lines: string[],
  size: number,
  isClear: IsClear,
): { x: number; y: number; align: Piece['align']; lines: number } | null {
  if (lines.length === 0) return null;
  const width = Math.max(...lines.map((line) => line.length)) * size * LETTER;
  const height = lines.length * LINE * size;
  const middle = -0.5 * height;
  const aside = 0.7 * away;
  const spots = [
    { left: away, top: middle, align: 'start' },
    { left: -away - width, top: middle, align: 'end' },
    { left: -width / 2, top: -away - height, align: 'middle' },
    { left: -width / 2, top: away, align: 'middle' },
    { left: aside, top: aside, align: 'start' },
    { left: -aside - width, top: aside, align: 'end' },
    { left: aside, top: -aside - height, align: 'start' },
    { left: -aside - width, top: -aside - height, align: 'end' },
  ] as const;
  const placed = spots.map((spot) => {
    const box: Box = [x + spot.left, y + spot.top, x + spot.left + width, y + spot.top + height];
    return { ...spot, box, isClear: isClear(box) };
  });
  for (const { left, top, align, box } of placed.sort((a, b) => Number(b.isClear) - Number(a.isClear))) {
    if (!board.take(...box)) continue;
    const at = align === 'start' ? left : align === 'end' ? left + width : 0;
    return { x: at, y: top + 0.5 * LINE * size, align, lines: lines.length };
  }
  return null;
}

/** Each fix once, although one leg ends where the next one begins, and parts share their fixes. */
export function fixesOf({ table }: ProcedureSet, legs: readonly number[]): Fix[] {
  const { fixes, endHeights, flyOver } = table;
  const [types, starts, ends, lower, upper, rules, speeds] = [
    ...['type', 'start_fix', 'end_fix', 'lower_text', 'upper_text', 'height_rule', 'speed_text'],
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
    if (known.flyOver === null || (fix.isReached && !known.isReached && fix.flyOver !== null))
      [known.flyOver, known.isReached] = [fix.flyOver, fix.isReached];
    // Where one of several lines leads over it, that is the stricter word.
    else if (fix.isReached === known.isReached) known.flyOver ||= fix.flyOver ?? false;
  };
  for (const leg of legs) {
    if (table.isDrawn(leg) && starts![leg] !== null)
      add({
        at: table.placesOf(leg)[0]!,
        ...{ name: starts![leg]!, height: null, speed: null, flyOver: null, isReached: false },
      });
    const height = heightLabel(rules![leg] as LegRule | null, lower![leg]!, upper![leg]!);
    // The end of a leg that is no fix is only worth a word if something happens there.
    if (ends![leg] === null && height === null) continue;
    add({
      at: [fixes[2 * leg]!, fixes[2 * leg + 1]!, endHeights[leg]!],
      ...{ name: ends![leg]!, height },
      // That of a hold is only for those who wait there. The card has it.
      speed: isHold(types![leg]!) ? null : speeds![leg]!,
      ...{ flyOver: flyOver[leg]!, isReached: table.isDrawn(leg) },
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
