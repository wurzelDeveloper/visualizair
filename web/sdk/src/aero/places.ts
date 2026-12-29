import type { ResolvedStyle } from '../types.ts';
import { plain } from './airspaceSet.ts';
import type { LabelBoard, Projection } from './board.ts';
import { Columns } from './columns.ts';
import { POINT_KINDS } from './kinds.ts';
import { type Piece, rgb } from './labels.ts';
import type { Region } from './region.ts';
import type { PlacedSymbol, SymbolName } from './symbols.ts';
import type { AirportPlace, PointKind, PointPlace } from './types.ts';

/** How the places of one kind look. */
interface Look {
  symbol: SymbolName;
  /** Pixels, with the empty edge around the symbol. */
  size: number;
  /** From this zoom level on the symbol is shown, and from that one its name. */
  from: number;
  named: number;
  /** So many zoom levels after its name comes its second line. */
  details?: number;
}

/** For those that do not say it themselves. */
const DETAILS = 3;

/** Symbols with names, those in front first. */
export class Places {
  /** Longitude, latitude, longitude, ... */
  protected readonly places: Float64Array;
  private readonly looks: (Look | undefined)[];
  private readonly order: Uint32Array;
  private readonly lines: (row: number) => (string | null)[];

  /** `order` are the rows. `lines` gives the text of one: its second line is only for closer views. */
  constructor(
    places: Float64Array,
    order: Uint32Array,
    looks: (Look | undefined)[],
    lines: (row: number) => (string | null)[],
  ) {
    this.places = places;
    this.order = order;
    this.looks = looks;
    this.lines = lines;
  }

  /** What a region shows. `isWanted` leaves out rows. */
  choose(
    region: Region,
    board: LabelBoard,
    style: ResolvedStyle,
    isWanted: (row: number) => boolean = () => true,
  ): { symbols: PlacedSymbol[]; pieces: Piece[] } {
    const size = style.airspaces.label_size;
    const color = rgb(String(style.page.text));
    const symbols: PlacedSymbol[] = [];
    const pieces: Piece[] = [];
    for (const row of this.order) {
      const look = this.looks[row];
      if (!look || look.from > region.zoom || !isWanted(row)) continue;
      const [longitude, latitude] = [this.places[2 * row]!, this.places[2 * row + 1]!];
      if (!region.contains(longitude, latitude)) continue;
      const place = board.place(longitude, latitude, 0);
      if (!place) continue;
      symbols.push({ at: [longitude, latitude], symbol: look.symbol, size: look.size });
      if (look.named > region.zoom) continue;
      const lines = this.lines(row)
        .slice(0, region.zoom >= look.named + (look.details ?? DETAILS) ? 2 : 1)
        .filter((line) => line !== null);
      const width = Math.max(0, ...lines.map((line) => line.length)) * size * 0.66;
      const [x, y] = place;
      const left = 0.34 * look.size + 2;
      const half = 0.6 * size;
      const bottom = y + half * (2 * lines.length - 1);
      if (width === 0 || !board.take(x + left, y - half, x + left + width, bottom)) continue;
      lines.forEach((text, i) =>
        pieces.push({
          ...{ at: [longitude, latitude, 0], text, offset: [left, 1.2 * size * i], align: 'start' },
          ...{ size: i === 0 ? size : 0.9 * size, color },
        }),
      );
    }
    return { symbols, pieces };
  }

  /** Rows whose symbol is at a place of the screen, the nearest first. */
  at(
    x: number,
    y: number,
    screen: Projection,
    zoom: number,
    isWanted: (row: number) => boolean,
  ): { row: number; distance: number }[] {
    const found: { row: number; distance: number }[] = [];
    for (const row of this.order) {
      const look = this.looks[row];
      if (!look || look.from > zoom || !isWanted(row)) continue;
      const place = screen(this.places[2 * row]!, this.places[2 * row + 1]!, 0);
      const distance = place ? Math.hypot(place[0] - x, place[1] - y) : Infinity;
      if (distance <= look.size / 2) found.push({ row, distance });
    }
    return found.sort((a, b) => a.distance - b.distance);
  }
}

