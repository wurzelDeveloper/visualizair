import { isInPeriods } from '../recurring.ts';
import type { ColumnCondition, FlightTable, Moments } from '../types.ts';
import { ArrowResultTable } from './resultTable.ts';
import type { AttributeTable, ColumnInfo, ResultInfo } from './types.ts';

type Column = ReturnType<AttributeTable['column']>;
type Coded = Extract<Column, { codes: Int32Array }>;
type Conditions = Record<string, ColumnCondition>;

/** The column that names the flight in the table of the server. */
const FLIGHT = 'flight_id';

/** The rows of an attribute table as plain numbers, so that filtering is a loop without objects. */
export class LoadedAttributes implements AttributeTable {
  readonly info: ResultInfo;
  readonly rows: number;
  readonly columns: ColumnInfo[];
  readonly flight: Int32Array;
  /** 1 for each flight that has a row. */
  private readonly present: Uint8Array;
  private readonly source: ArrowResultTable;
  /** Row of the source for each row here; null if they are the same. */
  private readonly order: Int32Array | null;
  private readonly read = new Map<string, Column>();
  /** Name of the column with the moment of each row, or null. */
  private readonly event: string | null;
  /** Rows in the periods, which stay the same while somebody drags the time window. */
  private recurring: { periods: Float64Array; rows: Uint8Array } | null = null;

  constructor(info: ResultInfo, source: ArrowResultTable, flights: Pick<FlightTable, 'indexOf' | 'length'>) {
    this.info = info;
    this.source = source;
    this.columns = source.info.columns.filter(({ name, kind }) => name !== FLIGHT && kind !== 'list');
    this.event = this.columns.find(({ event, kind }) => event && kind === 'time')?.name ?? null;
    const ids = source.numbers(FLIGHT);
    const found = new Int32Array(ids.length);
    let isOrdered = true;
    for (let row = 0; row < ids.length; row++) {
      // Most rows of one flight follow each other.
      found[row] = row > 0 && ids[row] === ids[row - 1] ? found[row - 1]! : flights.indexOf(ids[row]!);
      isOrdered &&= found[row]! >= (row > 0 ? found[row - 1]! : 0);
    }
    this.order = isOrdered
      ? null
      : Int32Array.from(found.keys())
          .filter((row) => found[row]! >= 0)
          .sort((a, b) => found[a]! - found[b]! || a - b);
    this.flight = this.order ? this.order.map((row) => found[row]!) : found;
    this.rows = this.flight.length;
    this.present = new Uint8Array(flights.length);
    for (const flight of this.flight) this.present[flight] = 1;
  }

  column(name: string): Column {
    let column = this.read.get(name);
    if (!column) this.read.set(name, (column = this.readColumn(name)));
    return column;
  }

  get hasMoments(): boolean {
    return this.event !== null;
  }

  counts(
    name: string,
    conditions: Conditions,
    passing: Uint8Array | null,
    moments: Moments | null = null,
  ): Uint32Array {
    const column = this.column(name);
    if ('numbers' in column) return new Uint32Array();
    const { codes, values } = column;
    const { flight } = this;
    const meets = this.rowsThatMeet(conditions, moments);
    const counts = new Uint32Array(values.length);
    // The rows of a flight follow each other, so it is enough to know the last one that was counted.
    const counted = new Int32Array(values.length).fill(-1);
    for (let row = 0; row < codes.length; row++) {
      const index = flight[row]!;
      const code = codes[row]!;
      if (counted[code] === index || (meets && meets[row] === 0) || (passing && passing[index] === 0))
        continue;
      counted[code] = index;
      counts[code]!++;
    }
    return counts;
  }

  /**
   * Clears `visible` for each flight that has no row which meets all conditions; with `none`, for each that has a row. With
   * `moments`, only rows count that happened then.
   */
  keep(
    visible: Uint8Array,
    wanted: { columns: Conditions } | { none: true },
    moments: Moments | null = null,
  ): void {
    const isNone = 'none' in wanted;
    const names = isNone ? [] : Object.keys(wanted.columns);
    // A column that another version of the plugin had hides nothing, like a table that is not there. The page says so.
    if (names.length > 0 && !names.some((name) => this.has(name))) return;
    const found = this.flightsOf(this.rowsThatMeet(isNone ? {} : wanted.columns, moments));
    const hidden = isNone ? 1 : 0;
    for (let i = 0; i < visible.length; i++) if (found[i] === hidden) visible[i] = 0;
  }

