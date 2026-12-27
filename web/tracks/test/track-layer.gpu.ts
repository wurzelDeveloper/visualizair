import { expect, test as base, type Page } from '@playwright/test';
import type { TestPage } from './page/main.ts';

/** Exists in the browser, where the functions given to `run` are executed. */
declare const stage: TestPage;

const test = base.extend<{ run: Page['evaluate'] }>({
  run: async ({ page }, use) => {
    const messages: string[] = [];
    page.on('pageerror', (error) => messages.push(error.message));
    await page.goto('/');
    await page.waitForFunction('window.stage');
    await use(page.evaluate.bind(page) as Page['evaluate']);
    expect(messages).toEqual([]);
  },
});

const WHITE = [255, 255, 255];
const BLACK = [0, 0, 0];

test('runs on a graphics card', async ({ run }) => {
  const renderer = await run(() => {
    const info = stage.gl.getExtension('WEBGL_debug_renderer_info')!;
    return stage.gl.getParameter(info.UNMASKED_RENDERER_WEBGL) as string;
  });
  console.log(renderer);
  expect(renderer).not.toMatch(/swiftshader|llvmpipe/i);
});

test('the first picture appears without anybody asking for another frame', async ({ run }) => {
  const color = await run(async () => {
    const points = [9.5, 10.5].map((lon, time) => ({ lon, lat: 50, time }));
    stage.setLayers({ chunks: [stage.chunkOf([{ flight: 0, points }])], width: 5 });
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return stage.colorAt(10, 50);
  });
  expect(color).toEqual(WHITE);
});

test('a line connects the points of a flight, but not two flights or both sides of a hole', async ({
  run,
}) => {
  const colors = await run(async () => {
    const line = (flight: number, west: number, time: number) => ({
      flight,
      points: [
        { lon: west, lat: 50, time },
        { lon: west + 0.3, lat: 50.1, time: time + 10 },
      ],
    });
    await stage.show({
      chunks: [stage.chunkOf([line(1, 9.5, 0), line(1, 9.9, 60), line(2, 10.3, 0)])],
      width: 4,
    });
    const middle = (lon: number, lat: number) => stage.colorAt(lon, lat);
    return [
      middle(9.65, 50.05),
      middle(9.85, 50.05),
      middle(10.05, 50.05),
      middle(10.25, 50.05),
      middle(10.45, 50.05),
    ];
  });
  expect(colors).toEqual([WHITE, BLACK, WHITE, BLACK, WHITE]);
});

test('width and position are right to the pixel', async ({ run }) => {
  const { drawn, west, east } = await run(async () => {
    const points = [9.7, 10.3].map((lon, time) => ({ lon, lat: 50, time }));
    await stage.show({ chunks: [stage.chunkOf([{ flight: 0, points }])], width: 10 });
    return { drawn: stage.drawn(), west: stage.place(9.7, 50), east: stage.place(10.3, 50) };
  });
  const { box } = drawn;
  expect(Math.abs(box.left - west[0])).toBeLessThan(1.5);
  expect(Math.abs(box.right + 1 - east[0])).toBeLessThan(1.5);
  expect(drawn.y).toBeCloseTo(west[1], 0);
  expect(box.bottom + 1 - box.top).toBeGreaterThanOrEqual(10);
  expect(box.bottom + 1 - box.top).toBeLessThanOrEqual(12);
});

test('stays exact when zoomed in, on both sides of the zoom where deck.gl shifts its origin', async ({
  run,
}) => {
  const errors = await run(async () => {
    const [lon, lat] = [8.5706, 50.0333];
    // A step of 32 bits is up to 0.1 m here, so the place to compare with is the rounded one.
    const chunk = stage.chunkOf([{ flight: 0, points: [{ lon, lat, time: 0 }] }]);
    const [exactLon, exactLat] = chunk.position as unknown as [number, number];
    const found: number[] = [];
    for (const zoom of [6, 11.9, 12.1, 14, 16, 18]) {
      for (const pitch of [0, 50]) {
        // The place is not in the middle, to notice errors of scale.
        const shift = 60 / 2 ** zoom;
        await stage.show(
          { chunks: [chunk], width: 5 },
          { center: [lon + shift, lat - shift / 2], zoom, pitch },
        );
        const { x, y } = stage.drawn();
        const [wantedX, wantedY] = stage.place(exactLon, exactLat);
        found.push(Math.hypot(x - wantedX, y - wantedY));
      }
    }
    return found;
  });
  expect(errors).toHaveLength(12);
  for (const error of errors) expect(error).toBeLessThan(0.75);
});

