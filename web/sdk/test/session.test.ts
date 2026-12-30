import { DEFAULT_AERO } from '../src/aero/kinds.ts';
import { describe, expect, it } from 'vitest';
import { readGeneral, readSession, readState, sessionOf, splitSession } from '../src/session.ts';
import { cameraFor, fitState, initialState } from '../src/state.ts';
import type { ViewerState } from '../src/types.ts';

const full: ViewerState = {
  dataset: 'germany-day',
  timeWindow: [100, 200.5],
  recurring: { days: [0, 4], from: 79200, to: 21600, zone: 'Europe/Berlin' },
  cursor: 150,
  playback: { speed: 300, trail: 50, window: [100, 180] },
  altitude: [null, 3000],
  filter: {
    text: 'dlh*',
    columns: { typecode: { in: ['A320', null] }, altitude_max_m: { min: 5 }, callsign: { match: 'dlh *' } },
    attributes: {
      'airports.runways': { columns: { movement: { in: ['landing'] }, time: { min: 5 } } },
      'holding.turns': { none: true },
      'points.squawk': { columns: { value: { in: ['7000'] }, share: { min: 50 } } },
      'points.my column. v2 [m/s]': { columns: { lowest: { min: 1, max: 2 } } },
      'points.callsign': { columns: { value: { match: 'dlh*' } } },
      'labels.eddh-rules.rules': { columns: { value: { in: ['vfr'] }, agreement: { in: ['agreed'] } } },
      'labels.My_set.flight-rules': { none: true },
    },
    area: {
      polygon: [
        [1, 2],
        [3, 4],
        [5, 6],
      ],
    },
    flights: { ids: [1, 9_757_006_339], label: 'Arrivals EDDF', version: 'v1', from: 'airports.movements' },
  },
  selection: [1, 9_757_006_339],
  camera: { longitude: 10, latitude: 50, zoom: 5.5, pitch: 40, bearing: -20 },
  view: { mode: '3d', exaggeration: 15 },
  theme: 'dark',
  style: { width: 2, opacity: 0.5, color: { by: 'typecode', values: { A320: '#ff0000' }, other: 'grey' } },
  analyses: [
    {
      analysis: 'density.map',
      params: { width: 5, log: true, bands: ['low', null] },
      follow: true,
      layers: { cells: { visible: false, opacity: 0.4 } },
    },
  ],
  showTracks: false,
  aero: {
    sets: ['openaip/DE/2026-12-28'],
    ...{ airspaces: true, kinds: ['ctr', 'tma'], classes: ['C', null], labels: false },
    ...{ airports: true, runways: false, navaids: true, points: false },
    ...{ pointKinds: ['vfr'], procedures: false, procedureKinds: ['approach', 'sid'] },
    ...{ procedureAirports: ['EDDH'], procedureRunways: ['EDDH/23'], selected: null },
    selectedProcedure: { set: 'files/DFS/2026-12-28', uid: 'a1', name: 'AMLUH 4B' },
  },
};