  flightsWithRow(moments: Moments | null = null): Uint8Array {
    return this.flightsOf(this.rowsThatMeet({}, moments));
  }

  /** 1 for each flight that has one of these rows. */
  private flightsOf(rows: Uint8Array | null): Uint8Array {
    if (!rows) return this.present;
    const { flight } = this;
    const found = new Uint8Array(this.present.length);
    for (let row = 0; row < rows.length; row++) if (rows[row] === 1) found[flight[row]!] = 1;
    return found;
  }

  /** 1 for each row that meets all conditions; null if there are none. */
  private rowsThatMeet(conditions: Conditions, moments: Moments | null): Uint8Array | null {
    const entries = Object.entries(conditions).filter(([name]) => this.has(name));
    const happened = moments && this.rowsAt(moments);
    if (entries.length === 0) return happened;
    const meets = happened ?? new Uint8Array(this.rows).fill(1);
    for (const [name, condition] of entries) applyTo(meets, this.column(name), condition);
    return meets;
  }

  has(name: string): boolean {
    return this.columns.some((column) => column.name === name);
  }

  /** 1 for each row whose moment lies within the limits; null if the rows have no moments. */
  private rowsAt({ start, end, periods }: Moments): Uint8Array | null {
    if (this.event === null) return null;
    const { numbers } = this.column(this.event) as { numbers: Float64Array };
    if (periods && this.recurring?.periods !== periods) {
      const inside = Uint8Array.from(numbers, (time) => (isInPeriods(periods, time, time) ? 1 : 0));
      this.recurring = { periods, rows: inside };
    }
    const rows = periods ? this.recurring!.rows.slice() : new Uint8Array(this.rows).fill(1);
    for (let row = 0; row < rows.length; row++) {
      const time = numbers[row]!;
      if (!(time >= start && time <= end)) rows[row] = 0;
    }
    return rows;
  }

  private readColumn(name: string): Column {
    const { order, source } = this;
    const info = this.columns.find((column) => column.name === name);
    if (!info) throw new Error(`"${this.info.title}" has no column "${name}"`);
    if (info.kind === 'number' || info.kind === 'time') {
      const numbers = source.numbers(name);
      return { numbers: order ? Float64Array.from(order, (row) => numbers[row]!) : numbers };
    }
    const { values, codes } = coded(source.asFlights().column(name) as (string | boolean | null)[]);
    return { values, codes: order ? order.map((row) => codes[row]!) : codes };
  }
}

/** The different values in the order in which they come, and the number of its value for each row. */
function coded(column: (string | boolean | null)[]): Coded {
  const places = new Map<string | boolean | null, number>();
  const codes = new Int32Array(column.length);
  for (let row = 0; row < codes.length; row++) {
    // Empty text means "no value", as in the flight table.
    const value = column[row] === '' ? null : (column[row] ?? null);
    let code = places.get(value);
    if (code === undefined) places.set(value, (code = places.size));
    codes[row] = code;
  }
  return { values: [...places.keys()], codes };
}

function applyTo(meets: Uint8Array, column: Column, condition: ColumnCondition): void {
  if ('codes' in column) {
    const { codes, values } = column;
    const wanted = Uint8Array.from(values, (value) =>
      'in' in condition && condition.in.includes(value) ? 1 : 0,
    );
    for (let row = 0; row < meets.length; row++) meets[row]! &= wanted[codes[row]!]!;
    return;
  }
  const { numbers } = column;
  if ('in' in condition) {
    const wanted = new Set(condition.in);
    for (let row = 0; row < meets.length; row++) {
      const value = numbers[row]!;
      if (!wanted.has(Number.isNaN(value) ? null : value)) meets[row] = 0;
    }
    return;
  }
  const { min = -Infinity, max = Infinity } = condition;
  for (let row = 0; row < meets.length; row++) {
    const value = numbers[row]!;
    if (!(value >= min && value <= max)) meets[row] = 0;
  }
}
