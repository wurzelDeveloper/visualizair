import { expect } from '@playwright/test';
import { test } from '../../../tracks/test/run.ts';
import type { AeroPage } from './page/main.ts';

/** Exists in the browser, where the functions given to `run` are executed. */
declare const stage: AeroPage;

test('an airspace has a line on its border, a light area, and holes stay empty', async ({ run }) => {
  const light = await run(async () => {
    const { square } = stage;
    const polygons = [[square(9.8, 49.9, 0.2), square(9.87, 49.97, 0.06)]];
    await stage.airspaces([{ uid: 'a', polygons }], { camera: { longitude: 9.9, latitude: 50, zoom: 9.5 } });
    return {
      border: stage.lightAt(9.8, 50),
      holeBorder: stage.lightAt(9.87, 50),
      inside: stage.lightAt(9.85, 50.03),
      hole: stage.lightAt(9.9, 50),
      outside: stage.lightAt(9.75, 50),
    };
  });
  expect(light.border).toBeGreaterThan(150);
  expect(light.holeBorder).toBeGreaterThan(150);
  expect(light.inside).toBeGreaterThan(20);
  expect(light.inside).toBeLessThan(140);
  expect(light.hole).toBe(0);
  expect(light.outside).toBe(0);
});

test('borders are where they belong at each zoom, wherever the camera is', async ({ run }) => {
  const errors = await run(async () => {
    const west = 8.570612345;
    const { square } = stage;
    const wrong: number[] = [];
    for (const [i, zoom] of [6, 9, 12.2, 15, 17, 19.5].entries()) {
      for (const aside of [0.21, 0.37]) {
        const pixel = 360 / (512 * 2 ** zoom);
        const camera = { longitude: west + (40 + aside) * pixel, latitude: 50.0333, zoom };
        const size = 300 * pixel;
        await stage.airspaces(
          [{ uid: `${i}`, kind: 'tma', polygons: [[square(west, 50.0333 - size / 3, size)]] }],
          {
            camera,
          },
        );
        const [x, y] = stage.place(west, 50.0333);
        // The band inside the border is one-sided, so only the half of the line outside counts.
        const { light } = stage.pixels();
        let edge = Math.floor(x) - 8;
        while (light(edge, y) < 8 && edge < x + 8) edge++;
        wrong.push(edge + 1 - light(edge, y) / light(Math.floor(x), y) - x);
      }
    }
    return wrong;
  });
  // The left side of the line is always as far from the border.
  const usual = errors.reduce((sum, error) => sum + error) / errors.length;
  for (const error of errors) expect(Math.abs(error - usual)).toBeLessThan(0.75);
  expect(usual).toBeGreaterThan(-3);
  expect(usual).toBeLessThan(-0.5);
});

test('a new choice sends a few bytes and makes nothing new', async ({ run }) => {
  const { before, after, sent, shown } = await run(async () => {
    const { square, memory, store } = stage;
    const circle = Array.from({ length: 20_000 }, (_, i): [number, number] => {
      const angle = (2 * Math.PI * i) / 20_000;
      return [10 + 0.3 * Math.cos(angle), 50 + 0.2 * Math.sin(angle)];
    });
    await stage.airspaces([
      { uid: 'a', upper_m: 1000, polygons: [[circle]] },
      { uid: 'b', lower_m: 2000, upper_m: 3000, polygons: [[square(9.8, 49.9, 0.2)]] },
    ]);
    const before = { ...memory };
    const shown = [stage.lightAt(9.8, 50)];
    await stage.show({ state: { altitude: [null, 1500] } });
    shown.push(stage.lightAt(9.8, 50));
    await stage.show({ state: { altitude: [null, null] } });
    shown.push(stage.lightAt(9.8, 50));
    const after = { ...memory };
    void store;
    return { before, after, sent: after.sent - before.sent, shown };
  });
  expect(shown[0]).toBeGreaterThan(150);
  expect(shown[1]).toBeLessThan(150);
  expect(shown[2]).toBe(shown[0]);
  expect(after.buffers).toBe(before.buffers);
  expect(after.textures).toBe(before.textures);
  expect(sent).toBeLessThan(200_000);
});

test('what is not shown any more leaves the memory of the graphics card', async ({ run }) => {
  const [empty, full, again, full2] = await run(async () => {
    const { square, memory } = stage;
    const take = () => ({ buffers: memory.buffers, textures: memory.textures });
    const rows = [{ uid: 'a', polygons: [[square(9.8, 49.9, 0.2)]] }];
    const view = { selected: { set: 'test/XX/1', uid: 'a', name: '' }, labels: true, airports: true };
    // Some things are made once and kept, for example the letters.
    await stage.airspaces(rows, { view });
    await stage.show({ view: { sets: [], selected: null, airports: false } });
    const empty = take();
    await stage.airspaces(rows, { view });
    const full = take();
    await stage.show({ view: { sets: [], selected: null, airports: false } });
    const again = take();
    await stage.airspaces(rows, { view });
    return [empty, full, again, take()] as const;
  });
  expect(full.buffers).toBeGreaterThan(empty.buffers);
  expect(again).toEqual(empty);
  expect(full2).toEqual(full);
});

