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
/** Columns of the engine with a range to type in, that are always there. */
const RANGES = ['altitude_min_m', 'altitude_max_m', 'duration_s', 'distance_km'];
/**
 * More different values than this in a column of the source are names or notes, not categories. As in the engine
 * (plugins/points.py).
 */
export const MOST_VALUES = 500;
/** More different numbers than this are measurements and not kinds of something. */
export const MOST_NUMBERS = 12;

export interface FilterColumns {
  categories: string[];
  ranges: string[];
  /** All others that hold a value. They are filters as well, for those who ask for them. */
  others: string[];
  /** Without any value in the whole recording. */
  empty: string[];
}

/** What people look for first in the long list of others. After them come the columns of the source, then the rest. */
const FIRST = ['callsign', 'icao24', 'registration', ...CATEGORIES];

/** Which columns are offered as filters from the start: those that can filter something, and have few values or a range. */
export function filterColumns(flights: FlightTable, extras: string[]): FilterColumns {
  const categories = CATEGORIES.filter((column) => (columnIndex(flights, column)?.values.length ?? 0) > 1);
  const ranges = RANGES.filter((column) => flights.column(column) !== null);
  for (const column of extras) {
    if (differentValues(flights, column, 1) < 2) continue;
    const form = formOf(flights, column);
    if (form === 'range') ranges.push(column);
    else if (form === 'values') categories.push(column);
  }
  const offered = new Set([...categories, ...ranges]);
  const left = [...new Set([...FIRST, ...extras, ...flights.columns])].filter(
    (column) => !offered.has(column) && flights.column(column) !== null,
  );
  const others = left.filter((column) => hasValue(flights, column));
  return { categories, ranges, others, empty: left.filter((column) => !others.includes(column)) };
}

/** How a column is filtered: values to tick, a field to search in very many of them, or a range of numbers or times. */
export type Form = 'values' | 'search' | 'range';

export function formOf(flights: FlightTable, column: string): Form {
  if (ArrayBuffer.isView(flights.column(column)))
    return differentValues(flights, column, MOST_NUMBERS) > MOST_NUMBERS ? 'range' : 'values';
  return differentValues(flights, column, MOST_VALUES) > MOST_VALUES ? 'search' : 'values';
}

/** How many different values there are, missing ones as one; `most` + 1 for more than `most`. It stops there. */
function differentValues(flights: FlightTable, column: string, most: number): number {
  const data = flights.column(column);
  const found = new Set<Value>();
  for (let i = 0; data && i < flights.length && found.size <= most; i++) {
    const value = data[i] ?? null;
    found.add(value !== value || value === '' ? null : value);
  }
  return found.size;
}

function hasValue(flights: FlightTable, column: string): boolean {
  const data = flights.column(column);
  for (let i = 0; data && i < flights.length; i++) {
    const value = data[i] ?? null;
    if (value === value && value !== null && value !== '') return true;
  }
  return false;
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
