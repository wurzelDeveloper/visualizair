import type { FlightTable } from '@visualizair/sdk';

type Columns = Record<string, NonNullable<ReturnType<FlightTable['column']>>>;

/** A flight table from plain columns. */
export function flightTable(columns: Columns, kinds: Record<string, 'time' | 'date'> = {}): FlightTable {
  const length = Object.values(columns)[0]?.length ?? 0;
  return {
    length,
    table: null as never,
    columns: Object.keys(columns),
    indexOf: (id) => (id >= 0 && id < length ? id : -1),
    idOf: (index) => index,
    column: (name) => columns[name] ?? null,
    kind: (name) => kinds[name] ?? null,
    value: (name, index) => columns[name]?.[index] ?? null,
  };
}
