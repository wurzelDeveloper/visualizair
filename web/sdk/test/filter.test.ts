import { describe, expect, it } from 'vitest';
import { facet, visibleFlights } from '../src/filter.ts';
import type { FlightFilter, FlightTable } from '../src/types.ts';
import { flightsOf } from './table.ts';
import { atMost } from './speed';

const flights = flightsOf({
  flight_id: [3, 7, 9, 20],
  callsign: ['DLH123', 'EWG9PL', null, 'DLH9'],
  callsigns: [2, 1, 0, 1],
  registration: ['D-AIAB', 'D-AEWA', 'N123.4', null],
  icao24: ['3c6444', '3c5eee', 'a0b1c2', '3c0009'],
  typecode: ['A320', 'A319', 'C172', 'A320'],
  altitude_max_m: [11000, 3000, null, 500],
  classification: ['VFR', '', null, 'IFR'],
});
const all: FlightFilter = { text: '', columns: {}, attributes: {}, area: null, flights: null };
const passing = (filter: Partial<FlightFilter>, ids: number[] | null = null): number[] =>
  [...visibleFlights(flights, { ...all, ...filter }, ids)].flatMap((flag, i) => (flag ? [i] : []));

const indices = (flags: Uint8Array): number[] => [...flags].flatMap((flag, i) => (flag ? [i] : []));

