import type { Range } from '../types.ts';
import type { AirspaceTable } from './airspaceTable.ts';
import type { AirspaceKind } from './types.ts';

export interface Choice {
  /** null: all */
  kinds: readonly AirspaceKind[] | null;
  classes: readonly (string | null)[] | null;
  /** Metres. */
  altitude: Range;
}

/** Feet and flight levels do not become the same number of metres on every way. */
const SLACK = 0.5;

/** One flag per volume. A height that is unlimited or not published touches every altitude band. */
export function chosenVolumes(table: AirspaceTable, { kinds, classes, altitude }: Choice): Uint8Array {
  const { rows, length, firstRow, airspaceOf, lower, upper, coveredBy } = table;
  const [low, high] = [altitude[0] ?? -Infinity, altitude[1] ?? Infinity];
  const passes = new Uint8Array(rows);
  const isChosen = new Uint8Array(length);
  for (let row = 0; row < rows; row++) {
    if (kinds && !kinds.includes(table.kinds[row]!)) continue;
    if (classes && !classes.includes(table.classes[row]!)) continue;
    if (lower[row]! > high + SLACK || upper[row]! < low - SLACK) continue;
    passes[row] = 1;
    isChosen[airspaceOf[row]!] = 1;
  }
  // A part steps back only if the larger airspace is really there.
  for (let airspace = 0; airspace < length; airspace++) {
    const larger = coveredBy[airspace]!;
    if (larger >= 0 && isChosen[larger]) passes.fill(0, firstRow[airspace], firstRow[airspace + 1]);
  }
  return passes;
}

/** Adds to `counts` how many airspaces have each value. One with volumes of two classes counts for both. */
export function countAirspaces<T>(
  table: AirspaceTable,
  passes: Uint8Array,
  values: readonly T[],
  counts: Map<T, number>,
): void {
  const seen = new Set<T>();
  for (let row = 0; row < table.rows; row++) {
    if (table.firstRow[table.airspaceOf[row]!] === row) seen.clear();
    const value = values[row]!;
    if (!passes[row] || seen.has(value)) continue;
    seen.add(value);
    counts.set(value, (counts.get(value) ?? 0) + 1);
  }
}
