import { decimalsOf, type ColumnInfo, type ResultLayer, type ResultTable } from '@visualizair/sdk';
import { indexOf } from '../filters/columnIndex';
import { orderOfNumbers, orderOfTexts } from '../flights/order';
import type { Value } from '../format';
import { dateTime } from '../time';
import type { SortOrder, VirtualColumn } from '../ui/VirtualTable';

/** The columns to show. Lists, such as the corners of polygons, are nothing to read. */
export const shownColumns = (table: ResultTable): ColumnInfo[] =>
  table.info.columns.filter((column) => !column.hidden && column.kind !== 'list');

/** Whether a layer draws each row of a table at its place. Colours of tracks and layers of plugins have no such places. */
export const hasPlaces = (layers: readonly ResultLayer[], table: string): boolean =>
  layers.some(({ spec }) => spec.table === table && spec.kind !== 'flights' && spec.kind !== 'custom');

const isNumeric = ({ kind }: ColumnInfo) => kind === 'number' || kind === 'time';

export function tableColumns(table: ResultTable): VirtualColumn[] {
  return shownColumns(table).map((column) => {
    const label = column.unit ? `${column.title} ${column.unit}` : column.title;
    const width = columnWidth(table, column, label);
    return {
      ...{ key: column.name, label, width, numeric: isNumeric(column) },
      largestFirst: column.kind === 'number',
    };
  });
}

const SAMPLE = 200;
const LETTER = 7.4;
const HEAD_LETTER = 7;

/** As wide as the head and the first rows need, within limits. */
function columnWidth(table: ResultTable, column: ColumnInfo, label: string): number {
  const text = cellText(table, column);
  let longest = 0;
  for (let row = 0; row < Math.min(SAMPLE, table.numRows); row++)
    longest = Math.max(longest, text(row).length);
  // The head has 14 more for the arrow of the sorted column. Four columns of numbers fit into the side panel.
  return Math.round(Math.min(260, Math.max(48, longest * LETTER + 14, label.length * HEAD_LETTER + 26)));
}

/** How the values of a column are written. */
export function cellText(table: ResultTable, column: ColumnInfo): (row: number) => string {
  const { name, kind } = column;
  if (kind === 'text') return (row) => String(table.get(name, row) ?? '');
  if (kind === 'boolean')
    return (row) => {
      const value = table.get(name, row);
      return value === null || value === undefined ? '' : value ? 'Yes' : 'No';
    };
  const numbers = table.numbers(name);
  if (kind === 'time') return (row) => (numbers[row] === numbers[row] ? dateTime(numbers[row]!) : '');
  // An id is a name, not an amount.
  const common = { useGrouping: !/(^|_)id$/i.test(name), signDisplay: 'negative' } as const;
  const { digits, isFree } = decimalsIn(column, numbers);
  const same = new Intl.NumberFormat('en-US', {
    ...common,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const small = new Intl.NumberFormat('en-US', { ...common, maximumSignificantDigits: 3 });
  // The same decimals would leave one digit or none of a value that is much smaller than the others.
  const least = isFree ? 10 ** (1 - digits) : 0;
  return (row) => {
    const value = numbers[row]!;
    if (value !== value) return '';
    return (value !== 0 && Math.abs(value) < least ? small : same).format(value);
  };
}

/** As the author wants it; otherwise (`isFree`) enough for about three digits of the largest value. */
function decimalsIn(column: ColumnInfo, numbers: Float64Array): { digits: number; isFree: boolean } {
  const decimals = decimalsOf(column);
  if (decimals !== null) return { digits: decimals, isFree: false };
  let largest = 0;
  let isWhole = true;
  for (let row = 0; row < numbers.length; row++) {
    const value = numbers[row]!;
    if (value !== value) continue;
    largest = Math.max(largest, Math.abs(value));
    isWhole &&= Number.isInteger(value);
  }
  if (isWhole) return { digits: 0, isFree: false };
  return { digits: Math.min(8, Math.max(0, 2 - Math.floor(Math.log10(largest)))), isFree: true };
}

/** The rows in the order of one column, or as the analysis returned them. */
export function sortedRows(table: ResultTable, order: SortOrder | null): Int32Array {
  const column = order && table.info.columns.find(({ name }) => name === order.column);
  if (!column) return Int32Array.from({ length: table.numRows }, (_, row) => row);
  if (isNumeric(column)) return orderOfNumbers(table.numbers(column.name), order.descending);
  const index = indexOf(table.numRows, (row) => (table.get(column.name, row) ?? null) as Value);
  return orderOfTexts(index, order.descending);
}
