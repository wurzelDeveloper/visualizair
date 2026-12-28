import type { FlightTable } from '@visualizair/sdk';
import { columnIndex, type ColumnIndex } from '../filters/columnIndex';
import type { SortOrder } from '../ui/VirtualTable';

const known = new WeakMap<FlightTable, Map<string, Int32Array>>();

/** Flight indices in the order of one column, flights without a value last. Kept, because a filter reuses it. */
export function sortedIndices(flights: FlightTable, { column, descending }: SortOrder): Int32Array {
  let orders = known.get(flights);
  if (!orders) known.set(flights, (orders = new Map()));
  const key = `${descending ? '-' : '+'}${column}`;
  let order = orders.get(key);
  if (!order) orders.set(key, (order = sort(flights, column, descending)));
  return order;
}

function sort(flights: FlightTable, column: string, descending: boolean): Int32Array {
  const data = flights.column(column);
  if (data && !ArrayBuffer.isView(data)) return sortText(flights, column, descending);
  if (!data) return Int32Array.from({ length: flights.length }, (_, i) => i);
  return orderOfNumbers(data as Float64Array, descending);
}

/** Row numbers in the order of the values, rows without a number last. Equal ones keep their order. */
export function orderOfNumbers(numbers: ArrayLike<number>, descending: boolean): Int32Array {
  const order = Int32Array.from({ length: numbers.length }, (_, i) => i);
  const sign = descending ? -1 : 1;
  return order.sort((a, b) => {
    const x = numbers[a]!;
    const y = numbers[b]!;
    if (x !== x || y !== y) return x === x ? -1 : y === y ? 1 : a - b;
    return sign * (x - y) || a - b;
  });
}

function sortText(flights: FlightTable, column: string, descending: boolean): Int32Array {
  return orderOfTexts(columnIndex(flights, column)!, descending);
}

/** Sorts the different values once and then places the rows by counting. */
export function orderOfTexts({ values, codes }: ColumnIndex, descending: boolean): Int32Array {
  const texts = values.map((value) => (value === null ? null : String(value)));
  const ranked = texts.map((_, code) => code);
  const sign = descending ? -1 : 1;
  ranked.sort((a, b) => {
    const x = texts[a]!;
    const y = texts[b]!;
    if (x === null || y === null) return x === null ? 1 : -1;
    return x < y ? -sign : sign;
  });
  const next = new Uint32Array(values.length);
  const sizes = new Uint32Array(values.length);
  for (const code of codes) sizes[code]!++;
  let position = 0;
  for (const code of ranked) {
    next[code] = position;
    position += sizes[code]!;
  }
  const order = new Int32Array(codes.length);
  for (let i = 0; i < codes.length; i++) order[next[codes[i]!]!++] = i;
  return order;
}

/** The part of `order` that passes, optionally only flights that overlap a time window. */
export function rowsOf(
  order: Int32Array,
  visible: Uint8Array,
  during: { starts: ArrayLike<number>; ends: ArrayLike<number>; window: [number, number] } | null,
): Int32Array {
  const rows = new Int32Array(order.length);
  let length = 0;
  for (const index of order) {
    if (visible[index] === 0) continue;
    if (during && !(during.starts[index]! <= during.window[1] && during.ends[index]! >= during.window[0]))
      continue;
    rows[length++] = index;
  }
  return rows.subarray(0, length);
}