test('lines end between two points at the ends of the time window', async ({ run }) => {
  const result = await run(async () => {
    const points = [
      { lon: 9.6, lat: 50, time: 0 },
      { lon: 10.4, lat: 50, time: 80 },
    ];
    const chunks = [stage.chunkOf([{ flight: 0, points }])];
    const { EPOCH } = stage;
    await stage.show({ chunks, width: 6, timeWindow: [EPOCH + 20, EPOCH + 60] });
    const inside = stage.drawn().box;
    await stage.show({ chunks, width: 6, timeWindow: [EPOCH + 90, EPOCH + 100] });
    const after = stage.drawn().count;
    return { inside, after, west: stage.place(9.8, 50)[0], east: stage.place(10.2, 50)[0] };
  });
  expect(Math.abs(result.inside.left - result.west)).toBeLessThan(1.5);
  expect(Math.abs(result.inside.right + 1 - result.east)).toBeLessThan(1.5);
  expect(result.after).toBe(0);
});

test('a chunk with its own epoch is at the right time', async ({ run }) => {
  const counts = await run(async () => {
    const day = 86400;
    const points = [
      { lon: 9.6, lat: 50, time: 200 * day },
      { lon: 10.4, lat: 50, time: 200 * day + 60 },
    ];
    const chunks = [stage.chunkOf([{ flight: 0, points }], stage.EPOCH + 200 * day)];
    const start = stage.EPOCH + 200 * day;
    await stage.show({ chunks, timeWindow: [start, start + 60] });
    const inside = stage.drawn().count;
    await stage.show({ chunks, timeWindow: [start - day, start - day + 60] });
    return [inside, stage.drawn().count];
  });
  expect(counts[0]).toBeGreaterThan(100);
  expect(counts[1]).toBe(0);
});

test('lines end where they leave the altitude band; unknown altitudes are hidden by a limit', async ({
  run,
}) => {
  const result = await run(async () => {
    const climbing = [
      { lon: 9.6, lat: 50, time: 0, altitude: 0 },
      { lon: 10.4, lat: 50, time: 80, altitude: 8000 },
    ];
    const unknown = [
      { lon: 9.6, lat: 50.2, time: 0 },
      { lon: 10, lat: 50.2, time: 40 },
      { lon: 10.4, lat: 50.2, time: 80, altitude: 3000 },
    ];
    const chunks = [
      stage.chunkOf([
        { flight: 0, points: climbing },
        { flight: 1, points: unknown },
      ]),
    ];
    await stage.show({ chunks, width: 6 });
    const all = [stage.colorAt(10, 50), stage.colorAt(9.8, 50.2), stage.colorAt(10.2, 50.2)];
    await stage.show({ chunks, width: 6, altitude: [2000, 6000] });
    const limited = { box: stage.drawn().box, known: stage.place(9.8, 50), end: stage.place(10.2, 50) };
    await stage.show({ chunks, width: 6, altitude: [null, 50000] });
    return {
      all,
      limited,
      high: [stage.colorAt(10, 50), stage.colorAt(9.8, 50.2), stage.colorAt(10.2, 50.2)],
    };
  });
  expect(result.all).toEqual([WHITE, WHITE, WHITE]);
  const { box, known, end } = result.limited;
  expect(Math.abs(box.left - known[0])).toBeLessThan(1.5);
  expect(Math.abs(box.right + 1 - end[0])).toBeLessThan(1.5);
  expect(box.top).toBeGreaterThan(known[1] - 6); // nothing of the other flight further north
  expect(result.high).toEqual([WHITE, BLACK, BLACK]);
});

