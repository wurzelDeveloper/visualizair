import {
  Bool,
  Field,
  Float64,
  Int64,
  List,
  Table,
  tableFromArrays,
  tableToIPC,
  vectorFromArray,
} from 'apache-arrow';
import { describe, expect, it } from 'vitest';
import { valueText, valueWithUnit } from '../../src/plugin/format.ts';
import { ArrowResultTable } from '../../src/plugin/resultTable.ts';
import { colorBytes, layerLegend, rowColors } from '../../src/plugin/resultColors.ts';
import type { ColorSpec } from '../../src/plugin/types.ts';
import { resultTable, style, tableInfo } from './results.ts';

const hex = (color: number) => `#${color.toString(16).padStart(6, '0')}`;
const by = (column: string, more: Partial<Extract<ColorSpec, { by: string }>> = {}): ColorSpec => ({
  ...{ by: column, scale: 'density', type: null, domain: null, values: null },
  ...more,
});

describe('ArrowResultTable', () => {
  const table = resultTable({
    airport: ['EDDF', null, 'EDDM'],
    minutes: [1.5, null, 3],
    big: [true, null, false],
  });

  it('reads values, with null for missing ones', () => {
    expect([0, 1, 2].map((row) => table.get('airport', row))).toEqual(['EDDF', null, 'EDDM']);
    expect([0, 1, 2].map((row) => table.get('minutes', row))).toEqual([1.5, null, 3]);
    expect([0, 1, 2].map((row) => table.get('big', row))).toEqual([true, null, false]);
    expect([...table.numbers('minutes')]).toEqual([1.5, NaN, 3]);
    expect(table.numbers('minutes')).toBe(table.numbers('minutes'));
  });

  it('says which columns there are if a name is wrong', () => {
    expect(() => table.get('minuets', 0)).toThrow(
      'no column "minuets". It has flight_id, airport, minutes, big',
    );
    expect(() => table.numbers('airport')).toThrow('does not contain numbers');
  });

  it('makes one array of several columns for deck.gl', () => {
    const { length, attributes } = resultTable({ lon: [1, 2], lat: [50, 51], n: [7, null] }).binary({
      getPosition: ['lon', 'lat'],
      getRadius: 'n',
    });
    expect(length).toBe(2);
    expect(attributes.getPosition).toEqual({ value: Float32Array.of(1, 50, 2, 51), size: 2 });
    expect(attributes.getRadius).toEqual({ value: Float32Array.of(7, NaN), size: 1 });
  });

  it('reads 64-bit integers, lists of lists, and columns without a dictionary', () => {
    const point = new List(new Field('item', new Float64()));
    const ring = new List(new Field('item', point));
    const arrow = new Table({
      n: vectorFromArray([5n, null], new Int64()),
      ring: vectorFromArray(
        [
          [
            [1, 2],
            [3, 4],
          ],
          null,
        ],
        ring,
      ),
      flag: vectorFromArray([true, null], new Bool()),
    });
    const read = new ArrowResultTable(tableInfo('t', { n: [5] }), tableToIPC(arrow, 'stream'));
    expect([...read.numbers('n')]).toEqual([5, NaN]);
    expect(read.get('n', 0)).toBe(5);
    expect(read.ring('ring', 0)).toEqual([1, 2, 3, 4]);
    expect(read.ring('ring', 1)).toEqual([]);
    expect(read.asFlights().column('flag')).toEqual([true, null]);
  });

  it('can be empty', () => {
    const empty = new ArrowResultTable(
      tableInfo('t', { cell: [] }),
      tableToIPC(tableFromArrays({ cell: new Float64Array() }), 'stream'),
    );
    expect(empty.numRows).toBe(0);
    expect(empty.numbers('cell')).toHaveLength(0);
    expect(rowColors(style, by('cell'), empty)).toHaveLength(0);
    // No scale from 0 to 1 that nothing on the map has.
    expect(layerLegend(style, by('cell'), empty, 'Cells')).toMatchObject({
      ...{ ramp: null, missing: null },
      entries: [{ label: 'No values', count: 0 }],
    });
  });
});