const AIRPORTS: Record<string, Look> = {
  large: { symbol: 'airport', size: 26, from: 4.5, named: 5.5 },
  medium: { symbol: 'airport', size: 22, from: 6.5, named: 7.5 },
  small: { symbol: 'airfield', size: 18, from: 8.5, named: 9.5 },
  heliport: { symbol: 'heliport', size: 18, from: 11, named: 12 },
  seaplane: { symbol: 'airfield', size: 18, from: 11, named: 12 },
};
/** In this order they get a name and are found. */
const AIRPORT_KINDS = ['large', 'medium', 'small', 'seaplane', 'heliport', 'balloonport'];

/** The bundled list of airports. */
export class Airports extends Places {
  private readonly columns: Columns;
  private readonly ranked: Uint32Array;
  private searched: string[] | null = null;
  private rows: Map<string, number> | null = null;

  constructor(bytes: Uint8Array) {
    const columns = new Columns('Airports', bytes);
    const kinds = columns.text('kind');
    const rank = kinds.map((kind) => AIRPORT_KINDS.indexOf(kind!) >>> 0); // others last
    const ranked = Uint32Array.from(kinds, (_, row) => row).sort((a, b) => rank[a]! - rank[b]! || a - b);
    const [codes, names] = [columns.text('airport'), columns.text('name')];
    super(
      columns.places('longitude', 'latitude'),
      ranked,
      kinds.map((kind) => AIRPORTS[kind!]),
      // Fields without a code have one that somebody made up, such as "DE-0132".
      (row) => (codes[row]!.includes('-') ? [names[row]!] : [codes[row]!, names[row]!]),
    );
    this.columns = columns;
    this.ranked = ranked;
  }

  find(text: string, limit: number): AirportPlace[] {
    const wanted = text.trim().toLowerCase();
    if (wanted === '') return [];
    const { columns } = this;
    this.searched ??= columns.text('airport').map((code, row) =>
      [code, columns.text('iata')[row], columns.text('name')[row], columns.text('municipality')[row]]
        .map((word) => word ?? '')
        .join('\n')
        .toLowerCase(),
    );
    const found: { row: number; quality: number }[] = [];
    for (const row of this.ranked) {
      const place = this.searched[row]!.indexOf(wanted);
      if (place < 0) continue;
      // A code first, then a name or town that begins with the text, then the rest.
      const [code, iata] = this.searched[row]!.split('\n', 2);
      const isWord = place === 0 || /[^\p{L}\d]/u.test(this.searched[row]![place - 1]!);
      found.push({ row, quality: wanted === code || wanted === iata ? 0 : isWord ? 1 : 2 });
    }
    found.sort((a, b) => a.quality - b.quality);
    return found.slice(0, limit).map(({ row }) => this.place(row));
  }

  byCode(code: string): AirportPlace | null {
    this.rows ??= new Map(this.columns.text('airport').map((other, row) => [other!, row]));
    const row = this.rows.get(code);
    return row === undefined ? null : this.place(row);
  }

  private place(row: number): AirportPlace {
    const { columns, places } = this;
    return {
      code: columns.text('airport')[row]!,
      name: columns.text('name')[row] ?? '',
      municipality: columns.text('municipality')[row] ?? null,
      longitude: places[2 * row]!,
      latitude: places[2 * row + 1]!,
    };
  }
}

const VOR = { size: 24, from: 6.5, named: 7.5 };
const BEACON = { size: 22, from: 7.5, named: 8.5 };
const NAVAIDS: Record<string, Look> = {
  vor: { ...VOR, symbol: 'vor' },
  vor_dme: { ...VOR, symbol: 'vor_dme' },
  vortac: { ...VOR, symbol: 'vor_dme' },
  tacan: { ...VOR, symbol: 'tacan' },
  dme: { ...BEACON, symbol: 'dme' },
  ndb: { ...BEACON, symbol: 'ndb' },
  ndb_dme: { ...BEACON, symbol: 'ndb' },
};
/** Parts of an instrument landing system: they lie on the airport. */
const OTHER_NAVAID: Look = { symbol: 'beacon', size: 16, from: 10.5, named: 11.5 };

export function navaids(set: string, bytes: Uint8Array): Places {
  const columns = new Columns(`Navaids of ${set}`, bytes);
  const [idents, frequencies] = [columns.text('ident'), columns.text('frequency')];
  return new Places(
    columns.places('longitude', 'latitude'),
    Uint32Array.from(idents, (_, row) => row),
    columns.text('kind').map((kind) => NAVAIDS[kind!] ?? OTHER_NAVAID),
    (row) => [idents[row] ?? columns.text('name')[row]!, frequencies[row]!],
  );
}

