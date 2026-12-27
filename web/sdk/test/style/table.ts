import { readFileSync } from 'node:fs';
import type { FlightTable, ResolvedStyle, StyleAnswer } from '../../src/types.ts';

const SHARED = new URL('../../../../packages/visualizair/tests/', import.meta.url);

export function readShared<T>(name: string): T {
  return JSON.parse(readFileSync(new URL(name, SHARED), 'utf8')) as T;
}

/** The built-in style, as the server sends it. */
export const builtIn = readShared<StyleAnswer>('style_default.json');

/** A style with other tracks; everything else is built in (dark). */
export function styleWith(tracks: Partial<ResolvedStyle['tracks']>, scales = {}): ResolvedStyle {
  const { dark } = builtIn;
  return { ...dark, tracks: { ...dark.tracks, ...tracks }, scales: { ...dark.scales, ...scales } };
}

type Value = string | number | boolean | null;

/** A flight table as the SDK makes it from Arrow: numbers as typed arrays with NaN, everything else as lists. */
export function tableOf(rows: Record<string, Value>[]): FlightTable {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return columnTable(
    rows.length,
    Object.fromEntries(
      columns.map((name) => {
        const values = rows.map((row) => row[name] ?? null);
        const numeric = values.some((value) => typeof value === 'number');
        return [
          name,
          numeric ? Float64Array.from(values, (value) => (value === null ? NaN : Number(value))) : values,
        ];
      }),
    ),
  );
}

export function columnTable(
  length: number,
  columns: Record<string, NonNullable<ReturnType<FlightTable['column']>> | Value[]>,
  kinds: Record<string, 'time' | 'date'> = {},
): FlightTable {
  const column = (name: string) => (Object.hasOwn(columns, name) ? columns[name]! : null);
  return {
    length,
    columns: Object.keys(columns),
    column: column as FlightTable['column'],
    kind: (name) => kinds[name] ?? null,
    value: (name, index) => (column(name)?.[index] ?? null) as Value,
    indexOf: (id) => id,
    idOf: (index) => index,
    get table(): never {
      throw new Error('the style must not need the Arrow table');
    },
  };
}
