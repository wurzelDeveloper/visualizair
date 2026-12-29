import { describe, expect, it, vi } from 'vitest';
import { flatMap, LabelBoard, type Projection, tiltedMap } from '../../src/aero/board.ts';
import { Columns } from '../../src/aero/columns.ts';
import { POINT_KINDS } from '../../src/aero/kinds.ts';
import { airspaceLabels, byImportance, shortLimit } from '../../src/aero/labels.ts';
import { PlaceIndex } from '../../src/aero/placeIndex.ts';
import { Airports, navaids, Points } from '../../src/aero/places.ts';
import { Region } from '../../src/aero/region.ts';
import { Runways } from '../../src/aero/runways.ts';
import { builtIn } from '../style/table.ts';
import type { PointKind } from '../../src/aero/types.ts';
import { airspaces, square, tableBytes, type VolumeRow } from './sets.ts';

const style = builtIn.dark;
const camera = (zoom: number, longitude = 0, latitude = 0) => ({
  ...{ longitude, latitude, zoom, pitch: 0, bearing: 0 },
});

describe('the texts of limits', () => {
  it.each([
    ['2500 ft MSL', '2500'],
    ['2500 ft AGL', '2500 AGL'],
    ['2500 ft', '2500'],
    ['FL 100', 'FL 100'],
    ['GND', 'GND'],
    ['unlimited', 'UNL'],
    ['not published', '?'],
    ['', '?'],
    ['0 m', '0'],
    ['1500 m MSL', '1500 m MSL'],
    ['4500 ft MSL, or 1000 ft AGL', '4500'],
  ])('%s is %s', (text, short) => expect(shortLimit(text)).toBe(short));
});

describe('the board', () => {
  it('gives each room away once', () => {
    const board = new LabelBoard(flatMap(8));
    expect(board.take(0, 0, 100, 20)).toBe(true);
    expect(board.take(90, 10, 190, 30)).toBe(false);
    expect(board.take(100, 0, 200, 20)).toBe(true);
    // What found no room has taken none.
    expect(board.take(150, 21, 250, 40)).toBe(true);
    // Also far to the west and north, where the numbers are negative.
    expect(board.take(-500, -500, -400, -480)).toBe(true);
    expect(board.take(-450, -490, -440, -485)).toBe(false);
  });

  it('knows the screen of a tilted map', () => {
    const view = { ...camera(9, 8.57, 50), pitch: 60 };
    const place = tiltedMap(view, [1600, 900], 1);
    const [x, y] = place(8.57, 50, 0)!;
    expect([x, y]).toEqual([expect.closeTo(800, 1), expect.closeTo(450, 1)]);
    expect(place(8.57, 50, 3000)![1]).toBeLessThan(y - 5);
    expect(place(8.57, 50.2, 0)![1]).toBeLessThan(y - 20);
    // Beside the picture, behind the camera, and too far away.
    expect(place(20, 50, 0)).toBeNull();
    expect(place(8.57, 47, 0)).toBeNull();
    expect(place(8.57, 53, 0)).toBeNull();
    // The other side of the 180th meridian is near.
    const east = tiltedMap({ ...view, longitude: 179.9 }, [1600, 900], 1);
    expect(east(-179.9, 50, 0)![0]).toBeGreaterThan(800);
  });
});