/** VFR reporting points are few and what a pilot steers by. Of the others there are thousands. */
const VFR = { size: 18, from: 8, named: 9, details: 1.5 };
const WAYPOINT = { size: 15, from: 9.5, named: 10.5 };
const POINT: Look = { symbol: 'dot', size: 14, from: 10.5, named: 11.5 };

/** Named points: for flights by instruments, for VFR, and others. */
export class Points extends Places {
  /** Whether one has to report at the points for VFR: each answer that occurs, null if the source gives none. */
  readonly reports: ReadonlySet<boolean | null>;
  private readonly set: string;
  private readonly columns: Columns;
  private readonly kinds: PointKind[];
  private readonly compulsory: (boolean | null)[];
  private searched: string[][] | null = null;

  constructor(set: string, bytes: Uint8Array) {
    const columns = new Columns(`Points of ${set}`, bytes);
    const [names, idents, airports] = ['name', 'ident', 'airports'].map((name) => columns.text(name));
    const kinds = columns.text('kind') as PointKind[];
    const compulsory = columns.answers('compulsory');
    const look = (kind: PointKind, row: number): Look => {
      if (kind === 'vfr') return { ...VFR, symbol: vfrSymbol(compulsory[row]!) };
      if (kind === 'ifr')
        return { ...WAYPOINT, symbol: compulsory[row] ? 'compulsory_waypoint' : 'waypoint' };
      return POINT;
    };
    const rank = (row: number): number =>
      2 * POINT_KINDS.indexOf(kinds[row]!) - (compulsory[row] === true ? 1 : 0);
    super(
      columns.places('longitude', 'latitude'),
      Uint32Array.from(kinds, (_, row) => row).sort((a, b) => rank(a) - rank(b) || a - b),
      kinds.map(look),
      (row) => {
        const name = names![row] ?? idents![row]!;
        const airport = kinds[row] === 'vfr' ? airports![row]! : null;
        // Some sources say "EDXX NOVEMBER 1".
        const isInName = airport !== null && name.startsWith(`${airport} `);
        return [isInName ? name.slice(airport.length + 1) : name, airport?.replaceAll('/', ', ') ?? null];
      },
    );
    this.set = set;
    this.columns = columns;
    this.kinds = kinds;
    this.compulsory = compulsory;
    this.reports = new Set(compulsory.filter((_, row) => kinds[row] === 'vfr'));
  }

  ofKinds(kinds: readonly PointKind[]): (row: number) => boolean {
    return (row) => kinds.includes(this.kinds[row]!);
  }

  point(row: number): PointPlace {
    const text = (name: string): string | null => this.columns.text(name)[row] ?? null;
    return {
      ...{ set: this.set, uid: text('uid') ?? String(row), name: text('name') ?? text('ident') ?? '' },
      ...{ ident: text('ident'), kind: this.kinds[row]!, compulsory: this.compulsory[row]! },
      ...{ airports: text('airports')?.split('/') ?? [], remarks: text('remarks') },
      ...{ longitude: this.places[2 * row]!, latitude: this.places[2 * row + 1]! },
    };
  }

  /** Points with all words in name, short name or airports. A lower `quality` fits better. */
  find(text: string): { row: number; quality: number }[] {
    const whole = plain(text);
    const words = text.split(/\s+/).map(plain).filter(Boolean);
    if (whole === '') return [];
    const [names, idents, airports] = ['name', 'ident', 'airports'].map((name) => this.columns.text(name));
    this.searched ??= names!.map((name, row) => [plain(name), plain(idents![row]), plain(airports![row])]);
    return this.searched.flatMap((texts, row) => {
      const has = (part: string): boolean => texts.some((entry) => entry.includes(part));
      if (!has(whole) && !words.every(has)) return [];
      const [name = '', ident] = texts;
      const quality = name === whole || ident === whole ? 0 : name.startsWith(whole) ? 1 : 2;
      return [{ row, quality: 3 * quality + POINT_KINDS.indexOf(this.kinds[row]!) }];
    });
  }
}

/** Filled where every flight has to report, open where only on request. */
const vfrSymbol = (compulsory: boolean | null): SymbolName =>
  compulsory === null ? 'vfr_point' : compulsory ? 'compulsory' : 'report';
