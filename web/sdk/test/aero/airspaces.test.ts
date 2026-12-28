import { describe, expect, it } from 'vitest';
import { AirspaceSet } from '../../src/aero/airspaceSet.ts';
import { type Choice, chosenVolumes, countAirspaces } from '../../src/aero/choice.ts';
import { DEFAULT_KINDS, kindLook } from '../../src/aero/kinds.ts';
import { LOOK_BYTES, type AirspaceLooks } from '../../src/aero/looks.ts';
import { PlaceIndex } from '../../src/aero/placeIndex.ts';
import { builtIn } from '../style/table.ts';
import { airspaces, square, type VolumeRow } from './sets.ts';

const everything: Choice = { kinds: null, classes: null, altitude: [null, null] };

describe('the airspaces at a place', () => {
  const at = (rows: VolumeRow[], longitude: number, latitude: number): number[] => {
    const table = airspaces(rows);
    return new PlaceIndex(table).at(longitude, latitude, new Uint8Array(rows.length).fill(1));
  };

  it('finds all that lie above each other', () => {
    const rows = [
      { uid: 'a', polygons: [[square(8, 50)]] },
      { uid: 'b', polygons: [[square(8.5, 50.5)]] },
      { uid: 'c', polygons: [[square(20, 50)]] },
    ];
    expect(at(rows, 8.7, 50.7)).toEqual([0, 1]);
    expect(at(rows, 8.2, 50.2)).toEqual([0]);
    expect(at(rows, 7.9, 50.2)).toEqual([]);
    expect(at(rows, 8.2, 51.1)).toEqual([]);
  });

  it('leaves holes out, and an island in a hole in', () => {
    const rows = [{ uid: 'a', polygons: [[square(0, 0, 10), square(2, 2, 6)], [square(4, 4, 2)]] }];
    expect(at(rows, 1, 1)).toEqual([0]);
    expect(at(rows, 3, 3)).toEqual([]);
    expect(at(rows, 5, 5)).toEqual([0]);
  });

  it('knows each part of an airspace on both sides of the 180th meridian', () => {
    const rows = [{ uid: 'a', polygons: [[square(170, -40, 10)], [square(-180, -40, 10)]] }];
    expect(at(rows, 179.5, -35)).toEqual([0]);
    expect(at(rows, -179.5, -35)).toEqual([0]);
    expect(at(rows, 0, -35)).toEqual([]);
    expect(new PlaceIndex(airspaces(rows)).box(0, 1)).toEqual([170, -40, -170, -30]);
  });

  it('is not misled by corners that have the latitude of the place', () => {
    const diamond: [number, number][] = [
      [0, -1],
      [1, 0],
      [0, 1],
      [-1, 0],
    ];
    const rows = [{ uid: 'a', polygons: [[diamond]] }];
    expect(at(rows, 0, 0)).toEqual([0]);
    expect(at(rows, -2, 0)).toEqual([]);
    expect(at(rows, 2, 0)).toEqual([]);
  });

  it('asks only the volumes that are on the map', () => {
    const table = airspaces([
      { uid: 'a', polygons: [[square(0, 0)]] },
      { uid: 'b', polygons: [[square(0, 0)]] },
    ]);
    expect(new PlaceIndex(table).at(0.5, 0.5, Uint8Array.of(0, 1))).toEqual([1]);
  });
});

