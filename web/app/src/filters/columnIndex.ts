import type { Airborne, ColumnCondition, FlightTable } from '@visualizair/sdk';
import type { Value } from '../format';

/** A column as numbers into the list of its different values, so that counting and sorting never touch text. */
export interface ColumnIndex {
  values: Value[];
  codes: Int32Array;
}

const known = new WeakMap<FlightTable, Map<string, ColumnIndex | null>>();

export function columnIndex(flights: FlightTable, column: string): ColumnIndex | null {
  let columns = known.get(flights);
  if (!columns) known.set(flights, (columns = new Map()));
  let index = columns.get(column);
  if (index === undefined) columns.set(column, (index = build(flights, column)));
  return index;
}

function build(flights: FlightTable, column: string): ColumnIndex | null {
  const data = flights.column(column);
  return data && indexOf(flights.length, (i) => data[i] ?? null);
}

/** The index of a column of any table. */
export function indexOf(length: number, read: (row: number) => Value): ColumnIndex {
  const codeOf = new Map<Value, number>();
  const values: Value[] = [];
  const codes = new Int32Array(length);
  for (let i = 0; i < length; i++) {
    let value = read(i);
    if (value !== value || value === '') value = null; // NaN stands for "missing" in number columns
    let code = codeOf.get(value);
    if (code === undefined) {
      code = values.length;
      codeOf.set(value, code);
      values.push(value);
    }
    codes[i] = code;
  }
  return { values, codes };
}

/** How many flights have each value, among those in `mask`. */
export function countValues(index: ColumnIndex, mask: Uint8Array | null): Uint32Array {
  const counts = new Uint32Array(index.values.length);
  const { codes } = index;
  for (let i = 0; i < codes.length; i++) if (mask === null || mask[i] !== 0) counts[codes[i]!]!++;
  return counts;
}

/** Columns of the engine that make sense as a list of values to tick. */
const CATEGORIES = ['kind', 'typecode', 'start_reason', 'end_reason', 'origin', 'destination'];
/** Columns of the engine with a range to type in. */
const RANGES = ['altitude_min_m', 'altitude_max_m', 'duration_s', 'distance_km'];
/** More different values than this in a column of the source are names or notes, not categories. */
const MOST_VALUES = 500;

export interface FilterColumns {
  categories: string[];
  ranges: string[];
}

/** Which columns are offered as filters. Columns with a single value or none are left out: they filter nothing. */
export function filterColumns(flights: FlightTable, extras: string[]): FilterColumns {
  const categories = CATEGORIES.filter((column) => (columnIndex(flights, column)?.values.length ?? 0) > 1);
  const ranges = RANGES.filter((column) => flights.column(column) !== null);
  for (const column of extras) {
    const index = columnIndex(flights, column);
    if (!index || index.values.length < 2) continue;
    const numeric = ArrayBuffer.isView(flights.column(column));
    if (numeric && index.values.length > 12) ranges.push(column);
    else if (index.values.length <= MOST_VALUES) categories.push(column);
  }
  return { categories, ranges };
}

/** Adds or removes one value; returns null when nothing is ticked any more, which means "no condition". */
export function toggleValue(condition: ColumnCondition | undefined, value: Value): ColumnCondition | null {
  const ticked = condition && 'in' in condition ? condition.in : [];
  const next = ticked.includes(value) ? ticked.filter((entry) => entry !== value) : [...ticked, value];
  return next.length > 0 ? { in: next } : null;
}

/** Of the flights that were last received in the air, how many were below an altitude in metres. */
export function endsLow(
  { flight, altitudeEnd }: Pick<Airborne, 'flight' | 'altitudeEnd'>,
  reasons: ArrayLike<Value>,
  mask: Uint8Array,
  below: number,
): number {
  let low = 0;
  for (let i = 0; i < flight.length; i++) {
    const index = flight[i]!;
    // The stretches of a flight are in the order of time, and only the last one is its end.
    const isLast = flight[i + 1] !== index;
    if (isLast && altitudeEnd[i]! < below && mask[index] === 1 && reasons[index] === 'air') low += 1;
  }
  return low;
}
