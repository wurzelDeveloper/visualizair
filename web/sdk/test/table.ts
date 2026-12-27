import { tableFromArrays, tableToIPC, vectorFromArray, Float64, Utf8, Dictionary, Int32 } from 'apache-arrow';
import { flightTable } from '../src/arrow.ts';
import type { FlightTable } from '../src/types.ts';

type Values = (string | number | boolean | null)[];

/** A flight table as the server delivers it, from plain lists. `flight_id` is added if it is missing. */
export function flightsOf(columns: Record<string, Values>): FlightTable {
  return flightTable(arrowTable(columns));
}

export function arrowTable(columns: Record<string, Values>): ReturnType<typeof tableFromArrays> {
  const length = Object.values(columns)[0]?.length ?? 0;
  const all = { flight_id: Array.from({ length }, (_, i) => i + 1), ...columns };
  return tableFromArrays(
    Object.fromEntries(
      Object.entries(all).map(([name, values]) => {
        const example = values.find((value) => value !== null);
        if (typeof example === 'string') {
          return [name, vectorFromArray(values as never, new Dictionary(new Utf8(), new Int32()))];
        }
        if (typeof example === 'number') return [name, vectorFromArray(values as never, new Float64())];
        return [name, vectorFromArray(values)];
      }),
    ) as never,
  );
}

export function arrowBytes(columns: Record<string, Values>): Uint8Array {
  return tableToIPC(arrowTable(columns), 'stream');
}
