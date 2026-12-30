import type { AttributesApi, AttributeTable, FlightFilter, OpenDataset } from '@visualizair/sdk';
import { describe, expect, it } from 'vitest';
import { altitudeLevels, topOf } from '../src/filters/altitudeLevels';
import {
  columnIndex,
  countValues,
  endsLow,
  filterColumns,
  formOf,
  toggleValue,
} from '../src/filters/columnIndex';
import { asksForTime, chips, passingWithout, passingWithoutBand } from '../src/filters/filterState';
import { valueText } from '../src/filters/values';
import { flightTable } from './table';

const none: FlightFilter = { text: '', columns: {}, area: null, flights: null, attributes: {} };

const columns = [
  { name: 'movement', title: 'Movement', unit: '', kind: 'text' },
  { name: 'airport', title: 'Airport', unit: '', kind: 'text' },
  { name: 'wait', title: 'Waiting', unit: 'min', kind: 'number' },
  { name: 'time', title: 'Time', unit: '', kind: 'time' },
];
/** What the page knows of "Runway use", with or without its table. */
const attributes = (table: Partial<AttributeTable> | null, status = 'ready') =>
  ({
    list: [
      { name: 'airports.runways', id: 'runways', plugin: 'airports', title: 'Runway use', description: '' },
    ],
    state: () => ({ status, table, progress: 0, text: '', error: null }),
  }) as unknown as AttributesApi;
const loaded = attributes({ columns: columns as AttributeTable['columns'] });
const around = { attributes: loaded, moments: null };
const inWords = (
  filter: Partial<FlightFilter>,
  known = loaded,
  more: { areaProblem: string | null } = { areaProblem: null },
) =>
  chips(
    { filter: { ...none, ...filter }, altitude: [null, null], recurring: null },
    { flights: flightTable({ flight_id: Float64Array.of(0) }), ...more },
    known,
  );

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
      notes: Array.from({ length: many }, () => ''),
    });
    const found = filterColumns(flights, ['rules', 'remark', 'noise', 'group', 'notes']);
    expect(found).toEqual({
      categories: ['typecode', 'rules', 'group'],
      ranges: ['altitude_max_m', 'noise'],
      others: ['kind', 'remark'],
      empty: ['notes'],
    });
    expect(['remark', 'kind', 'group', 'noise'].map((column) => formOf(flights, column))).toEqual([
      'search',
      'values',
      'values',
      'range',
    ]);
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
    expect([...passingWithout(current, filter, [null, null], around, 'kind')]).toEqual([1, 1, 0]);
    expect(passingWithout(current, filter, [null, null], around, 'typecode')).toBe(current.visible);
  });
  it('knows the flights of the area', () => {
    const filter = { ...none, columns: { kind: { in: ['flight'] } }, area: { polygon: [] } };
    const current = { flights, visible: Uint8Array.of(0, 0, 0), areaIds: [2] } as unknown as OpenDataset;
    expect([...passingWithout(current, filter, [null, null], around, 'kind')]).toEqual([0, 0, 1]);
  });
});

it('knows which filters ask for the time, so that the page says "at any time" only where it is true', () => {
  const runways = { attributes: { 'airports.runways': { columns: { movement: { in: ['landing'] } } } } };
  const withMoments = attributes({ hasMoments: true });
  expect(asksForTime({ ...none, text: 'dlh' }, withMoments)).toBe(false);
  expect(asksForTime({ ...none, ...runways }, withMoments)).toBe(true);
  expect(asksForTime({ ...none, ...runways }, attributes({ hasMoments: false }))).toBe(false);
  expect(asksForTime({ ...none, ...runways }, attributes(null))).toBe(false);
  expect(asksForTime({ ...none, area: { polygon: [] } }, withMoments)).toBe(true);
});

it('knows what would pass without the altitude band', () => {
  const flights = flightTable({
    altitude_min_m: Float32Array.of(0, 5000),
    altitude_max_m: Float32Array.of(1000, 9000),
  });
  const current = { flights, visible: Uint8Array.of(1, 0), areaIds: null } as unknown as OpenDataset;
  expect([...passingWithoutBand(current, none, [null, 2000], around)]).toEqual([1, 1]);
  expect(passingWithoutBand(current, none, [null, null], around)).toBe(current.visible);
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
      callsign: { match: 'dlh*' },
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
    attributes: { 'airports.runways': { columns: { movement: { in: ['landing'] } } } },
  };
  const recurring = { days: [0, 1, 2, 3, 4], from: 21600, to: 32400, zone: 'Europe/Berlin' };
  const current = {
    flights: flightTable({ first_seen: Float64Array.of(0) }, { first_seen: 'date' }),
    areaProblem: null,
  };
  expect(
    chips({ filter, altitude: [null, 3048], recurring }, current, loaded).map((chip) => chip.text),
  ).toEqual([
    '“dlh*”',
    'Altitude up to 10,000 ft',
    'Mon to Fri, 06:00 to 09:00 Europe/Berlin',
    'Area with 3 corners',
    'Runway use: landing',
    'Kind: Never airborne',
    'Type: A, B and 3 more',
    'Callsign: “dlh*”',
    'Duration from 30 min',
    'Highest 1,000 to 10,000 ft',
    'first_seen from 2026-09-18',
    'Arrivals EDDF · 2 flights',
  ]);
  expect(chips({ filter: none, altitude: [null, null], recurring: null }, current, loaded)).toEqual([]);
});