test('in 3D a volume has its height, and one without a published limit is flat', async ({ run }) => {
  const light = await run(async () => {
    const { square } = stage;
    const flat = { upper_m: null, upper_basis: 'missing', upper_text: 'not published' };
    const camera = { longitude: 10, latitude: 50, zoom: 9, pitch: 60 };
    const rows = [
      { uid: 'a', lower_m: 1000, upper_m: 3000, polygons: [[square(9.8, 49.95, 0.1)]] },
      { uid: 'b', lower_m: 0, ...flat, polygons: [[square(10.1, 49.95, 0.1)]] },
    ];
    await stage.airspaces(rows, { camera, altitudeScale: 5 });
    const near = (longitude: number, metres: number): number => {
      const { light } = stage.pixels();
      const [x, y] = stage.place(longitude, 49.95, metres);
      return Math.max(...[-1, 0, 1].map((dy) => light(x, y + dy)));
    };
    const found = {
      bottom: near(9.85, 1000),
      top: near(9.85, 3000),
      upright: stage.lightAt(9.8, 49.95, 2000),
      between: near(9.85, 1700),
      ground: near(9.85, 0),
      flat: stage.count(),
      floor: 0,
    };
    // Only the one without a limit: nothing above the ground.
    await stage.airspaces([rows[1]!], { camera });
    const { height, width, light } = stage.pixels();
    const [, highest] = stage.place(10.1, 50.05, 0);
    for (let y = 0; y < Math.min(height, highest - 5); y++)
      for (let x = 0; x < width; x++) found.floor += light(x, y);
    return found;
  });
  expect(light.bottom).toBeGreaterThan(100);
  expect(light.top).toBeGreaterThan(100);
  expect(light.upright).toBeGreaterThan(50);
  expect(light.between).toBe(0);
  expect(light.ground).toBe(0);
  expect(light.floor).toBe(0);
});

test('the chosen airspace gets walls in 3D', async ({ run }) => {
  const [plain, chosen] = await run(async () => {
    const camera = { longitude: 10, latitude: 50, zoom: 9, pitch: 60 };
    const rows = [{ uid: 'a', lower_m: 0, upper_m: 3000, polygons: [[stage.square(9.9, 49.9, 0.2)]] }];
    await stage.airspaces(rows, { camera, altitudeScale: 5 });
    const plain = stage.lightAt(9.96, 49.9, 1500);
    await stage.show({ view: { selected: { set: 'test/XX/1', uid: 'a', name: '' } } });
    return [plain, stage.lightAt(9.96, 49.9, 1500)];
  });
  expect(plain).toBe(0);
  expect(chosen).toBeGreaterThan(20);
});

test('an airspace across the 180th meridian is one, without a line where it was cut', async ({ run }) => {
  const light = await run(async () => {
    const { square } = stage;
    const polygons = [[square(179.8, 0, 0.2)], [square(-180, 0, 0.2)]];
    const look = async (longitude: number) => {
      await stage.airspaces([{ uid: 'a', kind: 'tma', polygons }], {
        camera: { longitude, latitude: 0.1, zoom: 9 },
      });
      const turn = longitude < 0 ? -360 : 0;
      return {
        west: stage.lightAt(179.8 + turn, 0.1),
        cut: stage.lightAt(180 + turn, 0.1),
        east: stage.lightAt(180.2 + turn, 0.1),
      };
    };
    return [await look(179.95), await look(-179.95)];
  });
  for (const { west, cut, east } of light) {
    expect(west).toBeGreaterThan(150);
    expect(east).toBeGreaterThan(150);
    expect(cut).toBeLessThan(60);
  }
});

test('a runway has its true length', async ({ run }) => {
  const [inside, beyond, west, east] = await run(async () => {
    await stage.show({
      camera: { longitude: 10, latitude: 50, zoom: 12 },
      view: { sets: [], runways: true, airports: false },
    });
    const { HALF_RUNWAY, lightAt } = stage;
    return [
      ...[lightAt(10, 50), lightAt(10 + HALF_RUNWAY * 1.03, 50)],
      ...[lightAt(10 - HALF_RUNWAY * 0.98, 50), lightAt(10 + HALF_RUNWAY * 0.98, 50)],
    ];
  });
  for (const light of [inside, west, east]) expect(light).toBeGreaterThan(100);
  expect(beyond).toBeLessThan(40);
});

test('names have the same size near and far in 3D', async ({ run }) => {
  const heights = await run(async () => {
    const { square } = stage;
    const row = (uid: string, latitude: number) => ({
      ...{ uid, name: '', icao_class: null, upper_m: 0, kind: 'tma' },
      ...{ polygons: [[square(9, 49, 2)]], label: [10, latitude] as [number, number] },
    });
    const view = { labels: true, selected: null };
    const measure = async (latitude: number) => {
      const camera = { longitude: 10, latitude: 50, zoom: 10, pitch: 60 };
      const selected = { set: 'test/XX/1', uid: 'a', name: '' };
      await stage.airspaces([row('a', latitude)], { camera, altitudeScale: 1, view: { ...view, selected } });
      const [x, y] = stage.place(10, latitude);
      const { light } = stage.pixels();
      let [top, bottom] = [Infinity, -Infinity];
      for (let row = Math.floor(y) - 40; row < y + 40; row++)
        for (let column = Math.floor(x) - 12; column < x + 12; column++)
          if (light(column, row) > 215) [top, bottom] = [Math.min(top, row), Math.max(bottom, row)];
      return bottom - top;
    };
    return [await measure(49.95), await measure(50.06)];
  });
  expect(heights[0]).toBeGreaterThan(15);
  expect(Math.abs(heights[0]! - heights[1]!)).toBeLessThanOrEqual(2);
});