describe('saved views', () => {
  it('come back as they were, also as text', () => {
    expect(readSession(JSON.parse(JSON.stringify(sessionOf(full))))).toEqual(full);
    expect(readSession(sessionOf(initialState()))).toEqual(initialState());
  });

  it('lose only the parts that make no sense', () => {
    const broken = {
      ...sessionOf(full),
      timeWindow: [200, 100],
      recurring: { days: [9], from: null, to: null, zone: 'UTC' },
      aero: { sets: ['a'] },
      cursor: 'now',
      playback: { speed: 0, trail: 5 },
      altitude: [3000, 10],
      camera: { ...full.camera, latitude: 950 },
      view: { mode: '4d', exaggeration: 1 },
      theme: 'pink',
      selection: [1, 'x'],
      analyses: 'all',
      showTracks: 1,
      surprise: true,
    };
    expect(Object.keys(readSession(broken)).sort()).toEqual(['dataset', 'filter', 'style']);
  });

  it('from before there were procedures show them as at first', () => {
    const old = {
      ...{ sets: ['a/b/c'], airspaces: true, kinds: null, classes: null, labels: true, airports: false },
      ...{ runways: false, navaids: false, points: true, selected: { set: 'a/b/c', uid: '1', name: 'CTR' } },
    };
    expect(readSession({ aero: old }).aero).toEqual({ ...DEFAULT_AERO, ...old });
    const odd = {
      ...{ procedureKinds: ['sid', 'nix'], pointKinds: ['nix'], procedures: 1, procedureAirports: [7] },
      selectedProcedure: { set: 'a/b/c' },
    };
    expect(readSession({ aero: { ...old, ...odd } }).aero).toMatchObject({
      ...{ procedureKinds: ['sid'], pointKinds: null, procedures: true, procedureAirports: null },
      selectedProcedure: null,
    });
  });

  it('lose single conditions, areas and style values that make no sense', () => {
    const read = readSession({
      filter: {
        text: 5,
        columns: { a: { in: [{}] }, b: { min: '3' }, c: { max: 3, min: null }, d: null, e: { in: [] } },
        area: {
          polygon: [
            [1, 2],
            [3, 4],
            [5, NaN],
          ],
        },
      },
      style: { width: -1, opacity: 5, color: { by: 'altitude', scale: 7, values: { x: 1, y: '#fff' } } },
    });
    expect(read).toEqual({
      filter: {
        ...{ text: '', columns: { c: { max: 3 }, e: { in: [] } }, attributes: {} },
        ...{ area: null, flights: null },
      },
      style: { color: { by: 'altitude', values: { y: '#fff' } } },
    });
  });

  it('lose recurring times that no clock shows', () => {
    const good = { days: [4, 0, 0], from: 79200, to: 21600, zone: 'europe/berlin' };
    const read = (change: object) =>
      readSession({ theme: 'dark', recurring: { ...good, ...change } }).recurring;
    expect(read({})).toEqual({ days: [0, 4], from: 79200, to: 21600, zone: 'Europe/Berlin' });
    expect(read({ from: null, to: null })).toMatchObject({ from: null, to: null });
    expect(read({ days: null, from: 0, to: 86400 })).toBeNull(); // leaves nothing out
    const wrong = [
      { days: [] },
      { days: [1.5] },
      { days: [-1] },
      { days: 'Mon' },
      { from: -1 },
      { from: 86400 },
    ];
    for (const change of [...wrong, { to: 90000 }, { to: '9' }, { zone: 'Hamburg' }, { zone: 5 }]) {
      expect(read(change), JSON.stringify(change)).toBeUndefined();
    }
  });

  it('lose conditions on attributes that make no sense, but do not turn a filter into another one', () => {
    const attributes = {
      'airports.runways': { columns: { runway: { in: ['23'] }, time: { min: 'x' } } },
      ...{ 'a.none': { none: true }, 'a.any': { columns: {} }, 'a.off': { none: false } },
      ...{ 'a.broken': { columns: { runway: 5 } }, nonsense: { none: true }, 'a.b.c': { none: true } },
      ...{ 'labels.set': { none: true }, 'labels.a.b.c': { none: true }, 'points.': { none: true } },
      ...{
        [`points.${'x'.repeat(300)}`]: { none: true },
        '.b': { none: true },
        'labels.a.b c': { none: true },
      },
    };
    expect(readSession({ filter: { attributes } }).filter!.attributes).toEqual({
      'airports.runways': { columns: { runway: { in: ['23'] } } },
      ...{ 'a.none': { none: true }, 'a.any': { columns: {} } },
    });
  });

  it('lose texts to match that are empty, too long, or no texts', () => {
    const read = (match: unknown) =>
      readSession({ filter: { columns: { callsign: { match } } } }).filter!.columns.callsign;
    expect(read(' d *')).toEqual({ match: ' d *' });
    expect(read('x'.repeat(300))).toEqual({ match: 'x'.repeat(300) });
    for (const wrong of ['', 'x'.repeat(301), 5, null, ['a']]) expect(read(wrong)).toBeUndefined();
  });

  it('take the analysis or plugin that chose the flights only by a name of a plugin', () => {
    const from = (name: string) =>
      readSession({ filter: { flights: { ids: [1], version: 'v1', from: name } } }).filter!.flights!.from;
    expect(from('airports.movements')).toBe('airports.movements');
    for (const wrong of ['points.squawk', 'labels.a.b', 'labels.movements', 'airports']) {
      expect(from(wrong)).toBeUndefined();
    }
  });

  it('keep an airspace as the area, if it is named completely', () => {
    const area = (airspace: unknown) => readSession({ filter: { area: { airspace } } }).filter!.area;
    const airspace = { set: 'openaip/DE/2026-12-28', uid: 'x1', name: 'CTR HAMBURG' };
    expect(area(airspace)).toEqual({ airspace });
    expect(area({ ...airspace, name: 5 })).toEqual({ airspace: { ...airspace, name: 'x1' } });
    expect(area({ set: 'a' })).toBeNull();
    expect(area(null)).toBeNull();
  });

  it('lose lists and texts that would keep the page busy', () => {
    const many = (length: number) => Array.from({ length }, (_, i) => i);
    const columns = Object.fromEntries(many(80).map((i) => [`c${i}`, { min: i }]));
    const read = readSession({ filter: { text: 'x '.repeat(5000), columns } });
    expect(read.filter!.text).toHaveLength(300);
    expect(Object.keys(read.filter!.columns)).toHaveLength(50);
    const long = readSession({
      filter: {
        columns: { a: { in: many(1001) } },
        area: { polygon: many(201).map((i) => [i / 10, i % 7]) },
      },
    });
    expect(long.filter).toEqual({ text: '', columns: {}, attributes: {}, area: null, flights: null });
  });

  it('lose analyses that make no sense, and keep the others', () => {
    const good = { analysis: 'density.map', params: {}, follow: false, layers: {} };
    const read = readSession({
      analyses: [
        good,
        good,
        { ...good, analysis: '../../etc' },
        {
          ...good,
          analysis: 'a.b',
          params: { n: 5 },
          follow: 'yes',
          layers: { x: { opacity: 7, visible: 1 }, y: 3 },
        },
        null,
        { ...good, analysis: 'c.d', params: 5 },
        { analysis: 'big.one', params: { text: 'x'.repeat(30_000) } },
      ],
      showTracks: 'no',
    });
    expect(read.analyses!.map(({ analysis }) => analysis)).toEqual(['density.map', 'a.b']);
    expect(read.analyses![1]).toMatchObject({ params: { n: 5 }, follow: false });
    expect(JSON.stringify(read.analyses![1]!.layers)).not.toContain('7');
    expect(read).not.toHaveProperty('showTracks');
  });

  it('lose chosen flights that are no numbers', () => {
    const read = (flights: unknown) => readSession({ filter: { flights } }).filter!.flights;
    expect(read({ ids: [1, 'x'], label: 'a', version: 'v' })).toBeNull();
    expect(read({ ids: [1], label: 'a' })).toBeNull();
    expect(read({ ids: [1], label: 'a', version: 'v' })).toEqual({ ids: [1], label: 'a', version: 'v' });
  });

  it('keep an automatic opacity', () => {
    expect(readSession({ style: { opacity: 'auto' } }).style).toEqual({ opacity: 'auto' });
  });

  it('cannot reach the prototype of objects', () => {
    const read = readSession(JSON.parse('{"filter": {"columns": {"__proto__": {"min": 1}}}}'));
    expect(Object.getPrototypeOf(read.filter!.columns)).toBe(Object.prototype);
    expect(({} as { min?: number }).min).toBeUndefined();
  });

  it('are refused if they are something else', () => {
    for (const value of [null, 'text', 7, [], {}, { hello: 1 }]) {
      expect(() => readSession(value)).toThrow('not a saved view');
    }
    expect(() => readSession({ ...sessionOf(full), version: 2 })).toThrow('newer version');
  });
});

