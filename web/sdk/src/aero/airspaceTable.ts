import type { Data } from 'apache-arrow';
import { Columns } from './columns.ts';
import type { Airspace, AirspaceGroup, AirspaceRef, LimitBasis } from './types.ts';

type Texts = (string | null)[];

/** The airspaces of one set. Each row is a volume; those of one airspace follow each other. */
export class AirspaceTable {
  /** Id of the set. */
  readonly set: string;
  readonly rows: number;
  /** Row of the first volume of each airspace, and the number of rows at the end. */
  readonly firstRow: Int32Array;
  /** Number of the airspace of each row, counted from 0. */
  readonly airspaceOf: Int32Array;
  /** Longitude and latitude of all corners. A ring does not repeat its first corner. */
  readonly corners: Float64Array;
  /** First corner of each ring, and the number of corners at the end. */
  readonly ringStart: Int32Array;
  /** First ring of each row, and the number of rings at the end. */
  readonly rowRings: Int32Array;
  /** Number of the polygon of each ring in its row. The first ring of a polygon is its outside, the others are holes. */
  readonly ringPolygon: Int32Array;
  readonly kinds: string[];
  readonly groups: AirspaceGroup[];
  readonly classes: Texts;
  /** In metres. NaN: unlimited, or not published. */
  readonly lower: Float64Array;
  readonly upper: Float64Array;
  /** Longitude and latitude of a place inside each volume. */
  readonly labelPlaces: Float64Array;
  /** For each airspace the number of the one that is shown instead, or -1. */
  readonly coveredBy: Int32Array;

  private readonly columns: Columns;
  private readonly byUid = new Map<string, number>();

  constructor(set: string, bytes: Uint8Array) {
    const columns = new Columns(`Airspaces of ${set}`, bytes);
    this.set = set;
    this.columns = columns;
    this.rows = columns.rows;
    const rings = columns.data('rings');
    const perRing = rings?.children[0];
    this.rowRings = offsets(rings, this.rows);
    this.ringStart = offsets(perRing, perRing?.length ?? 0);
    this.corners = (perRing?.children[0]?.children[0]?.values ?? new Float64Array()) as Float64Array;
    this.ringPolygon = (columns.data('ring_polygon')?.children[0]?.values ?? new Int32Array()) as Int32Array;
    this.kinds = columns.text('kind') as string[];
    this.groups = columns.text('group') as AirspaceGroup[];
    this.classes = columns.text('icao_class');
    this.lower = columns.numbers('lower_m');
    this.upper = columns.numbers('upper_m');
    this.labelPlaces = columns.places('label_longitude', 'label_latitude');

    const uids = this.column('uid');
    const first: number[] = [];
    this.airspaceOf = new Int32Array(this.rows);
    for (let row = 0; row < this.rows; row++) {
      if (row === 0 || uids[row] !== uids[row - 1]) {
        this.byUid.set(uids[row]!, first.length);
        first.push(row);
      }
      this.airspaceOf[row] = first.length - 1;
    }
    this.firstRow = Int32Array.from([...first, this.rows]);
    const covered = this.column('covered_by');
    this.coveredBy = Int32Array.from(first, (row) => this.byUid.get(covered[row] ?? '') ?? -1);
  }

  /** Number of airspaces. */
  get length(): number {
    return this.firstRow.length - 1;
  }

  /** One text per row. */
  column(name: string): Texts {
    return this.columns.text(name);
  }

  /** A plain area, as users draw them: of no kind and without any height. */
  isPlain(row: number): boolean {
    const isMissing = (side: string): boolean => this.column(`${side}_basis`)[row] === 'missing';
    return this.groups[row] === 'other' && isMissing('lower') && isMissing('upper');
  }

  /**
   * The airspace that a reference means, or -1. Some sources number their airspaces anew with every date. Then it is the
   * one with the same key, and if there is no key, the only one with the same name.
   */
  indexOf(ref: Omit<AirspaceRef, 'set'>): number {
    const index = this.byUid.get(ref.uid);
    if (index !== undefined) return index;
    const [column, wanted] = ref.matchKey ? ['match_key', ref.matchKey] : ['name', ref.name];
    const values = this.column(column);
    const found = Array.from({ length: this.length }, (_, i) => i).filter(
      (i) => values[this.firstRow[i]!] === wanted,
    );
    return found.length === 1 ? found[0]! : -1;
  }

  airspace(index: number): Airspace {
    const row = this.firstRow[index]!;
    const text = (name: string, at = row): string | null => this.column(name)[at] ?? null;
    const limit = (side: 'lower' | 'upper', at: number) => {
      const metres = this[side][at]!;
      return {
        metres: Number.isNaN(metres) ? null : metres,
        text: text(`${side}_text`, at) ?? '',
        basis: text(`${side}_basis`, at) as LimitBasis,
      };
    };
    const name = text('name') ?? '';
    const matchKey = text('match_key');
    return {
      ref: { set: this.set, uid: text('uid')!, name, ...(matchKey && { matchKey }) },
      name,
      designator: text('designator'),
      kind: this.kinds[row]!,
      group: this.groups[row]!,
      activity: text('activity'),
      sourceType: text('source_type') ?? '',
      activation: text('activation'),
      remarks: text('remarks'),
      volumes: Array.from({ length: this.firstRow[index + 1]! - row }, (_, i) => ({
        lower: limit('lower', row + i),
        upper: limit('upper', row + i),
        icaoClass: this.classes[row + i]!,
      })),
      coveredBy: text('covered_by'),
    };
  }
}

/** The buffer of the answer itself, also if the table is empty. */
function offsets(data: Data | undefined, length: number): Int32Array {
  return data ? (data.valueOffsets as Int32Array).subarray(0, length + 1) : new Int32Array(1);
}
