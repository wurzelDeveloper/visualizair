import type { FlightTable } from '../types.ts';

/** Values of a column with the number of flights, most frequent first, equal ones by name. Missing values are left out. */
export function countValues(
  column: ArrayLike<unknown>,
  /** Only these flights count, but every value stays in the list. */
  visible: Uint8Array | null = null,
): [text: string, count: number][] {
  const counts = new Map<unknown, number>();
  for (let i = 0; i < column.length; i++) {
    const value = column[i];
    if (!isMissing(value)) counts.set(value, (counts.get(value) ?? 0) + (visible ? visible[i]! : 1));
  }
  return [...counts]
    .map(([value, count]): [string, number] => [String(value), count])
    .sort(([a, m], [b, n]) => n - m || (a < b ? -1 : 1));
}

/** Also empty text, as in the filters. NaN is the only value that differs from itself. */
export function isMissing(value: unknown): boolean {
  return value === null || value === undefined || value === '' || value !== value;
}

const known = new WeakMap<FlightTable, Map<string, [string, number][]>>();

/** `countValues` for a column of the table, computed once. */
export function valueCounts(flights: FlightTable, name: string): [text: string, count: number][] {
  let columns = known.get(flights);
  if (!columns) known.set(flights, (columns = new Map()));
  let counts = columns.get(name);
  if (!counts) columns.set(name, (counts = countValues(flights.column(name) ?? [])));
  return counts;
}