test('colours follow the scale, and never blend with the missing colour', async ({ run }) => {
  const result = await run(async () => {
    const colors = new Uint8Array(1024);
    for (let i = 0; i < 256; i++) colors.set([i, 0, 255 - i, 255], 4 * i);
    const flightColors = stage.flightColors([0, 255, 0, stage.flightAlpha(1, false)], {
      2: [0, 255, 0, stage.flightAlpha(1, true)],
    });
    const at = (lat: number, flight: number, values: object[]) => ({
      flight,
      points: values.map((value, i) => ({ lon: 9.6 + 0.4 * i, lat, time: 40 * i, ...value })),
    });
    const chunks = [
      stage.chunkOf([
        at(50.2, 0, [
          { altitude: 0, speed: 0, rate: -10 },
          { altitude: 5000, speed: 100, rate: 0 },
          { altitude: 10000, speed: 200, rate: 10 },
        ]),
        at(50, 1, [{ altitude: 10000, speed: 200, rate: 10 }, {}, {}]),
        at(49.8, 2, [{ altitude: 0 }, { altitude: 0 }]),
      ]),
    ];
    const missing: [number, number, number] = [0, 200, 0];
    const show = async (
      by: 'altitude' | 'speed' | 'vertical_rate' | 'time',
      domain: [number, number],
      log = false,
    ) => {
      const ramp = { by, colors, domain, log, missing };
      await stage.show({ chunks, flightColors, ramp, width: 6 });
      return [
        stage.colorAt(9.8, 50.2),
        stage.colorAt(10.2, 50.2),
        stage.colorAt(9.8, 50),
        stage.colorAt(10.2, 50),
      ];
    };
    const { EPOCH } = stage;
    return {
      altitude: await show('altitude', [0, 10000]),
      own: stage.colorAt(9.8, 49.8),
      speed: await show('speed', [0, 200]),
      rate: await show('vertical_rate', [-10, 10]),
      time: await show('time', [EPOCH, EPOCH + 80]),
      log: await show('altitude', [2500, 10000], true),
    };
  });
  const near = (color: number[], red: number) => {
    expect(Math.abs(color[0]! - red)).toBeLessThan(6);
    expect(Math.abs(color[2]! - (255 - red))).toBeLessThan(6);
  };
  const missing = [0, 200, 0];
  for (const name of ['altitude', 'speed', 'rate'] as const) {
    near(result[name][0]!, 64);
    near(result[name][1]!, 191);
    expect(result[name].slice(2)).toEqual([missing, missing]);
  }
  near(result.time[2]!, 64);
  near(result.time[3]!, 191);
  // The logarithm is taken at the points: halfway between 5000 and 10000 m it is halfway between their colours.
  near(result.log[1]!, 191);
  expect(result.own).toEqual([0, 255, 0]);
});

test('opacity comes from the flight and the layer, and alpha 0 hides a flight', async ({ run }) => {
  const colors = await run(async () => {
    const line = (flight: number, lat: number) => ({
      flight,
      points: [9.6, 10.4].map((lon, time) => ({ lon, lat, time })),
    });
    const chunks = [stage.chunkOf([line(0, 50.2), line(1, 50), line(2, 49.8), line(3, 49.9)])];
    const flightColors = stage.flightColors([255, 255, 255, stage.flightAlpha(1, true)], {
      1: [255, 255, 255, stage.flightAlpha(0.5, true)],
      2: [255, 255, 255, 0],
      3: [255, 255, 255, stage.flightAlpha(0.5, true, true)],
    });
    const all = () => [50.2, 50, 49.8, 49.9].map((lat) => stage.colorAt(10, lat)[0]);
    await stage.show({ chunks, flightColors, width: 6 });
    const full = all();
    await stage.show({ chunks, flightColors, width: 6, opacity: 0.5 });
    return { full, half: all() };
  });
  expect(colors.full[0]).toBe(255);
  expect(Math.abs(colors.full[1]! - 128)).toBeLessThan(3);
  expect(colors.full[2]).toBe(0);
  expect(Math.abs(colors.half[0]! - 128)).toBeLessThan(3);
  expect(Math.abs(colors.half[1]! - 64)).toBeLessThan(3);
  // Its opacity is absolute, so that of the layer does not matter.
  expect(Math.abs(colors.full[3]! - 128)).toBeLessThan(3);
  expect(colors.half[3]).toBe(colors.full[3]);
});

