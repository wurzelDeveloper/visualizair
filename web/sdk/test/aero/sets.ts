import {
  Bool,
  Field,
  FixedSizeList,
  Float64,
  Int32,
  List,
  Table,
  tableToIPC,
  Utf8,
  type Vector,
  vectorFromArray,
} from 'apache-arrow';
import { AirspaceTable } from '../../src/aero/airspaceTable.ts';
import { DEFAULT_KINDS } from '../../src/aero/kinds.ts';
import { type LineKind, LineTable } from '../../src/aero/lineTable.ts';
import { ProcedureSet } from '../../src/aero/procedureSet.ts';
import { ProcedureTable } from '../../src/aero/procedureTable.ts';
import type { AeroSetInfo } from '../../src/aero/types.ts';

export type Ring = [longitude: number, latitude: number][];

/** One volume. What is not given is as for a simple control zone. */
export interface VolumeRow {
  uid: string;
  match_key?: string | null;
  name?: string;
  designator?: string | null;
  kind?: string;
  group?: string;
  icao_class?: string | null;
  covered_by?: string | null;
  lower_m?: number | null;
  upper_m?: number | null;
  lower_text?: string;
  upper_text?: string;
  lower_basis?: string;
  upper_basis?: string;
  label?: [longitude: number, latitude: number];
  /** Polygons, each with its outside first and then its holes. */
  polygons: Ring[][];
}

export const square = (west: number, south: number, size = 1): Ring => [
  [west, south],
  [west + size, south],
  [west + size, south + size],
  [west, south + size],
];

const texts = (values: (string | null)[]): Vector => vectorFromArray(values, new Utf8());
const numbers = (values: (number | null)[]): Vector => vectorFromArray(values, new Float64());
const PLACE = new FixedSizeList(2, new Field('item', new Float64()));
const RINGS = new List(new Field('item', new List(new Field('item', PLACE))));
const NUMBERS = new List(new Field('item', new Int32()));

const bytesOf = (columns: Record<string, Vector>): Uint8Array =>
  tableToIPC(new Table(columns as never), 'stream');

/** The table of airspaces as the server delivers it. */
export function airspaceBytes(rows: VolumeRow[]): Uint8Array {
  const text = (name: keyof VolumeRow, usual: string | null = null) =>
    texts(rows.map((row) => (row[name] === undefined ? usual : (row[name] as string | null))));
  const label = (axis: 0 | 1) => numbers(rows.map((row) => (row.label ?? row.polygons[0]![0]![0]!)[axis]));
  return bytesOf({
    uid: text('uid'),
    match_key: text('match_key'),
    name: text('name', 'TESTTOWN'),
    designator: text('designator'),
    kind: text('kind', 'ctr'),
    group: text('group', 'controlled'),
    activity: texts(rows.map(() => null)),
    icao_class: text('icao_class', 'D'),
    source_type: texts(rows.map(() => 'CTR')),
    activation: texts(rows.map(() => null)),
    remarks: texts(rows.map(() => null)),
    covered_by: text('covered_by'),
    lower_m: numbers(rows.map((row) => (row.lower_m === undefined ? 0 : row.lower_m))),
    upper_m: numbers(rows.map((row) => (row.upper_m === undefined ? 762 : row.upper_m))),
    lower_text: text('lower_text', 'GND'),
    upper_text: text('upper_text', '2500 ft MSL'),
    lower_basis: text('lower_basis', 'surface'),
    upper_basis: text('upper_basis', 'msl'),
    label_longitude: label(0),
    label_latitude: label(1),
    rings: vectorFromArray(
      rows.map(({ polygons }) => polygons.flat()),
      RINGS,
    ),
    ring_polygon: vectorFromArray(
      rows.map(({ polygons }) => polygons.flatMap((rings, polygon) => rings.map(() => polygon))),
      NUMBERS,
    ),
  });
}

export const airspaces = (rows: VolumeRow[], set = 'test/XX/2026-01-01'): AirspaceTable =>
  new AirspaceTable(set, airspaceBytes(rows));