describe('colours of rows', () => {
  const { density } = style.scales;
  const first = density!.colors[0]!;
  const last = density!.colors.at(-1)!;

  it('go from the first to the last colour of the scale', () => {
    const table = resultTable({ n: [0, 5, 10, null, 99] });
    const colors = [...rowColors(style, by('n', { domain: [0, 10], type: 'linear' }), table)].map(hex);
    expect([colors[0], colors[2], colors[4]]).toEqual([first, last, last]);
    expect(density!.colors.slice(120, 136)).toContain(colors[1]);
    expect(colors[3]).toBe(density!.missing);
  });

  it('do not break on a logarithmic scale without a beginning, or on equal values', () => {
    const zeros = resultTable({ n: [0, 1, 1000] });
    const log = [...rowColors(style, by('n', { type: 'log', domain: [0, 1000] }), zeros)].map(hex);
    expect([log[0], log[2]]).toEqual([first, last]);
    expect(log[1]).not.toBe(first);
    const equal = resultTable({ n: [7, 7] });
    for (const type of ['linear', 'log'] as const) {
      const spec = by('n', { type, domain: [7, 7] });
      expect([...rowColors(style, spec, equal)].map(hex)).toEqual([first, first]);
      expect(layerLegend(style, spec, equal, 'x').ramp!.ticks.length).toBeGreaterThan(0);
    }
    const nothing = resultTable({ n: [0, 0] });
    expect(() => layerLegend(style, by('n', { type: 'log', domain: [0, 0] }), nothing, 'x')).not.toThrow();
  });

  it('do not give less than nothing the colour of the smallest value on a logarithmic scale', () => {
    const table = resultTable({ n: [-5000, -1, 0, 1, 1000] });
    const spec = by('n', { type: 'log', domain: [0.1, 1000] });
    const colors = [...rowColors(style, spec, table)].map(hex);
    expect(colors.slice(0, 3)).toEqual([density!.missing, density!.missing, first]);
    const legend = layerLegend(style, spec, table, 'x');
    expect(legend.entries).toEqual([{ label: 'Below 0', color: density!.missing, count: 2, hidden: false }]);
    expect(legend.isLog).toBe(true);
    const linear = by('n', { type: 'linear', domain: [-5000, 1000] });
    expect(hex(rowColors(style, linear, table)[0]!)).toBe(first);
    expect(layerLegend(style, linear, table, 'x').entries).toEqual([]);
  });

  it('can come from a colour map that the style does not have', () => {
    const spec = by('n', { scale: 'user_map', domain: [0, 1], colors: ['#000001', '#000002'] });
    const table = resultTable({ n: [0, 1] });
    expect([...rowColors(style, spec, table)]).toEqual([1, 2]);
    expect(layerLegend(style, spec, table, 'x').ramp!.colors[0]).toBe('#000001');
  });

  it('are those of the palette for texts, and grey for the rest', () => {
    const values = ['A', 'B', 'C', 'D', 'E', 'F'];
    const table = resultTable({ kind: [...values, null, 'A'] });
    const colors = [...rowColors(style, by('kind', { scale: null, values }), table)].map(hex);
    expect(new Set(colors.slice(0, 5)).size).toBe(5);
    expect(colors[0]).toBe(style.palette.blue);
    expect(colors[7]).toBe(colors[0]);
    expect([colors[5], colors[6]]).toEqual([style.palette.grey, style.palette.grey]);
  });

  it('are one for a layer without a column', () => {
    const table = resultTable({ n: [1, 2] });
    expect([...rowColors(style, { color: '#0a0b0c' }, table)]).toEqual([0x0a0b0c, 0x0a0b0c]);
    expect(colorBytes(rowColors(style, { color: '#0a0b0c' }, table))).toEqual(
      Uint8Array.of(10, 11, 12, 255, 10, 11, 12, 255),
    );
    expect(layerLegend(style, { color: 'orange' }, table, 'Airports')).toMatchObject({
      by: null,
      entries: [{ label: 'Airports', color: style.palette.orange }],
    });
  });

  it('name a column that is not there', () => {
    expect(() => rowColors(style, by('nothing'), resultTable({ n: [1] }))).toThrow('no column "nothing"');
  });
});