describe('what is shown', () => {
  const shape = { polygons: [[square(0, 0)]] };
  const shown = (rows: VolumeRow[], choice: Partial<Choice>): string =>
    chosenVolumes(airspaces(rows), { ...everything, ...choice }).join('');

  it('follows kinds and classes', () => {
    const rows = [
      { ...shape, uid: 'a', kind: 'ctr', icao_class: 'D' },
      { ...shape, uid: 'b', kind: 'tma', icao_class: 'C' },
      { ...shape, uid: 'c', kind: 'danger', icao_class: null },
    ];
    expect(shown(rows, {})).toBe('111');
    expect(shown(rows, { kinds: ['ctr', 'danger'] })).toBe('101');
    expect(shown(rows, { classes: ['C', null] })).toBe('011');
    expect(shown(rows, { kinds: ['ctr', 'danger'], classes: [null] })).toBe('001');
    expect(shown(rows, { kinds: [] })).toBe('000');
  });

  it('needs only a volume that touches the altitude band', () => {
    const row = { ...shape, uid: 'a', lower_m: 762, upper_m: 3048 };
    expect(shown([row], { altitude: [3048, null] })).toBe('1');
    expect(shown([row], { altitude: [3049, null] })).toBe('0');
    expect(shown([row], { altitude: [null, 762] })).toBe('1');
    expect(shown([row], { altitude: [0, 761] })).toBe('0');
    expect(shown([row], { altitude: [1000, 1100] })).toBe('1');
  });

  it('shows a volume without a limit in every band that it could reach', () => {
    const missing = { ...shape, uid: 'a', lower_m: null, upper_m: null, lower_basis: 'missing' };
    const unlimited = { ...shape, uid: 'b', lower_m: 5000, upper_m: null, upper_basis: 'unlimited' };
    expect(shown([missing, unlimited], { altitude: [15000, null] })).toBe('11');
    expect(shown([missing, unlimited], { altitude: [null, 4000] })).toBe('10');
  });

  it('hides a part only while the larger airspace is there', () => {
    const rows = [
      { ...shape, uid: 'whole', kind: 'tma', upper_m: 3000 },
      { ...shape, uid: 'part', kind: 'sector', covered_by: 'whole', upper_m: 6000 },
      { ...shape, uid: 'other', kind: 'sector', covered_by: 'not in this set' },
    ];
    expect(shown(rows, {})).toBe('101');
    expect(shown(rows, { kinds: ['sector'] })).toBe('011');
    expect(shown(rows, { altitude: [5000, null] })).toBe('010');
  });

  it('counts airspaces and not volumes', () => {
    const table = airspaces([
      { ...shape, uid: 'a', icao_class: 'C' },
      { ...shape, uid: 'a', icao_class: 'D' },
      { ...shape, uid: 'a', icao_class: 'C' },
      { ...shape, uid: 'b', icao_class: 'C' },
      { ...shape, uid: 'c', icao_class: 'C' },
    ]);
    const counts = new Map<string | null, number>();
    countAirspaces(table, Uint8Array.of(1, 1, 1, 1, 0), table.classes, counts);
    expect(counts).toEqual(
      new Map([
        ['C', 2],
        ['D', 1],
      ]),
    );
  });
});