/** One leg. What is not given is null, and `end` is the last place of the path. */
export interface LegRow {
  part?: number;
  part_name?: string | null;
  part_role?: string;
  part_runways?: string | null;
  type?: string | null;
  start_fix?: string | null;
  end_fix?: string | null;
  height_rule?: string | null;
  lower_text?: string | null;
  upper_text?: string | null;
  speed_text?: string | null;
  /** Of the fix at the end, for legs without a path. */
  at?: [longitude: number, latitude: number];
  /** Longitude, latitude and perhaps metres. */
  path?: number[][];
  /** Where the pieces begin, if it is cut. */
  path_starts?: number[];
  fly_over?: boolean;
  turn_speed_text?: string;
  hold_speed_text?: string;
  hold_speed_from?: 'hold' | 'leg' | 'icao';
  /** What is drawn of the path. Without it, all of it is solid. */
  lines?: { kind: Exclude<LineKind, 'turn'>; path: number[][] }[];
  /** Estimated turns at the end, each with the number of the leg in its procedure that it leads into. */
  turns?: { next: number; path: number[][] }[];
}

/** What is not given is as for a simple departure. */
export interface ProcedureRow {
  uid: string;
  name?: string;
  designator?: string | null;
  kind?: string;
  airport?: string | null;
  runways?: string | null;
  legs: LegRow[];
}

const PATHS = new List(new Field('item', PLACE));
const FLOATS = new List(new Field('item', new Float64()));

const pathsOf = (paths: number[][][]): Vector =>
  vectorFromArray(
    paths.map((path) => path.map(([x, y]) => [x!, y!])),
    PATHS,
  );
/** null if the first corner has none. */
const heightsOf = (paths: number[][][]): Vector =>
  vectorFromArray(
    paths.map((path) => ((path[0]?.length ?? 0) > 2 ? path.map((place) => place[2]!) : null)),
    FLOATS,
  );

/** The solid pieces of a path that is not cut by a turn. */
const wholeLines = ({ path = [], path_starts = [0] }: LegRow): NonNullable<LegRow['lines']> =>
  path.length === 0
    ? []
    : path_starts.map((from, i) => ({ kind: 'solid', path: path.slice(from, path_starts[i + 1]) }));

function lineBytes(rows: ProcedureRow[]): Uint8Array {
  let first = 0;
  const lines = rows.flatMap(({ legs }, procedure) => {
    const begin = first;
    first += legs.length;
    return legs.flatMap((leg, i) => [
      ...(leg.lines ?? wholeLines(leg)).map((line) => ({ ...line, procedure, leg: begin + i, next: null })),
      ...(leg.turns ?? []).map(({ next, path }) => ({
        ...{ kind: 'turn', path, procedure, leg: begin + i, next: begin + next },
      })),
    ]);
  });
  const integers = (values: (number | null)[]): Vector => vectorFromArray(values, new Int32());
  return bytesOf({
    procedure: integers(lines.map(({ procedure }) => procedure)),
    leg: integers(lines.map(({ leg }) => leg)),
    next_leg: integers(lines.map(({ next }) => next)),
    kind: texts(lines.map(({ kind }) => kind)),
    path: pathsOf(lines.map(({ path }) => path)),
    heights: heightsOf(lines.map(({ path }) => path)),
  });
}