test('a flight of one point or smaller than a pixel still leaves a dot, without beads along a line', async ({
  run,
}) => {
  const result = await run(async () => {
    const counts: number[] = [];
    // At many places in the grid of pixels: a dot must not depend on hitting the middle of one.
    for (let i = 0; i < 12; i++) {
      const lon = 10 + i * 0.00037;
      const single = stage.chunkOf([{ flight: 0, points: [{ lon, lat: 50 + i * 0.00023, time: 0 }] }]);
      await stage.show({ chunks: [single] });
      counts.push(stage.drawn().count);
      const tiny = [0, 1, 2].map((k) => ({ lon: lon + k * 1e-6, lat: 50 + i * 0.00023, time: k }));
      await stage.show({ chunks: [stage.chunkOf([{ flight: 0, points: tiny }])] });
      counts.push(stage.drawn().count);
    }
    // Half transparent: a point covered twice would be brighter.
    const points = Array.from({ length: 200 }, (_, i) => ({ lon: 9.6 + i * 0.004, lat: 50, time: i }));
    await stage.show({ chunks: [stage.chunkOf([{ flight: 0, points }])], width: 3, opacity: 0.5 });
    const line = Array.from({ length: 300 }, (_, i) => stage.colorAt(9.65, 50, i * 0.7)[0]);
    return { counts, line };
  });
  for (const count of result.counts) expect(count).toBeGreaterThan(0);
  expect(Math.max(...result.line) - Math.min(...result.line)).toBeLessThan(4);
});

test('no line across the map at the 180th meridian', async ({ run }) => {
  const result = await run(async () => {
    const points = [
      { lon: 178, lat: 10, time: 0 },
      { lon: -178, lat: 10, time: 60 },
    ];
    const chunks = [stage.chunkOf([{ flight: 0, points }])];
    await stage.show({ chunks, width: 4 }, { center: [179, 10], zoom: 4 });
    const near = stage.colorAt(179, 10);
    await stage.show({ chunks, width: 4 }, { center: [0, 10], zoom: 1 });
    return { near, far: stage.colorAt(0, 10) };
  });
  expect(result).toEqual({ near: WHITE, far: BLACK });
});

test('altitude lifts lines and markers in 3D, and the camera can be among them', async ({ run }) => {
  const result = await run(async () => {
    const { EPOCH } = stage;
    const view = { center: [10, 50] as [number, number], zoom: 9, pitch: 60 };
    const dot = stage.chunkOf([{ flight: 0, points: [{ lon: 10, lat: 50, time: 0, altitude: 5000 }] }]);
    await stage.show({ chunks: [dot], width: 5, altitudeScale: 2 }, view);
    const line = { drawn: stage.drawn(), wanted: stage.place(10, 50, 10000), ground: stage.place(10, 50) };
    const time = [EPOCH, EPOCH] as [number, number];
    await stage.show(
      { chunks: [dot], width: 0.01, altitudeScale: 2, cursor: time[0], timeWindow: [EPOCH + 9, EPOCH + 9] },
      view,
    );
    const marker = stage.drawn();
    // A line that starts far behind the camera and goes to the horizon.
    const points = [
      { lon: 10, lat: 45, time: 0, altitude: 100 },
      { lon: 10, lat: 50.01, time: 60, altitude: 100 },
    ];
    await stage.show(
      { chunks: [stage.chunkOf([{ flight: 0, points }])], width: 4, altitudeScale: 1 },
      { center: [10, 50], zoom: 13, pitch: 75 },
    );
    return { line, marker, behind: stage.drawn().box };
  });
  const { drawn, wanted, ground } = result.line;
  expect(ground[1] - wanted[1]).toBeGreaterThan(20);
  expect(Math.hypot(drawn.x - wanted[0], drawn.y - wanted[1])).toBeLessThan(0.75);
  expect(Math.hypot(result.marker.x - wanted[0], result.marker.y - wanted[1])).toBeLessThan(2);
  // From the lower edge up to the middle, always in the middle column.
  expect(result.behind.bottom).toBe(299);
  expect(result.behind.left).toBeGreaterThan(190);
  expect(result.behind.right).toBeLessThan(210);
});