describe('the words for attributes', () => {
  const text = (columns: FlightFilter['columns']) =>
    inWords({ attributes: { 'airports.runways': { columns } } })[0]!.text;
  it('stand in the order of the table, whichever was chosen first', () => {
    expect(text({ airport: { in: ['EDDH', 'EDDW'] }, movement: { in: ['landing'] } })).toBe(
      'Runway use: landing, EDDH or EDDW',
    );
    expect(text({ time: { min: 1789689600 }, wait: { min: 5 }, airport: { in: [null] } })).toBe(
      'Runway use: No value, Waiting from 5 min, Time from 2026-09-18 00:00:00',
    );
  });
  it('name a text that values have in common, and values by the names that people gave them', () => {
    expect(text({ airport: { match: 'ED' }, movement: { in: ['landing'] } })).toBe(
      'Runway use: landing, “ED”',
    );
    const values = [{ id: 'vfr', title: 'Visual', color: null, retired: false }];
    const named = attributes({
      columns: [{ name: 'value', title: 'Rules', unit: '', kind: 'text', values }],
    } as never);
    const filter = { attributes: { 'airports.runways': { columns: { value: { in: ['vfr', 'other'] } } } } };
    expect(inWords(filter, named)[0]!.text).toBe('Runway use: Visual or other');
  });
  it('say when a filter hides nothing', () => {
    const none = { attributes: { 'airports.runways': { none: true as const } } };
    expect(inWords(none)[0]).toMatchObject({ text: 'Runway use: none', idle: undefined });
    expect(inWords(none, attributes(null, 'loading'))[0]!.idle).toContain('is being calculated');
    expect(inWords(none, attributes(null, 'failed'))[0]!.idle).toContain('hides nothing');
  });
  it('say when a new version of the plugin does not have a column any more', () => {
    const gone = { attributes: { 'airports.runways': { columns: { stand: { in: ['A1'] } } } } };
    expect(inWords(gone)[0]!.idle).toBe('There is no “stand” any more, so it hides nothing.');
    const known = { attributes: { 'airports.runways': { columns: { airport: { in: ['EDDH'] } } } } };
    expect(inWords(known)[0]!.idle).toBeUndefined();
  });
  it('say when the recording does not have a column, or a table is calculated again', () => {
    const operator = { columns: { operator: { in: ['a'] } } };
    expect(inWords(operator)[0]!.idle).toContain('no column “operator”, so it hides nothing');
    expect(inWords({ columns: { flight_id: { min: 1 } } })[0]!.idle).toBeUndefined();
    const none = { attributes: { 'airports.runways': { none: true as const } } };
    const again = attributes(loaded.state('airports.runways').table, 'loading');
    expect(inWords(none, again)[0]!.idle).toContain('It is being calculated again');
  });
  it('say when nobody knows which flights are in the area', () => {
    const area = { airspace: { set: 's', uid: 'u', name: 'CTR Hamburg' } };
    expect(inWords({ area })[0]!.idle).toBeUndefined();
    expect(inWords({ area }, loaded, { areaProblem: 'gone' })[0]!.idle).toContain('hides nothing');
  });
  it('and an airspace as area is named', () => {
    const area = { airspace: { set: 's', uid: 'u', name: 'CTR Hamburg' } };
    expect(inWords({ area })[0]!.text).toBe('Through CTR Hamburg');
  });
});

it('shows each kind of value of a table in words', () => {
  const column = (kind: string, values?: object[]) => ({ kind, values }) as never;
  const rules = [{ id: 'ifr', title: 'Instrument', color: '#123456', retired: true }];
  expect(valueText(column('text', rules), 'ifr')).toBe('Instrument');
  expect(valueText(column('text', rules), 'ifr2')).toBe('ifr2');
  expect(valueText(column('number'), 7000)).toBe('7,000');
  expect(valueText(column('time'), 1789689600)).toBe('2026-09-18 00:00:00');
  expect([true, false, null].map((value) => valueText(column('boolean'), value))).toEqual([
    'Yes',
    'No',
    'No value',
  ]);
  expect(valueText(null, '7000')).toBe('7000');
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
