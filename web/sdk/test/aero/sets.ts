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
    counts: { airspaces: 1, navaids: 0, points: 0, rejected: 0, warnings: 0 },
    kinds: DEFAULT_KINDS.map((kind) => ({ kind, group: 'controlled', airspaces: 1 })),
    ...more,
  };
}