test('an arrow shows where the aircraft is and where it goes', async ({ run }) => {
  const result = await run(async () => {
    const { EPOCH } = stage;
    const stretch = (time: number, north: number) => ({
      flight: 0,
      points: [
        { lon: 9.8, lat: 50, time },
        { lon: 10.2, lat: 50 + north, time: time + 40 },
      ],
    });
    // The hole is between second 40 and 100.
    const chunks = [stage.chunkOf([stretch(0, 0), stretch(100, 0)])];
    // The window ends before the marker, so there is no line to disturb the picture.
    const common = {
      chunks,
      timeWindow: [0, 1] as [number, number],
      markerSize: 30,
      markerOutline: [255, 255, 255] as [number, number, number],
    };
    await stage.show({ ...common, cursor: EPOCH + 20 });
    const marker = stage.drawn();
    const wanted = stage.place(10, 50);
    // The tip is ahead, the wings are behind.
    const ahead = [0, 9].map((dy) => stage.colorAt(10, 50, 10, dy)[0]);
    const behind = [0, 9].map((dy) => stage.colorAt(10, 50, -12, dy)[0]);
    // Lines are nearly transparent; the arrow can be solid all the same.
    await stage.show({ ...common, cursor: EPOCH + 20, opacity: 0.1 });
    const solid = stage.colorAt(10, 50, 10, 0)[0];
    // A dimmed one is weaker, but not as weak as its line.
    const dimmed = stage.flightColors([255, 255, 255, stage.flightAlpha(0.25, true)]);
    await stage.show({ ...common, cursor: EPOCH + 20, opacity: 0.1, flightColors: dimmed });
    const faint = stage.colorAt(10, 50, 10, 0)[0];
    await stage.show({ ...common, cursor: EPOCH + 70 });
    const hole = stage.drawn().count;
    await stage.show({ ...common, cursor: EPOCH + 20, flightColors: stage.flightColors([0, 0, 0, 0]) });
    return { marker, wanted, ahead, behind, solid, faint, hole, hidden: stage.drawn().count };
  });
  expect(Math.hypot(result.marker.x - result.wanted[0], result.marker.y - result.wanted[1])).toBeLessThan(6);
  const { box } = result.marker;
  expect(Math.abs((box.top + box.bottom + 1) / 2 - result.wanted[1])).toBeLessThan(1);
  expect(Math.abs(box.right + 1 - result.wanted[0] - 15)).toBeLessThan(2);
  expect(result.ahead).toEqual([255, 0]);
  expect(result.behind).toEqual([0, 255]);
  expect(result.solid).toBe(255);
  expect(Math.abs(result.faint! - 128)).toBeLessThan(5);
  expect(result.hole).toBe(0);
  expect(result.hidden).toBe(0);
});

test('picking finds the flight behind lines and arrows, also with a large index', async ({ run }) => {
  const picked = await run(async () => {
    const { EPOCH } = stage;
    const line = (flight: number, lat: number) => ({
      flight,
      points: [9.6, 10.4].map((lon, i) => ({ lon, lat, time: 100 * i })),
    });
    const flights = 300 * 1024;
    const flightColors = new Uint8Array(4 * flights).fill(stage.flightAlpha(1, true));
    flightColors[4 * 5 + 3] = 0;
    const chunks = [stage.chunkOf([line(5, 50.2), line(70, 50), line(299_999, 49.8)])];
    // Almost transparent, which must not change what is found.
    await stage.show({
      chunks,
      flightColors,
      width: 4,
      opacity: 0.02,
      cursor: EPOCH + 50,
      timeWindow: [EPOCH, EPOCH + 25],
      markerSize: 20,
    });
    const pick = (lon: number, lat: number) => {
      const [x, y] = stage.place(lon, lat);
      return stage.overlay.pickObject({ x, y, radius: 2 })?.index ?? null;
    };
    return {
      hidden: pick(9.7, 50.2),
      lines: [pick(9.7, 50), pick(9.7, 49.8)],
      arrow: pick(10, 49.8),
      outside: pick(10.3, 50),
    };
  });
  expect(picked).toEqual({ hidden: null, lines: [70, 299_999], arrow: 299_999, outside: null });
});

test('the selected flight has one colour, a casing and closed joints', async ({ run }) => {
  const result = await run(async () => {
    const points = [
      { lon: 9.6, lat: 50, time: 0 },
      { lon: 10, lat: 50, time: 40 },
      { lon: 10, lat: 49.8, time: 80 },
    ];
    await stage.show({
      chunks: [stage.chunkOf([{ flight: 0, points }])],
      ...{ flightColors: null, color: [255, 0, 0], width: 10, casingWidth: 4, casingColor: [0, 0, 255] },
    });
    const across = [0, -7, -12].map((dy) => stage.colorAt(9.8, 50, 0, dy));
    // The outer side of the bend, where two rectangles alone leave a gap.
    return {
      across,
      joint: [stage.colorAt(10, 50, 3, -3), stage.colorAt(10, 50, 5, -5), stage.colorAt(10, 50, 8, -8)],
    };
  });
  const [red, blue] = [
    [255, 0, 0],
    [0, 0, 255],
  ];
  expect(result.across).toEqual([red, blue, BLACK]);
  expect(result.joint).toEqual([red, blue, BLACK]);
});