describe('fitState', () => {
  const recording = { start: 1000, end: 2000, version: 'v1' };
  const flights = { indexOf: (id: number) => (id < 10 ? id : -1) };
  const fit = (state: Partial<ViewerState>) => fitState(state, recording, flights);

  it('leaves a view alone that fits', () => {
    const state: Partial<ViewerState> = {
      timeWindow: [1400, 1500],
      cursor: 1500,
      playback: { speed: 10, trail: 100, window: [1200, 1800] },
      selection: [3],
    };
    expect(fit(state)).toEqual({ state, outside: false });
  });

  it('cuts times to the recording and drops flights that are gone, and the name of the dataset', () => {
    const { state } = fit({ dataset: 'other', timeWindow: [500, 1100], selection: [3, 99] });
    expect(state).toEqual({ timeWindow: [1000, 1100], cursor: null, selection: [3] });
  });

  it('shows the whole recording if nothing of the period is left', () => {
    for (const cursor of [null, 5000]) {
      const { state, outside } = fit({ timeWindow: [4000, 5000], cursor });
      expect(outside).toBe(true);
      expect(state).toMatchObject({ timeWindow: [1000, 2000], cursor: null });
    }
  });

  it('takes the trail from the window of an old view that was saved during playback', () => {
    expect(fit({ timeWindow: [1300, 1500], cursor: 1500 }).state.playback).toEqual({
      speed: 60,
      trail: 200,
      window: [1000, 2000],
    });
  });

  it('drops flights that were chosen in another version of the dataset, but not the other filters', () => {
    const filter = (version: string) => ({
      ...{ text: 'dlh', columns: {}, attributes: {}, area: null },
      flights: { ids: [1], label: 'Arrivals', version },
    });
    expect(fit({ filter: filter('v1') }).state.filter).toEqual(filter('v1'));
    expect(fit({ filter: filter('v0') }).state.filter).toEqual({ ...filter('v0'), flights: null });
  });

  it('adds nothing that the view does not have', () => {
    expect(fit({ theme: 'dark' })).toEqual({ state: { theme: 'dark' }, outside: false });
  });
});