/** The three tables of procedures as the server delivers them. */
export function procedureBytes(rows: ProcedureRow[]): {
  procedures: Uint8Array;
  legs: Uint8Array;
  lines: Uint8Array;
} {
  const usual = { name: 'TEST 1A', designator: null, kind: 'sid', airport: 'XXAA', runways: null };
  const all = rows.map((row) => ({ ...usual, ...row }));
  const nothing = texts(rows.map(() => null));
  const legs = rows.flatMap((row, procedure) =>
    row.legs.map((leg, i) => ({ leg, procedure, number: i, part: leg.part ?? 0 })),
  );
  const text = (name: keyof LegRow): Vector =>
    texts(legs.map(({ leg }) => (leg[name] as string | null) ?? null));
  const end = (axis: 0 | 1 | 2) =>
    numbers(legs.map(({ leg }) => (leg.path?.at(-1) ?? leg.at)?.[axis] ?? null));
  const integers = (values: number[]): Vector => vectorFromArray(values, new Int32());
  const none = numbers(legs.map(() => null));
  return {
    procedures: bytesOf({
      number: integers(rows.map((_, i) => i)),
      ...Object.fromEntries(
        (['uid', 'name', 'designator', 'kind', 'airport', 'runways'] as const).map((name) => [
          name,
          texts(all.map((row) => row[name])),
        ]),
      ),
      rnav: vectorFromArray(
        rows.map(() => true),
        new Bool(),
      ),
      ...{ description: nothing, remarks: nothing, incomplete: nothing, source_type: nothing },
      has_path: vectorFromArray(
        rows.map((row) => row.legs.some(({ path }) => path)),
        new Bool(),
      ),
    }),
    legs: bytesOf({
      procedure: integers(legs.map(({ procedure }) => procedure)),
      part: integers(legs.map(({ part }) => part)),
      ...{ part_name: text('part_name'), part_role: text('part_role'), part_runways: text('part_runways') },
      leg: integers(legs.map(({ number }) => number)),
      ...{ type: text('type'), start_fix: text('start_fix'), end_fix: text('end_fix') },
      ...{ longitude: end(0), latitude: end(1) },
      height_text: text('lower_text'),
      ...{ lower_text: text('lower_text'), upper_text: text('upper_text') },
      ...{ height_rule: text('height_rule'), speed_text: text('speed_text') },
      ...{ course: none, length_m: none, turn: texts(legs.map(() => null)) },
      fly_over: vectorFromArray(
        legs.map(({ leg }) => leg.fly_over ?? null),
        new Bool(),
      ),
      ...{ turn_speed_text: text('turn_speed_text'), hold_speed_text: text('hold_speed_text') },
      hold_speed_from: text('hold_speed_from'),
      remarks: texts(legs.map(() => null)),
      ...{ start_height_m: none, end_height_m: end(2) },
      path: pathsOf(legs.map(({ leg }) => leg.path ?? [])),
      path_starts: vectorFromArray(
        legs.map(({ leg }) => (leg.path ? (leg.path_starts ?? [0]) : [])),
        NUMBERS,
      ),
      heights: heightsOf(legs.map(({ leg }) => leg.path ?? [])),
    }),
    lines: lineBytes(rows),
  };
}

export function procedures(rows: ProcedureRow[], set = 'test/XX/2026-01-01'): ProcedureTable {
  const { procedures, legs } = procedureBytes(rows);
  return new ProcedureTable(set, procedures, legs);
}

export function procedureSet(rows: ProcedureRow[]): ProcedureSet {
  const table = procedures(rows);
  return new ProcedureSet(table, new LineTable(table.set, procedureBytes(rows).lines, table.legCount));
}

type Row = Record<string, string | number | boolean | null>;

/** Any other table, one object per row. */
export function tableBytes(rows: Row[]): Uint8Array {
  const names = Object.keys(rows[0]!);
  return bytesOf(
    Object.fromEntries(
      names.map((name) => {
        const values = rows.map((row) => row[name]!);
        const example = values.find((value) => value !== null);
        const type =
          typeof example === 'number'
            ? new Float64()
            : typeof example === 'boolean'
              ? new Bool()
              : new Utf8();
        return [name, vectorFromArray(values as never, type as never)];
      }),
    ),
  );
}

export function setInfo(id: string, more: Partial<AeroSetInfo> = {}): AeroSetInfo {
  const [source = '', country = '', date = ''] = id.split('/');
  return {
    ...{ id, source, country, title: `${source} ${country}`, retrieved: date, version: `v-${date}` },
    ...{
      effectiveFrom: null,
      effectiveTo: null,
      publisher: null,
      licence: null,
      attribution: null,
      terms: null,
    },
    ...{ noncommercial: null, added: false, box: null, classes: [] },
    counts: { airspaces: 1, navaids: 0, points: 0, procedures: 0, rejected: 0, warnings: 0 },
    ...{ procedures: [], pointKinds: [] },
    kinds: DEFAULT_KINDS.map((kind) => ({ kind, group: 'controlled', airspaces: 1 })),
    ...more,
  };
}