describe('the labels of airspaces', () => {
  const labels = (
    rows: VolumeRow[],
    zoom: number,
    always = false,
    projection: Projection = flatMap(zoom),
  ) => {
    const table = airspaces(rows);
    const index = new PlaceIndex(table);
    const order = byImportance(
      table,
      index,
      rows.map((_, row) => row),
    );
    const board = new LabelBoard(projection);
    return airspaceLabels(table, index, order, { style, region: new Region(camera(zoom)), board, always });
  };
  const texts = (made: ReturnType<typeof labels>) => made.pieces.map(({ text }) => text);

  it('are a fraction with the class before it and the name above', () => {
    const made = labels([{ uid: 'a', name: 'TESTTOWN', polygons: [[square(-0.5, -0.5)]], label: [0, 0] }], 9);
    expect(texts(made)).toEqual(['D', '2500', 'GND', 'TESTTOWN']);
    expect(made.bars).toHaveLength(1);
    const [letter, top, bottom, name] = made.pieces;
    expect(top!.offset[1]).toBeLessThan(0);
    expect(bottom!.offset[1]).toBeGreaterThan(0);
    expect(name!.offset[1]).toBeLessThan(top!.offset[1]);
    expect(letter!.offset[0]).toBeLessThan(0);
  });

  it('are only a name for an area that has no heights', () => {
    const missing = { lower_basis: 'missing', upper_basis: 'missing', lower_text: '', upper_text: '' };
    const shape = { uid: 'a', polygons: [[square(-0.5, -0.5)]], label: [0, 0] as [number, number] };
    const own = { ...shape, ...missing, name: 'Noise study', group: 'other', icao_class: null };
    const made = labels([own], 9);
    expect(texts(made)).toEqual(['Noise study']);
    expect(made.bars).toEqual([]);
    expect(texts(labels([{ ...own, group: 'controlled' }], 9))).toEqual(['?', '?', 'Noise study']);
  });

  it('wait until their airspace is large enough', () => {
    const name = 'TESTTOWN SECTOR SOUTH';
    const row: VolumeRow = { uid: 'a', name, polygons: [[square(-0.05, -0.05, 0.1)]], label: [0, 0] };
    expect(texts(labels([row], 8))).toEqual([]);
    // First the fraction, then the name too.
    expect(texts(labels([row], 9.5))).toEqual(['D', '2500', 'GND']);
    expect(texts(labels([row], 11))).toHaveLength(4);
    expect(texts(labels([row], 6, true))).toHaveLength(4);
  });

  it('never cover each other, and the more important one stays', () => {
    const zone: VolumeRow = { uid: 'a', name: 'ZONE', polygons: [[square(-1, -1, 2)]], label: [0, 0] };
    const area: VolumeRow = {
      ...{ uid: 'b', name: 'AREA', kind: 'tma', polygons: [[square(-3, -3, 6)]], label: [0.01, 0] },
    };
    expect(texts(labels([area, zone], 8))).toContain('ZONE');
    expect(texts(labels([area, zone], 8))).not.toContain('AREA');
  });

  it('call restricted areas by their number, and shorten long names', () => {
    const shape = { polygons: [[square(-1, -1, 2)]], label: [0, 0] as [number, number] };
    const area = { ...shape, uid: 'a', kind: 'restricted', group: 'special_use', icao_class: null };
    expect(texts(labels([{ ...area, name: 'SOMEWHERE', designator: 'EDR302' }], 9))[2]).toBe('ED-R302');
    expect(texts(labels([{ ...area, name: 'EDD51A SOMEWHERE' }], 9))[2]).toBe('ED-D51A SOMEWHERE');
    const long = { ...shape, uid: 'a', name: 'A VERY LONG NAME WITHOUT ANY END' };
    expect(texts(labels([long], 9))[3]).toBe('A VERY LONG NAME WITHOU…');
    expect(texts(labels([{ ...long, name: 'TESTTOWN (CONTROL ZONE OF IT)' }], 9))[3]).toBe('TESTTOWN');
    expect(texts(labels([long], 9, true))[3]).toBe(long.name);
  });

  it('are nowhere for an airspace that cannot be seen', () => {
    const row = { uid: 'a', polygons: [[square(60, 0)]] };
    expect(texts(labels([row], 9))).toEqual([]);
    const hidden = labels([{ uid: 'a', polygons: [[square(-0.5, -0.5)]] }], 9, true, () => null);
    expect(texts(hidden)).toEqual([]);
  });
});

describe('the region that names are chosen for', () => {
  it('stays while the map is moved a little', () => {
    const region = new Region(camera(8, 10, 50));
    const pixel = 360 / (512 * 2 ** 8);
    expect(region.fits(camera(8.4, 10, 50))).toBe(true);
    expect(region.fits(camera(8.5, 10, 50))).toBe(false);
    expect(region.fits(camera(8, 10 + 800 * pixel, 50))).toBe(true);
    expect(region.fits(camera(8, 10 + 1000 * pixel, 50))).toBe(false);
  });

  it('goes on beyond 180 degrees', () => {
    const region = new Region(camera(6, 179, 0));
    expect(region.contains(-179, 0)).toBe(true);
    expect(region.contains(0, 0)).toBe(false);
    expect(region.fits(camera(6, -180, 0))).toBe(true);
    expect(new Region(camera(1, 0, 0)).contains(180, 0)).toBe(true);
  });
});

