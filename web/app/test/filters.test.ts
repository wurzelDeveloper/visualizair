import type { FlightFilter, OpenDataset } from '@visualizair/sdk';
import { describe, expect, it } from 'vitest';
import { altitudeLevels, topOf } from '../src/filters/altitudeLevels';
import { columnIndex, countValues, endsLow, filterColumns, toggleValue } from '../src/filters/columnIndex';
import { chips, passingWithout, passingWithoutBand } from '../src/filters/filterState';
import { flightTable } from './table';

const none: FlightFilter = { text: '', columns: {}, area: null, flights: null };

describe('columnIndex', () => {
  it('counts values, and treats empty text and NaN as missing', () => {
    const flights = flightTable({ typecode: ['A320', '', null, 'A320'], n: Float32Array.of(1, NaN, NaN, 2) });
    const types = columnIndex(flights, 'typecode')!;
    expect(types.values).toEqual(['A320', null]);
    expect([...countValues(types, null)]).toEqual([2, 2]);
    expect([...countValues(types, Uint8Array.of(1, 1, 0, 0))]).toEqual([1, 1]);
    expect(columnIndex(flights, 'n')!.values).toEqual([1, null, 2]);
    expect(columnIndex(flights, 'nothing')).toBeNull();
  });
});

describe('filterColumns', () => {
  it('offers what can filter something', () => {
    const many = 600;
    const flights = flightTable({
      kind: Array.from({ length: many }, () => 'flight'),
      typecode: Array.from({ length: many }, (_, i) => (i % 2 ? 'A320' : 'B738')),
      rules: Array.from({ length: many }, (_, i) => (i % 2 ? 'VFR' : null)),
      remark: Array.from({ length: many }, (_, i) => `note ${i}`),
      noise: Float32Array.from({ length: many }, (_, i) => i),
      group: Float32Array.from({ length: many }, (_, i) => i % 3),
      altitude_max_m: new Float32Array(many),
    });
    const found = filterColumns(flights, ['rules', 'remark', 'noise', 'group']);
    expect(found).toEqual({
      categories: ['typecode', 'rules', 'group'],
      ranges: ['altitude_max_m', 'noise'],
    });
  });
});

it('adds and removes values, down to no condition', () => {
  expect(toggleValue(undefined, null)).toEqual({ in: [null] });
  expect(toggleValue({ in: ['a'] }, 'b')).toEqual({ in: ['a', 'b'] });
  expect(toggleValue({ in: ['a'] }, 'a')).toBeNull();
});

describe('passingWithout', () => {
  const flights = flightTable({
    flight_id: Float64Array.of(0, 1, 2),
    callsign: ['DLH1', 'DLH2', 'BAW1'],
    kind: ['flight', 'ground', 'ground'],
  });
  it('ignores the condition of the column itself, but no other', () => {
    const filter = { ...none, text: 'dlh', columns: { kind: { in: ['flight'] } } };
    const current = { flights, visible: Uint8Array.of(1, 0, 0) } as unknown as OpenDataset;
    expect([...passingWithout(current, filter, [null, null], 'kind')]).toEqual([1, 1, 0]);
    expect(passingWithout(current, filter, [null, null], 'typecode')).toBe(current.visible);
  });
  it('knows the flights of the area', () => {
    const filter = { ...none, columns: { kind: { in: ['flight'] } }, area: { polygon: [] } };
    const current = { flights, visible: Uint8Array.of(0, 0, 0), areaIds: [2] } as unknown as OpenDataset;
    expect([...passingWithout(current, filter, [null, null], 'kind')]).toEqual([0, 0, 1]);
  });
});

it('knows what would pass without the altitude band', () => {
  const flights = flightTable({
    altitude_min_m: Float32Array.of(0, 5000),
    altitude_max_m: Float32Array.of(1000, 9000),
  });
  const current = { flights, visible: Uint8Array.of(1, 0), areaIds: null } as unknown as OpenDataset;
  expect([...passingWithoutBand(current, none, [null, 2000])]).toEqual([1, 1]);
  expect(passingWithoutBand(current, none, [null, null])).toBe(current.visible);
});

it('counts the flights that were last received low in the air', () => {
  // Flight 0 climbs away after a low stretch, 1 ends low, 2 ends low but was seen on the ground, 3 is filtered out.
  const airborne = {
    flight: Int32Array.of(0, 0, 1, 2, 3, 4),
    altitudeEnd: Float32Array.of(300, 9000, 600, 100, 200, NaN),
  };
  const reasons = ['air', 'air', 'ground', 'air', 'air'];
  expect(endsLow(airborne, reasons, Uint8Array.of(1, 1, 1, 0, 1), 1524)).toBe(1);
});

it('puts every active filter into words', () => {
  const filter: FlightFilter = {
    text: ' dlh* ',
    columns: {
      kind: { in: ['ground'] },
      typecode: { in: ['A', 'B', 'C', 'D', null] },
      duration_s: { min: 1800 },
      altitude_max_m: { min: 304.8, max: 3048 },
      first_seen: { min: 1789689600 },
    },
    area: {
      polygon: [
        [0, 0],
        [1, 0],
        [1, 1],
      ],
    },
    flights: { ids: [4, 7], label: 'Arrivals EDDF', version: '1' },
  };
  const flights = flightTable({ first_seen: Float64Array.of(0) }, { first_seen: 'date' });
  expect(chips(filter, [null, 3048], flights).map((chip) => chip.text)).toEqual([
    '“dlh*”',
    'Altitude up to 10,000 ft',
    'Kind: Never airborne',
    'Type: A, B and 3 more',
    'Duration from 30 min',
    'Highest 1,000 to 10,000 ft',
    'first_seen from 2026-09-18',
    'Area with 3 corners',
    'Arrivals EDDF · 2 flights',
  ]);
  expect(chips(none, [null, null], flights)).toEqual([]);
});

it('counts flights in every step of altitude between their lowest and highest point', () => {
  const flights = flightTable({
    altitude_min_m: Float32Array.of(0, 700, NaN),
    altitude_max_m: Float32Array.of(1000, 1000, NaN),
  });
  // 0 to 3,281 ft, and 2,297 to 3,281 ft
  expect([...altitudeLevels(flights, null, 5)]).toEqual([1, 1, 2, 2, 0]);
  expect([...altitudeLevels(flights, Uint8Array.of(0, 1, 1), 5)]).toEqual([0, 0, 1, 1, 0]);
  expect(topOf(flights)).toBe(5000);
});

it('a flight at 37,000 ft counts from 37,000 ft, however the metres were rounded', () => {
  const metres = 37_000 * 0.3048;
  for (const altitude of [metres - 0.001, metres, metres + 0.001]) {
    const flights = flightTable({
      altitude_min_m: Float32Array.of(altitude),
      altitude_max_m: Float32Array.of(altitude),
    });
    expect(altitudeLevels(flights, null, 40).indexOf(1)).toBe(37);
    expect(topOf(flights)).toBe(37_000);
  }
});

it('one balloon does not stretch the altitude band', () => {
  const highest = new Float32Array(2000).fill(12000); // 39,370 ft
  highest[7] = 30000;
  expect(topOf(flightTable({ altitude_max_m: highest }))).toBe(40000);
});