test('a line with a casing goes on without a break at the 180th meridian', async ({ run }) => {
  const colors = await run(async () => {
    const points = [179.2, 179.6, 179.9, -179.9, -179.5].map((lon, i) => ({ lon, lat: 50, time: 10 * i }));
    await stage.show(
      {
        chunks: [stage.chunkOf([{ flight: 0, points }])],
        ...{ color: [255, 0, 0], width: 3, casingWidth: 6, casingColor: [0, 0, 255] },
      },
      { center: [180, 50] },
    );
    const { width, color } = stage.pixels();
    const row = Math.floor(stage.place(180, 50)[1]);
    return Array.from({ length: 200 }, (_, i) => color((width >> 1) - 100 + i, row));
  });
  expect(new Set(colors.map(String))).toEqual(new Set(['255,0,0']));
});

test('hidden flights have no casing', async ({ run }) => {
  const colors = await run(async () => {
    const line = (flight: number, lat: number) => ({
      flight,
      points: [9.6, 10.4].map((lon, time) => ({ lon, lat, time })),
    });
    const chunks = [stage.chunkOf([line(0, 50.2), line(1, 50)])];
    const flightColors = stage.flightColors([255, 0, 0, stage.flightAlpha(1, true)], { 1: [0, 0, 0, 0] });
    await stage.show({ chunks, flightColors, width: 4, casingWidth: 4, casingColor: [0, 0, 255] });
    return [stage.colorAt(10, 50.2, 0, -4), stage.colorAt(10, 50, 0, -4)];
  });
  expect(colors).toEqual([[0, 0, 255], BLACK]);
});

test('playback changes props in every frame and sends almost nothing to the graphics card', async ({
  run,
}) => {
  const result = await run(async () => {
    const { EPOCH, memory } = stage;
    const points = Array.from({ length: 5000 }, (_, i) => ({ lon: 9 + i * 0.0004, lat: 50, time: i }));
    const chunks = [stage.chunkOf([{ flight: 0, points }])];
    const props = (i: number) => ({
      chunks: [...chunks],
      timeWindow: [EPOCH + i, EPOCH + i + 1800] as [number, number],
      cursor: EPOCH + i + 1800,
      altitude: [null, null] as [null, null],
    });
    await stage.show(props(0));
    const before = { ...memory };
    for (let i = 1; i <= 50; i++) {
      stage.setLayers(props(i));
      await stage.nextFrame();
    }
    return { before, after: { ...memory } };
  });
  const { sent: sentBefore, ...before } = result.before;
  const { sent: sentAfter, ...after } = result.after;
  expect(after).toEqual(before);
  expect((sentAfter - sentBefore) / 50).toBeLessThan(20_000);
});

test('replacing chunks frees the old ones, leaves the others alone and never shows an empty frame', async ({
  run,
}) => {
  const result = await run(async () => {
    const { memory } = stage;
    const line = (lat: number, n: number) =>
      stage.chunkOf([
        {
          flight: 0,
          points: Array.from({ length: n }, (_, i) => ({ lon: 9 + (2 * i) / (n - 1), lat, time: i })),
        },
      ]);
    const large = line(50.2, 100_000);
    await stage.show({ chunks: [large, line(50, 100)], width: 5 });
    const before = { ...memory };
    const colors: number[] = [];
    const look = () => colors.push(stage.colorAt(10, 50.2)[0], stage.colorAt(10, 50)[0]);
    stage.map.on('render', look);
    for (let i = 0; i < 40; i++) {
      // Also in another order, and sometimes without the first line.
      const next = line(50, 100 + i);
      stage.setLayers({ chunks: i % 2 ? [next, large] : [large, next], width: 5 });
      await stage.nextFrame();
      await stage.nextFrame();
    }
    stage.map.off('render', look);
    const after = { ...memory };
    await stage.show({ chunks: [large] });
    const fewer = { ...memory };
    stage.overlay.setProps({ layers: [] });
    await stage.nextFrame();
    return { before, after, fewer, colors, removed: { ...memory } };
  });
  const { sent: sentBefore, ...before } = result.before;
  const { sent: sentAfter, ...after } = result.after;
  expect(after).toEqual(before);
  expect(sentAfter - sentBefore).toBeLessThan(500_000); // the large one alone has 2.4 million bytes
  expect(result.colors.length).toBeGreaterThan(40);
  expect(result.colors.every((red) => red === 255)).toBe(true);
  expect(result.fewer.buffers).toBe(before.buffers - 5);
  expect(result.fewer.vertexArrays).toBe(before.vertexArrays - 1);
  expect(result.removed.buffers).toBeLessThanOrEqual(result.fewer.buffers - 5);
  expect(result.removed.textures).toBeLessThanOrEqual(result.fewer.textures - 2);
});