describe('visibleFlights', () => {
  it('passes everything without conditions', () => expect(passing({})).toEqual([0, 1, 2, 3]));

  it('finds text anywhere, ignores case, and combines words', () => {
    expect(passing({ text: 'dlh' })).toEqual([0, 3]);
    expect(passing({ text: '  A320   3C6 ' })).toEqual([0]);
    expect(passing({ text: 'nothing' })).toEqual([]);
  });

  it('searches only names, not numbers', () => expect(passing({ text: '11000' })).toEqual([]));

  it('takes a star for any text within one value', () => {
    expect(passing({ text: 'dlh9*' })).toEqual([3]);
    expect(passing({ text: '*9' })).toEqual([1, 3]);
    expect(passing({ text: 'd-a*a' })).toEqual([1]);
    expect(passing({ text: 'dlh*320' })).toEqual([]);
    expect(passing({ text: '*' })).toEqual([0, 1, 2, 3]);
  });

  it('treats characters of regular expressions as text', () => {
    expect(passing({ text: 'n123.4*' })).toEqual([2]);
    expect(passing({ text: 'n12..*4' })).toEqual([]);
    expect(passing({ text: '(' })).toEqual([]);
    expect(passing({ text: '[*' })).toEqual([]);
  });

  it('applies lists, with null for a missing or empty value', () => {
    expect(passing({ columns: { typecode: { in: ['A320', 'C172'] } } })).toEqual([0, 2, 3]);
    expect(passing({ columns: { classification: { in: [null] } } })).toEqual([1, 2]);
    expect(passing({ columns: { altitude_max_m: { in: [null, 500] } } })).toEqual([2, 3]);
    expect(passing({ columns: { typecode: { in: [] } } })).toEqual([]);
  });

  it('matches a text in one column by the same rules, with its spaces, and never "no value"', () => {
    const texts = ['DLH 12', 'dlh 1', 'x DLH 12', '', null, 'a\nb', '*'];
    const table = flightsOf({ note: texts, heavy: texts.map((_, i) => i > 2), n: texts.map((_, i) => i) });
    const matching = (match: string, column = 'note') =>
      indices(visibleFlights(table, { ...all, columns: { [column]: { match } } }, null));
    expect(matching('lh 1')).toEqual([0, 1, 2]);
    expect(matching('DLH 1*')).toEqual([0, 1]);
    expect(matching('dlh 1')).toEqual([0, 1, 2]);
    expect(matching('*2')).toEqual([0, 2]);
    expect(matching('d*h*1*')).toEqual([0, 1]);
    // Every part needs letters of its own.
    expect(matching('dlh 1*1')).toEqual([]);
    expect(matching('*')).toEqual([0, 1, 2, 5, 6]);
    expect(matching('a*b')).toEqual([5]);
    expect(matching('b*')).toEqual([]);
    expect(matching('true', 'heavy')).toEqual([]);
    expect(matching('1', 'n')).toEqual([]);
  });

  it('meets conditions of every form together', () => {
    const columns = { callsign: { match: 'dlh*' }, typecode: { in: ['A320'] }, altitude_max_m: { max: 600 } };
    expect(passing({ columns })).toEqual([3]);
  });

  it('is not kept busy by a text with many stars', () => {
    const table = flightsOf({ note: Array.from({ length: 1000 }, () => 'a'.repeat(2000)) });
    const begin = performance.now();
    const columns = { note: { match: `${'*a'.repeat(140)}*b*c` } };
    expect(indices(visibleFlights(table, { ...all, columns }, null))).toEqual([]);
    expect(performance.now() - begin).toBeLessThan(atMost(500));
  });

  it('applies ranges including their ends; a missing value is in no range', () => {
    expect(passing({ columns: { altitude_max_m: { min: 500, max: 3000 } } })).toEqual([1, 3]);
    expect(passing({ columns: { altitude_max_m: { min: 0 } } })).toEqual([0, 1, 3]);
  });

  it('leaves out flights that never reach the altitude band', () => {
    const table = flightsOf({ altitude_min_m: [0, 500, null], altitude_max_m: [400, 9000, null] });
    const inside = (low: number | null, high: number | null) =>
      [...visibleFlights(table, all, null, [low, high])].join('');
    expect(inside(null, null)).toBe('111');
    expect(inside(450, null)).toBe('010');
    expect(inside(null, 450)).toBe('100');
    expect(inside(300, 600)).toBe('110');
  });

  it('finds 37,000 ft with a limit of 37,000 ft, although the metres are rounded', () => {
    const metres = 37_000 * 0.3048;
    const altitudes = Float32Array.of(metres - 0.001, metres, metres + 0.001, metres - 1, metres + 1);
    const table = { length: 5, column: () => altitudes } as unknown as FlightTable;
    const range = (condition: { min?: number; max?: number }) =>
      [...visibleFlights(table, { ...all, columns: { altitude_max_m: condition } }, null)].join('');
    expect(range({ min: metres })).toBe('11101');
    expect(range({ max: metres })).toBe('11110');
  });

  it('hides nothing by a column that the dataset lacks, as it is with tables', () => {
    for (const condition of [{ in: ['x'] }, { in: [null] }, { match: 'x' }, { min: 1 }])
      expect(passing({ columns: { unknown: condition } })).toEqual([0, 1, 2, 3]);
  });

  it('combines the area with the rest and ignores it until the server has answered', () => {
    const area: FlightFilter['area'] = {
      polygon: [
        [0, 0],
        [1, 0],
        [1, 1],
      ],
    };
    expect(passing({ area }, [7, 20, 999])).toEqual([1, 3]);
    expect(passing({ area, text: 'dlh' }, [7, 20])).toEqual([3]);
    expect(passing({ area })).toEqual([0, 1, 2, 3]);
    expect(passing({ area: null }, [7])).toEqual([0, 1, 2, 3]);
  });

  it('keeps only the chosen flights that also pass the rest', () => {
    const chosen = (ids: number[]) => ({ ids, label: 'Arrivals EDDF', version: 'v1' });
    expect(passing({ flights: chosen([3, 20, 999]) })).toEqual([0, 3]);
    expect(
      passing({ flights: chosen([3, 20]), text: 'a320', columns: { altitude_max_m: { min: 600 } } }),
    ).toEqual([0]);
    expect(passing({ flights: chosen([]) })).toEqual([]);
  });

  it('is fast enough for a keystroke in a year of an airport', () => {
    const length = 157_684;
    const make = (value: (i: number) => string | number | null) => Array.from({ length }, (_, i) => value(i));
    const year = flightsOf({
      callsign: make((i) => (i % 50 ? `DLH${i % 9973}` : null)),
      registration: make((i) => `D-A${(i % 7919).toString(36)}`),
      icao24: make((i) => (i * 7).toString(16)),
      typecode: make((i) => `A${i % 300}`),
      altitude_max_m: make((i) => i % 12000),
    });
    const filter: FlightFilter = {
      text: 'dlh 12*',
      columns: { typecode: { in: ['A1', 'A2', 'A20'] }, altitude_max_m: { min: 100 } },
      attributes: {},
      area: null,
      flights: null,
    };
    visibleFlights(year, filter, null);
    const times = ['d', 'dl', 'dlh1', 'dlh* 3', '*9*1'].map((text) => {
      const begin = performance.now();
      visibleFlights(year, { ...filter, text, columns: {} }, null);
      return performance.now() - begin;
    });
    // 15 ms is the target on an idle machine; the limit leaves room for a busy one.
    expect(Math.min(...times)).toBeLessThan(atMost(15));
    expect(Math.max(...times)).toBeLessThan(atMost(60));
  });
});

describe('facet', () => {
  it('counts all and visible flights, the most frequent value first', () => {
    expect(facet(flights, 'typecode', Uint8Array.of(1, 0, 1, 0))).toEqual([
      { value: 'A320', count: 2, visible: 1 },
      { value: 'A319', count: 1, visible: 0 },
      { value: 'C172', count: 1, visible: 1 },
    ]);
    expect(facet(flights, 'classification')[0]).toEqual({ value: null, count: 2, visible: 2 });
    expect(facet(flights, 'altitude_max_m').map((entry) => entry.value)).toContain(null);
    expect(facet(flights, 'unknown')).toEqual([]);
  });
});