describe('airports', () => {
  const airport = (code: string, kind: string, name: string, longitude: number) => ({
    ...{ airport: code, iata: code.slice(1), kind, name, municipality: 'Town', longitude, latitude: 0 },
  });
  const airports = new Airports(
    tableBytes([
      airport('XX-0001', 'small', 'Meadow', 0.2),
      airport('XXAB', 'medium', 'Able Airport', 0.1),
      airport('XXLA', 'large', 'Large Airport', 0),
      airport('XXCL', 'closed', 'Large, but closed', 0.3),
    ]),
  );
  const chosen = (zoom: number) =>
    airports.choose(new Region(camera(zoom)), new LabelBoard(flatMap(zoom)), style);

  it('appear by size, the large ones first', () => {
    expect(chosen(4).symbols).toHaveLength(0);
    expect(chosen(5).symbols).toHaveLength(1);
    expect(chosen(7).symbols).toHaveLength(2);
    expect(chosen(9).symbols).toHaveLength(3);
    expect(chosen(7).pieces.map(({ text }) => text)).toEqual(['XXLA']);
    // An invented code is not worth reading.
    expect(chosen(11).pieces.map(({ text }) => text)).toEqual([
      ...['XXLA', 'Large Airport', 'XXAB', 'Able Airport', 'Meadow'],
    ]);
  });

  it('are named without reading the whole table each time', () => {
    const read = vi.spyOn(Columns.prototype, 'numbers');
    for (const code of ['XXAB', 'XXLA']) expect(airports.byCode(code)).not.toBeNull();
    expect(read).not.toHaveBeenCalled();
    read.mockRestore();
  });

  it('are found by code, name and town, large ones first', () => {
    const codes = (text: string, limit = 9) => airports.find(text, limit).map(({ code }) => code);
    expect(codes('xxab')).toEqual(['XXAB']);
    expect(codes('XLA')).toEqual(['XXLA']);
    expect(codes('airport')).toEqual(['XXLA', 'XXAB']);
    expect(codes('town', 1)).toEqual(['XXLA']);
    expect(codes(' ')).toEqual([]);
    expect(codes('nothing')).toEqual([]);
    expect(airports.byCode('XXAB')).toMatchObject({ name: 'Able Airport', longitude: 0.1 });
    expect(airports.byCode('XXAA')).toBeNull();
  });
});

it('shows navaids by kind', () => {
  const board = new LabelBoard(flatMap(12));
  const region = new Region(camera(12));
  const place = { longitude: 0, latitude: 0 };
  const beacons = navaids(
    'test',
    tableBytes([
      { ...place, ident: 'TST', name: 'Test', kind: 'vor_dme', frequency: '113.60 MHz' },
      { ...place, latitude: 0.02, ident: null, name: 'Localizer', kind: 'loc', frequency: null },
    ]),
  ).choose(region, board, style);
  expect(beacons.symbols.map(({ symbol }) => symbol)).toEqual(['vor_dme', 'beacon']);
  expect(beacons.pieces.map(({ text }) => text)).toEqual(['TST', '113.60 MHz', 'Localizer']);
});