describe('cameraFor', () => {
  /** Pixels from the middle of the map to a point, in the Mercator projection with 512 pixels at zoom 0. */
  const pixels = (camera: ViewerState['camera'], longitude: number, latitude: number): [number, number] => {
    const y = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * (180 / Math.PI);
    const scale = (512 * 2 ** camera.zoom) / 360;
    return [(longitude - camera.longitude) * scale, (y(latitude) - y(camera.latitude)) * scale];
  };

  it('shows the whole box, as large as possible', () => {
    const camera = cameraFor([5.5, 47, 15.5, 55.5], 1600, 900);
    const [, top] = pixels(camera, 5.5, 55.5);
    const [left, bottom] = pixels(camera, 5.5, 47);
    expect(top).toBeGreaterThan(380);
    expect(top).toBeLessThanOrEqual(450);
    expect(bottom).toBeCloseTo(-top, 3);
    expect(left).toBeGreaterThan(-800);
  });

  it('works across the 180th meridian, for the whole world and for a single point', () => {
    expect(cameraFor([170, -10, -170, 10], 1000, 1000).longitude).toBeCloseTo(-180);
    expect(cameraFor([-180, -90, 180, 90], 1000, 600).zoom).toBeGreaterThanOrEqual(0);
    expect(cameraFor([10, 50, 10, 50], 1000, 1000).zoom).toBe(12);
    expect(cameraFor([10, 50, 11, 51], 0, 0).zoom).toBeGreaterThanOrEqual(0);
  });
});

describe('what is kept for the next start', () => {
  const now = { speed: 60, trail: 1800 };
  const asText = (value: unknown): unknown => JSON.parse(JSON.stringify(value));

  it('is in two parts, and nothing of the state gets lost', () => {
    const { general, state } = splitSession(full);
    const { dataset: _dataset, ...rest } = full;
    const read = { ...readState(asText(state), full.playback), ...readGeneral(asText(general)) };
    expect({ ...read, playback: { ...read.playback, window: [100, 180] } }).toEqual(rest);
    expect(Object.keys(general).sort()).toEqual(['aero', 'playback', 'style', 'theme', 'version', 'view']);
    expect(general.playback).toEqual({ speed: 300, trail: 50, window: null });
  });

  it('gives a recording the speed of now, and its own window', () => {
    const { state } = splitSession(full);
    expect(readState(state, now).playback).toEqual({ ...now, window: [100, 180] });
    // Also if somebody puts more into it.
    expect(Object.keys(readState(sessionOf(full), now))).not.toContain('theme');
  });

  it('is nothing if it is damaged, old or newer', () => {
    for (const value of [null, 'x', [], {}, { version: 99, theme: 'dark' }, { theme: 7 }]) {
      expect(readGeneral(value)).toEqual({});
      expect(readState(value, now)).toEqual({});
    }
    expect(readGeneral({ theme: 'dark', view: 5, playback: { speed: -1 } })).toEqual({ theme: 'dark' });
  });
});