test('the table of flight colours may grow', async ({ run }) => {
  const result = await run(async () => {
    const line = (flight: number, lat: number) => ({
      flight,
      points: [9.6, 10.4].map((lon, time) => ({ lon, lat, time })),
    });
    const small = stage.chunkOf([line(3, 50.2)]);
    const red = (flights: number) => {
      const colors = new Uint8Array(4 * flights);
      for (let i = 0; i < flights; i++) colors.set([255, 0, 0, 255], 4 * i);
      return colors;
    };
    await stage.show({ chunks: [small], flightColors: red(1024), width: 5 });
    const { textures } = stage.memory;
    const chunks = [small, stage.chunkOf([line(4000, 50)])];
    await stage.show({ chunks, flightColors: red(4096), width: 5 });
    return {
      colors: [stage.colorAt(10, 50.2), stage.colorAt(10, 50)],
      more: stage.memory.textures - textures,
    };
  });
  expect(result).toEqual({
    colors: [
      [255, 0, 0],
      [255, 0, 0],
    ],
    more: 0,
  });
});

test('a lost graphics card is reported', async ({ run }) => {
  const errors = await run(async () => {
    const points = [9.6, 10.4].map((lon, time) => ({ lon, lat: 50, time }));
    await stage.show({ chunks: [stage.chunkOf([{ flight: 0, points }])] });
    const before = stage.errors.length;
    stage.gl.getExtension('WEBGL_lose_context')!.loseContext();
    await new Promise((resolve) => setTimeout(resolve, 300));
    return { before, after: stage.errors };
  });
  expect(errors.before).toBe(0);
  expect(errors.after).toEqual(['drawing tracks: WebGL context lost']);
});

test('no errors from deck.gl or WebGL with every prop in use', async ({ run }) => {
  const result = await run(async () => {
    const { EPOCH } = stage;
    const points = [9.6, 10.4].map((lon, i) => ({ lon, lat: 50, time: 60 * i, altitude: 1000 * i }));
    const chunks = [stage.chunkOf([{ flight: 0, points }])];
    const ramp = {
      by: 'altitude' as const,
      colors: new Uint8Array(1024).fill(200),
      domain: [0, 1000] as [number, number],
      log: false,
      missing: [1, 1, 1] as [number, number, number],
    };
    await stage.show([
      {
        chunks,
        ramp,
        cursor: EPOCH + 30,
        altitude: [0, 900],
        altitudeScale: 10,
        timeWindow: [EPOCH, EPOCH + 40],
      },
      {
        chunks,
        flightColors: null,
        color: [255, 0, 0],
        casingWidth: 2,
        cursor: EPOCH + 30,
        markerColor: [0, 255, 0],
        altitudeScale: 10,
      },
      { chunks: [] },
    ]);
    return { errors: stage.errors, gl: stage.gl.getError() };
  });
  expect(result).toEqual({ errors: [], gl: 0 });
});

test.describe('on a screen with two pixels per pixel', () => {
  test.use({ deviceScaleFactor: 2 });

  test('lines and arrows have their size in CSS pixels', async ({ run }) => {
    const result = await run(async () => {
      const points = [9.6, 10.4].map((lon, i) => ({ lon, lat: 50, time: 60 * i }));
      const chunks = [stage.chunkOf([{ flight: 0, points }])];
      const height = () => stage.drawn().box.bottom + 1 - stage.drawn().box.top;
      await stage.show({ chunks, width: 10 });
      const line = height();
      await stage.show({
        chunks,
        width: 1,
        cursor: stage.EPOCH + 30,
        markerSize: 40,
        markerOutline: [255, 255, 255],
      });
      return { line, arrow: height() };
    });
    expect(result.line).toBeGreaterThanOrEqual(20);
    expect(result.line).toBeLessThanOrEqual(22);
    expect(Math.abs(result.arrow - 0.72 * 80)).toBeLessThan(4);
  });
});