describe('points', () => {
  const row = (name: string, kind: string, more = {}) => ({
    ...{ name, kind, ident: null, airports: null, compulsory: null, longitude: 0, latitude: 0, ...more },
  });
  const choose = (
    rows: ReturnType<typeof row>[],
    zoom: number,
    kinds: readonly PointKind[] = POINT_KINDS,
  ) => {
    const points = new Points('test', tableBytes(rows));
    const board = new LabelBoard(flatMap(zoom));
    const { symbols, pieces } = points.choose(new Region(camera(zoom)), board, style, points.ofKinds(kinds));
    return { symbols: symbols.map(({ symbol }) => symbol), texts: pieces.map(({ text }) => text) };
  };

  it('are drawn as on charts, with those first that every flight reports at', () => {
    const rows = [
      row('TECH', 'other', { longitude: 0.1 }),
      row('ALPHA', 'ifr'),
      row('ABOVE', 'vfr', { compulsory: false }),
      row('BELOW', 'vfr', { compulsory: true }),
      row('BRAVO', 'ifr', { compulsory: true }),
    ];
    const { symbols, texts } = choose(rows, 12);
    expect(symbols).toEqual(['compulsory', 'report', 'compulsory_waypoint', 'waypoint', 'dot']);
    expect(texts).toEqual(['BELOW', 'TECH']);
  });

  it('of VFR look like points to report at on request only if the file says so', () => {
    const symbols = (compulsory: boolean | null) => choose([row('ECHO', 'vfr', { compulsory })], 12).symbols;
    expect(symbols(true)).toEqual(['compulsory']);
    expect(symbols(false)).toEqual(['report']);
    expect(symbols(null)).toEqual(['vfr_point']);
  });

  it('appear one kind after the other, and only those that are chosen', () => {
    const rows = [row('ECHO', 'vfr', { compulsory: false }), row('ALPHA', 'ifr'), row('TECH', 'other')];
    expect(choose(rows, 7.5).symbols).toEqual([]);
    expect(choose(rows, 8).symbols).toEqual(['report']);
    expect(choose(rows, 9.5).symbols).toEqual(['report', 'waypoint']);
    expect(choose(rows, 11).symbols).toEqual(['report', 'waypoint', 'dot']);
    expect(choose(rows, 11, ['ifr']).symbols).toEqual(['waypoint']);
    expect(choose(rows, 11, []).symbols).toEqual([]);
  });

  it('of VFR have their airport below the name, once', () => {
    const texts = (name: string, airports: string | null) =>
      choose([row(name, 'vfr', { airports })], 12).texts;
    expect(texts('NOVEMBER 1', 'XXAA')).toEqual(['NOVEMBER 1', 'XXAA']);
    expect(texts('XXAA NOVEMBER 1', 'XXAA')).toEqual(['NOVEMBER 1', 'XXAA']);
    expect(texts('NOVEMBER 1', 'XXAA/XXBB')).toEqual(['NOVEMBER 1', 'XXAA, XXBB']);
    expect(texts('NOVEMBER 1', null)).toEqual(['NOVEMBER 1']);
  });
});

describe('runways', () => {
  const direction = (runway: string, opposite: string, from: number, to: number, more = {}) => ({
    ...{
      airport: 'XXAA',
      runway,
      opposite,
      longitude: from,
      latitude: 0,
      end_longitude: to,
      end_latitude: 0,
    },
    ...{ heading: from < to ? 90 : 270, width_m: 45, ...more },
  });
  const choose = (rows: ReturnType<typeof direction>[], zoom = 13) =>
    new Runways(tableBytes(rows)).choose(new Region(camera(zoom)), new LabelBoard(flatMap(zoom)), style);

  it('are one strip for both directions, from end to end', () => {
    // Runway 27 has a displaced threshold.
    const { strips, pieces } = choose([direction('09', '27', 0, 0.03), direction('27', '09', 0.027, 0)]);
    expect(strips).toEqual([{ from: [0, 0], to: [0.03, 0], width: 45 }]);
    expect(pieces.map(({ text }) => text)).toEqual(['09', '27']);
    // Each name before its end, where an aircraft comes from.
    expect(pieces[0]!.at[0]).toBeLessThan(0);
    expect(pieces[1]!.at[0]).toBeGreaterThan(0.03);
  });

  it('are kept if the other direction is missing, and have a usual width', () => {
    const { strips } = choose([direction('09', '27', 0, 0.03, { width_m: null })]);
    expect(strips).toEqual([{ from: [0, 0], to: [0.03, 0], width: 30 }]);
  });

  it('are not mixed up where two have the same name', () => {
    const north = { latitude: 0.02, end_latitude: 0.02 };
    const { strips } = choose([
      ...[direction('09', '27', 0, 0.03), direction('09', '27', 0, 0.01, north)],
      ...[direction('27', '09', 0.03, 0), direction('27', '09', 0.01, 0, north)],
    ]);
    expect(strips.map(({ to }) => to)).toEqual([
      [0.03, 0],
      [0.01, 0.02],
    ]);
  });

  it('appear only from near', () => {
    const rows = [direction('09', '27', 0, 0.03)];
    expect(choose(rows, 8).strips).toHaveLength(0);
    expect(choose(rows, 9).strips).toHaveLength(1);
    expect(choose(rows, 9).pieces).toHaveLength(0);
  });
});