describe('legends of result layers', () => {
  it('name the column that gives the size', () => {
    const table = resultTable({ total: [1, 2] });
    table.info.columns[0]!.title = 'Movements';
    expect(layerLegend(style, { color: 'orange' }, table, 'Airports', 'total').size).toBe('Movements');
    expect(layerLegend(style, { color: 'orange' }, table, 'Airports').size).toBeNull();
  });

  it('have the title and the unit of the column, also if the flights have one of that name', () => {
    const table = resultTable({ altitude: [0, 10_000] }, { units: { altitude: 'min/km²' } });
    table.info.columns[0]!.title = 'Traffic';
    const legend = layerLegend(style, by('altitude', { scale: 'altitude', domain: [0, 10_000] }), table, 'x');
    expect(legend).toMatchObject({ by: 'altitude', title: 'Traffic', unit: 'min/km²' });
    // Not in feet, although the scale of the style is.
    const top = legend.ramp!.ticks.at(-1)!;
    expect(top.at).toBeLessThanOrEqual(1);
    expect(top.label.replace(/\D/g, '')).toBe('10000');
  });

  it('say at the ends of the scale that values go on there', () => {
    const table = resultTable({ n: [0.0123456, 1, 98_765] });
    const ends = (type: 'linear' | 'log', domain: [number, number]) => {
      const { ticks } = layerLegend(style, by('n', { type, domain }), table, 'x').ramp!;
      for (let i = 1; i < ticks.length; i++)
        expect(ticks[i]!.at - ticks[i - 1]!.at).toBeGreaterThanOrEqual(0.199);
      return [ticks[0], ticks.at(-1)];
    };
    expect(ends('log', [0.123456, 1234.56])).toEqual([
      { at: 0, label: '≤ 0.123' },
      { at: 1, label: '≥ 1,230' },
    ]);
    expect(ends('linear', [0, 1234.56])[1]).toEqual({ at: 1, label: '≥ 1,230' });
    expect(JSON.stringify(ends('linear', [0, 98_765]))).not.toMatch(/[≤≥]/);
    // The scale of a density map: the label of the end lay over "0.1".
    const { ticks } = layerLegend(style, by('n', { type: 'log', domain: [0.0373, 4.51] }), table, 'x').ramp!;
    expect(ticks.map(({ label }) => label)).toEqual(['≤ 0.0373', '0.3', '1', '≥ 4.51']);
  });

  it('have room for every number of a logarithmic scale', () => {
    const labels = (low: number, high: number) => {
      const table = resultTable({ n: [low, high] });
      const { ticks } = layerLegend(style, by('n', { type: 'log', domain: [low, high] }), table, 'x').ramp!;
      for (let i = 1; i < ticks.length; i++)
        expect(ticks[i]!.at - ticks[i - 1]!.at).toBeGreaterThanOrEqual(0.199);
      expect(ticks.length).toBeGreaterThan(1);
      return ticks.map(({ label }) => label);
    };
    expect(labels(1, 1000)).toEqual(['1', '10', '100', '1,000']);
    expect(labels(3, 70)).toEqual(['5', '10', '20', '50']);
    expect(labels(0.0011223, 0.0012)).toEqual(['0.00112', '0.0012']);
    expect(labels(1e-9, 1)).toEqual(['1e-8', '1e-6', '0.0001', '0.01', '1']);
  });

  it('keep the order of texts that look like numbers', () => {
    const table = resultTable({ level: ['330', '90', '330', '100', '90', '330'] });
    const spec = by('level', { scale: null, values: ['330', '90', '100'] });
    const { entries } = layerLegend(style, spec, table, 'x');
    expect(entries.map(({ label, count }) => [label, count])).toEqual([
      ['330', 3],
      ['90', 2],
      ['100', 1],
    ]);
    const colors = [...rowColors(style, spec, table)].map(hex);
    expect(entries.map(({ color }) => color)).toEqual([colors[0], colors[1], colors[3]]);
  });

  it('count the values of a text column', () => {
    const table = resultTable({ kind: ['in', 'in', 'out', null] });
    const legend = layerLegend(style, by('kind', { scale: null, values: ['in', 'out'] }), table, 'x');
    expect(legend.entries.map(({ label, count }) => [label, count])).toEqual([
      ['in', 2],
      ['out', 1],
    ]);
    expect(legend.missing?.count).toBe(1);
  });

  it('write moments as times', () => {
    const day = 1_789_689_600;
    const table = resultTable({ first: [day, day + 86_400] }, { times: ['first'] });
    const legend = layerLegend(style, by('first', { domain: [day, day + 86_400] }), table, 'x');
    expect(legend.unit).toBe('UTC');
    expect(legend.ramp!.ticks[0]!.label).toMatch(/\d\d:\d\d|\d{4}-\d\d-\d\d|Sep/);
  });
});

describe('texts of values', () => {
  const column = { name: 'n', kind: 'number', decimals: null, unit: '' } as const;
  it('are short, in UTC, and have the unit', () => {
    expect(valueText(1234.5678, column)).toBe('1,235');
    expect(valueText(0.000123456, column)).toBe('0.0001235');
    expect(valueText(123_456_789, column)).toBe('123,456,789');
    expect(valueText(2.5, { ...column, decimals: 2 })).toBe('2.50');
    expect(valueText(-0.001, { ...column, decimals: 2 })).toBe('0.00');
    expect(valueText(50.0333333, { ...column, name: 'longitude' })).toBe('50.0333');
    expect(valueText(1_789_689_600, { ...column, kind: 'time' })).toBe('2026-09-18 00:00:00');
    expect(valueText(1e300, { ...column, kind: 'time' })).toBe('–');
    expect(valueText(null, column)).toBe('–');
    expect(valueText(true, { ...column, kind: 'boolean' })).toBe('Yes');
    expect(valueText([1, 2], { ...column, kind: 'list' })).toBe('2 values');
    expect(valueWithUnit(3, { ...column, unit: 'km' })).toBe('3 km');
    expect(valueWithUnit(null, { ...column, unit: 'km' })).toBe('–');
  });
});
