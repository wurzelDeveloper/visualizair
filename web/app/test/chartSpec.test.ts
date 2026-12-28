import { parse, View } from 'vega';
import { compile } from 'vega-lite';
import { describe, expect, it } from 'vitest';
import type { ResultTable } from '@visualizair/sdk';
import { chartRows, MOST_ROWS, prepareSpec, wantedTables } from '../src/analyses/chartSpec';

const rows = new Map([['hours', [{ hour: Date.UTC(2026, 8, 18, 6), n: 3 }]]]);
const spec = {
  data: { name: 'hours' },
  mark: { type: 'bar', tooltip: true },
  encoding: {
    x: { field: 'hour', type: 'temporal', timeUnit: 'yearmonthdatehours' },
    y: { field: 'n', type: 'quantitative' },
    tooltip: [{ field: 'hour', type: 'temporal' }],
  },
};

describe('wantedTables', () => {
  it('finds tables in every part of a chart', () => {
    const layered = { layer: [spec, { ...spec, data: { name: 'own' } }], datasets: { own: [] } };
    expect(wantedTables(layered, ['hours'])).toEqual(['hours']);
  });
  it('names the tables there are when one is missing', () => {
    expect(() => wantedTables(spec, ['days', 'cells'])).toThrow('has "days", "cells"');
  });
  it('refuses data from an address', () => {
    expect(() => wantedTables({ layer: [{ data: { url: 'https://example.org/a.json' } }] }, [])).toThrow(
      'address',
    );
  });
});

describe('prepareSpec', () => {
  it('shows the times of our tables in UTC, on the axis and in the tooltip', () => {
    const vega = JSON.stringify(compile(prepareSpec(spec, rows, 300) as never).spec);
    expect(vega).toContain('"type":"utc"');
    expect(vega).toContain('utcFormat');
    expect(vega).not.toMatch(/"time"|[^a-z]timeFormat\(/);
    expect(vega).toContain('"timezone":"utc"');
  });
  it('leaves the given specification and the decisions of its author alone', () => {
    const before = JSON.stringify(spec);
    const own = { ...spec, width: 90, autosize: 'pad', usermeta: { embedOptions: { ast: false } } };
    expect(prepareSpec(own, rows, 300)).toMatchObject({ width: 90, autosize: 'pad' });
    expect(prepareSpec(own, rows, 300)).not.toHaveProperty('usermeta');
    expect(JSON.stringify(spec)).toBe(before);
  });
  it('gives a width only to a single plot', () => {
    expect(prepareSpec(spec, rows, 300)).toHaveProperty('width', 300);
    expect(prepareSpec({ hconcat: [spec] }, rows, 300)).not.toHaveProperty('width');
    const facets = { ...spec, encoding: { ...spec.encoding, row: { field: 'n' } } };
    expect(prepareSpec(facets, rows, 300)).not.toHaveProperty('width');
  });
  it('fills a given height, also with an axis of names', () => {
    expect(prepareSpec(spec, rows, 300, 400)).toMatchObject({ height: 400, autosize: { type: 'fit' } });
    expect(prepareSpec({ ...spec, height: 90 }, rows, 300, 400)).toHaveProperty('height', 90);
  });
  it('writes short times at the axis unless the author has chosen a format', () => {
    const axis = (own?: object) => {
      const x = { ...spec.encoding.x, ...(own && { axis: own }) };
      const prepared = prepareSpec({ ...spec, encoding: { x } }, rows, 300);
      return (prepared.encoding as { x: { axis: object } }).x.axis;
    };
    expect(axis()).toHaveProperty('labelExpr');
    expect(axis({ format: '%H' })).toEqual({ format: '%H' });
  });
  it('says the year where a new one begins', async () => {
    const axisOf = async (...days: string[]) => {
      const points = days.map((day) => ({ hour: Date.parse(day), n: 1 }));
      const x = { field: 'hour', type: 'temporal' };
      const own = { ...spec, mark: 'point', encoding: { x } };
      const prepared = prepareSpec(own, new Map([['hours', points]]), 700);
      return new View(parse(compile(prepared as never).spec), { renderer: 'none' }).toSVG();
    };
    const years = await axisOf('2025-06-01', '2027-06-01');
    expect(years).toContain('>1 Jan 2026<');
    expect(years).toContain('>1 Jan 2027<');
    const day = await axisOf('2026-09-18', '2026-09-19');
    expect(day).toContain('>18 Sep<');
    expect(day).toContain('>06:00<');
  });
  it('does not touch times that the author brought', () => {
    const own = { ...spec, data: { values: [{ hour: '2026-09-18T06:00', n: 1 }] } };
    expect(JSON.stringify(prepareSpec(own, new Map(), 300))).not.toContain('utc');
  });
});

describe('chartRows', () => {
  const table = (numRows: number) =>
    ({
      numRows,
      info: {
        name: 't',
        columns: [
          { name: 'time', kind: 'time' },
          { name: 'n', kind: 'number' },
          { name: 'name', kind: 'text' },
          { name: 'ring', kind: 'list' },
        ],
      },
      get: () => 'EDDF',
      numbers: (name: string) => Float64Array.of(name === 'time' ? 60 : NaN),
    }) as unknown as ResultTable;
  it('turns seconds into milliseconds and missing numbers into null', () => {
    expect(chartRows(table(1))).toEqual([{ time: 60_000, n: null, name: 'EDDF' }]);
  });
  it('refuses a table that would stop the page', () => {
    expect(() => chartRows(table(MOST_ROWS + 1))).toThrow('100,001 rows');
  });
});
