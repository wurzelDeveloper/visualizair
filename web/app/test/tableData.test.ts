import { expect, it } from 'vitest';
import type { ColumnInfo, ResultTable } from '@visualizair/sdk';
import { cellText, sortedRows, tableColumns } from '../src/analyses/tableData';

const column = (name: string, kind: ColumnInfo['kind'], more: Partial<ColumnInfo> = {}): ColumnInfo => ({
  name,
  title: name,
  unit: '',
  decimals: null,
  hidden: false,
  event: false,
  kind,
  ...more,
});
const tableOf = (columns: ColumnInfo[], values: Record<string, unknown[]>): ResultTable =>
  ({
    info: { name: 't', title: 'T', columns, rows: 3, truncated: false, flights: null },
    numRows: 3,
    get: (name: string, row: number) => values[name]![row],
    numbers: (name: string) => Float64Array.from(values[name]!, (value) => (value as number | null) ?? NaN),
  }) as unknown as ResultTable;

it('writes numbers with the same decimals in the whole column', () => {
  const table = tableOf(
    [
      column('share', 'number'),
      column('n', 'number'),
      column('km', 'number', { decimals: 1 }),
      column('flight_id', 'number'),
      column('at', 'time'),
    ],
    {
      share: [0.0123, 0.5, null],
      n: [19895, 3, null],
      km: [1234, 5, null],
      flight_id: [9617000043, 1, 2],
      at: [Date.UTC(2026, 8, 18, 6) / 1000, null, 0],
    },
  );
  const text = (name: string) => {
    const write = cellText(
      table,
      table.info.columns.find((entry) => entry.name === name)!,
    );
    return [write(0), write(1), write(2)];
  };
  expect(text('share')).toEqual(['0.012', '0.500', '']);
  expect(text('n')).toEqual(['19,895', '3', '']);
  expect(text('km')).toEqual(['1,234.0', '5.0', '']);
  expect(text('flight_id')[0]).toBe('9617000043');
  expect(text('at').slice(0, 2)).toEqual(['2026-09-18 06:00:00', '']);
});

it('never writes nothing for something, and never "-0"', () => {
  const columns = [
    column('rate', 'number'),
    column('km', 'number', { decimals: 1 }),
    column('mean_lat', 'number'),
    column('largest', 'number'),
  ];
  const table = tableOf(columns, {
    rate: [1234.5, 0.00321, -3.21987],
    km: [-0.01, 0, 1],
    mean_lat: [50, 50.033333, -1e-9],
    largest: [1e-7, -4.56789e-9, 0],
  });
  const text = (i: number) => [0, 1, 2].map(cellText(table, columns[i]!));
  expect(text(0)).toEqual(['1,235', '0.00321', '-3.22']);
  expect(text(1)).toEqual(['0.0', '0.0', '1.0']);
  expect(text(2)).toEqual(['50.0000', '50.0333', '0.0000']);
  expect(text(3)).toEqual(['0.00000010', '-0.00000000457', '0.00000000']);
});

it('sorts amounts from the largest, and names and times from the first', () => {
  const columns = [column('n', 'number'), column('name', 'text'), column('at', 'time')];
  const values = { n: [1, 2, 3], name: ['a', 'b', 'c'], at: [0, 1, 2] };
  expect(tableColumns(tableOf(columns, values)).map(({ largestFirst }) => largestFirst)).toEqual([
    true,
    false,
    false,
  ]);
});

it('leaves out hidden columns and lists, and sorts with missing values at the end', () => {
  const columns = [
    column('n', 'number'),
    column('ring', 'list'),
    column('cell', 'text', { hidden: true }),
    column('name', 'text'),
  ];
  const table = tableOf(columns, { n: [2, null, 1], name: ['b', 'a', null] });
  expect(tableColumns(table).map(({ key }) => key)).toEqual(['n', 'name']);
  const rows = (name: string, descending: boolean) => [...sortedRows(table, { column: name, descending })];
  expect([...sortedRows(table, null)]).toEqual([0, 1, 2]);
  expect(rows('n', false)).toEqual([2, 0, 1]);
  expect(rows('n', true)).toEqual([0, 2, 1]);
  expect(rows('name', false)).toEqual([1, 0, 2]);
});