describe('the table', () => {
  const shape = { polygons: [[square(0, 0)]] };

  it('puts the volumes of an airspace together', () => {
    const table = airspaces([
      { ...shape, uid: 'a', name: 'ALPHA', lower_m: 0, upper_m: 762 },
      {
        ...{ ...shape, uid: 'a', name: 'ALPHA', icao_class: 'C', lower_m: 762, upper_m: null },
        ...{ upper_text: 'unlimited', upper_basis: 'unlimited' },
      },
      { ...shape, uid: 'b', name: 'BRAVO', match_key: 'k', designator: 'XXR1' },
    ]);
    expect(table.length).toBe(2);
    const alpha = table.airspace(0);
    expect(alpha.ref).toEqual({ set: 'test/XX/2026-01-01', uid: 'a', name: 'ALPHA' });
    expect(alpha.volumes.map(({ icaoClass, upper }) => [icaoClass, upper.metres, upper.text])).toEqual([
      ['D', 762, '2500 ft MSL'],
      ['C', null, 'unlimited'],
    ]);
    expect(table.airspace(1)).toMatchObject({ name: 'BRAVO', designator: 'XXR1', ref: { matchKey: 'k' } });
  });

  it('finds an airspace again whose number is new', () => {
    const table = airspaces([
      { ...shape, uid: 'n1', name: 'ALPHA', match_key: 'k1' },
      { ...shape, uid: 'n2', name: 'TWICE', match_key: 'k2' },
      { ...shape, uid: 'n3', name: 'TWICE', match_key: 'k3' },
    ]);
    expect(table.indexOf({ uid: 'n2', name: 'something' })).toBe(1);
    expect(table.indexOf({ uid: 'old', name: 'something', matchKey: 'k3' })).toBe(2);
    expect(table.indexOf({ uid: 'old', name: 'ALPHA' })).toBe(0);
    // Better nothing than the wrong one.
    expect(table.indexOf({ uid: 'old', name: 'TWICE' })).toBe(-1);
    expect(table.indexOf({ uid: 'old', name: 'ALPHA', matchKey: 'gone' })).toBe(-1);
  });

  it('may be empty, and says which column is missing', () => {
    expect(airspaces([]).length).toBe(0);
    expect(new PlaceIndex(airspaces([])).at(0, 0, new Uint8Array())).toEqual([]);
  });

  it('keeps letters beyond ASCII and texts that are missing', () => {
    const table = airspaces([
      { ...shape, uid: 'a', name: 'KÖLN', designator: 'X' },
      { ...shape, uid: 'b', name: 'ŁÓDŹ', designator: null },
      { ...shape, uid: 'c', name: '', designator: 'Y' },
    ]);
    expect(table.column('name')).toEqual(['KÖLN', 'ŁÓDŹ', '']);
    expect(table.column('designator')).toEqual(['X', null, 'Y']);
  });
});

it('tells the kinds apart that a pilot has to know', () => {
  const zone = kindLook('ctr', 'controlled', 'D');
  expect(zone.width).toBeGreaterThan(kindLook('tma', 'controlled', 'C').width);
  expect(kindLook('tma', 'controlled', 'E').opacity).toBeLessThan(kindLook('tma', 'controlled', 'C').opacity);
  // The areas of the German control centres, which cover the whole country.
  expect(kindLook('cta', 'controlled', null).rank).toBeLessThan(kindLook('tma', 'controlled', 'E').rank);
  expect(kindLook('danger', 'special_use', null).band).toBe('hatched');
  // A group of a newer server.
  expect(kindLook('new', 'new' as never, null).dash).toBe('dotted');
  expect(DEFAULT_KINDS).toContain('restricted');
  expect(DEFAULT_KINDS).not.toContain('airway');
});

it('shows an area of the user clearly, although it is large and has no heights', () => {
  const missing = { lower_m: null, upper_m: null, lower_basis: 'missing', upper_basis: 'missing' };
  const own = { ...missing, group: 'other', kind: 'other', icao_class: null };
  const rows: VolumeRow[] = [
    { uid: 'a', ...own, polygons: [[square(0, 40, 9)]] },
    { uid: 'b', ...own, upper_m: 3000, upper_basis: 'msl', polygons: [[square(0, 40, 0.1)]] },
  ];
  const set = new AirspaceSet(airspaces(rows), new AbortController().signal, () => {});
  set.choose({ ...everything, classes: null });
  const scene = {
    style: builtIn.dark,
    zoom: 6,
    size: [800, 600],
    altitudeScale: 0,
    beforeId: undefined,
  } as const;
  const [layer] = set.layers(scene).lines;
  const { texels } = (layer!.props as unknown as { looks: AirspaceLooks }).looks;
  const opacity = (row: number): number => texels[LOOK_BYTES * row + 3]!;
  const dash = (row: number): number => texels[LOOK_BYTES * row + 5]!;
  expect(opacity(0)).toBeGreaterThan(220);
  // Where one limit is given and the other not, something is missing.
  expect(opacity(1)).toBeLessThan(0.7 * opacity(0));
  expect(dash(1)).not.toBe(dash(0));
});
