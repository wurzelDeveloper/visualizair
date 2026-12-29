import { expect } from '@playwright/test';
import { test } from '../../../tracks/test/run.ts';
import type { AeroPage } from './page/main.ts';

/** Exists in the browser, where the functions given to `run` are executed. */
declare const stage: AeroPage;

test('a procedure is a line on its way, and nothing where its path is cut', async ({ run }) => {
  const light = await run(async () => {
    const path = [
      [9.8, 50],
      [9.9, 50],
      [10, 50],
      [10.1, 50],
    ];
    const legs = [{ path, path_starts: [0, 2] }];
    await stage.procedures([{ uid: 'a', legs }], { camera: { longitude: 9.95, latitude: 50, zoom: 9.2 } });
    const { lightAt } = stage;
    return {
      line: [lightAt(9.84, 50), lightAt(10.06, 50)],
      dark: [lightAt(9.95, 50), lightAt(9.75, 50), lightAt(10.15, 50), lightAt(9.84, 50.01)],
    };
  });
  for (const line of light.line) expect(line).toBeGreaterThan(150);
  expect(light.dark).toEqual([0, 0, 0, 0]);
});

test('lines are where they belong at each zoom, wherever the camera is', async ({ run }) => {
  const errors = await run(async () => {
    const west = 8.570612345;
    const wrong: number[] = [];
    for (const zoom of [6, 9, 12.2, 15, 17, 19.5]) {
      for (const aside of [0.21, 0.37]) {
        const pixel = 360 / (512 * 2 ** zoom);
        const camera = { longitude: west + (40 + aside) * pixel, latitude: 50.0333, zoom };
        const [south, north] = [50.0333 - 700 * pixel, 50.0333 + 700 * pixel];
        // Long, so that no arrow is near.
        const legs = [
          {
            path: [
              [west, south],
              [west, north],
            ],
          },
        ];
        await stage.procedures([{ uid: 'a', legs }], { camera });
        const [x, y] = stage.place(west, 50.0333);
        let row = y;
        const { light } = stage.pixels();
        while (light(x - 5, row) > 0 || light(x + 5, row) > 0) row += 4;
        wrong.push(stage.lineInRow(row, x - 8, x + 8) - x);
      }
    }
    return wrong;
  });
  for (const error of errors) expect(Math.abs(error)).toBeLessThan(0.75);
});

test('a way for flights by sight is dashed, others are not', async ({ run }) => {
  const [route, departure] = await run(async () => {
    const legs = [
      {
        path: [
          [9.7, 50],
          [10.3, 50],
        ],
      },
    ];
    const share = async (kind: string): Promise<number> => {
      await stage.procedures([{ uid: 'a', kind, legs }], {
        camera: { longitude: 10, latitude: 50, zoom: 9, pitch: 0 },
      });
      const { light } = stage.pixels();
      const [from, y] = stage.place(9.75, 50);
      const [to] = stage.place(10.25, 50);
      let lit = 0;
      for (let x = from; x < to; x++) if (light(x, y) > 128) lit++;
      return lit / (to - from);
    };
    return [await share('vfr_route'), await share('sid')];
  });
  expect(departure).toBeGreaterThan(0.99);
  expect(route).toBeGreaterThan(0.4);
  expect(route).toBeLessThan(0.8);
});

test('an estimated turn is a line, and the corner that it cuts off is dotted, in 2D and in 3D', async ({
  run,
}) => {
  const found = await run(async () => {
    const [before, after] = [9.8, 10.2];
    const solid = [
      [before, 50, 0],
      [9.9, 50, 0],
    ];
    const corner = [
      [9.9, 50, 0],
      [after, 50, 0],
    ];
    const turn = [
      [9.9, 50, 0],
      [10, 50.05, 0],
    ];
    const rows = [
      {
        uid: 'a',
        legs: [
          {
            path: [...solid, corner[1]!],
            lines: [
              { kind: 'solid' as const, path: solid },
              { kind: 'corner' as const, path: corner },
            ],
            turns: [{ next: 1, path: turn }],
          },
          {
            path: [
              [after, 50, 0],
              [after, 50.05, 0],
            ],
          },
        ],
      },
    ];
    /** How much of a line is lit, how often it begins anew, and its brightest colour. */
    const look = ([from, to]: number[][]) => {
      const { light } = stage.pixels();
      const [a, b] = [stage.place(from![0]!, from![1]!), stage.place(to![0]!, to![1]!)];
      const steps = Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]));
      const lit = Array.from({ length: steps - 8 }, (_, i) => {
        const share = (i + 4) / steps;
        return light(a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])) > 128;
      });
      return {
        share: lit.filter(Boolean).length / lit.length,
        // Pixels from one dot to the next.
        step: steps / lit.filter((on, i) => on && !lit[i - 1]).length,
      };
    };
    const camera = { longitude: 10, latitude: 50, zoom: 9.3, pitch: 0 };
    await stage.procedures(rows, { camera });
    const all = () => ({ solid: look(solid), corner: look(corner), turn: look(turn) });
    const plan = all();
    await stage.show({ camera: { pitch: 60, bearing: 60 }, altitudeScale: 1 });
    const tilted = all();
    await stage.show({ camera: { pitch: 0, bearing: 0 }, altitudeScale: 0 });
    return { plan, tilted };
  });
  for (const { solid, corner, turn } of [found.plan, found.tilted]) {
    expect(solid.share).toBeGreaterThan(0.98);
    expect(turn.share).toBeGreaterThan(0.95);
    expect(corner.share).toBeGreaterThan(0.15);
    expect(corner.share).toBeLessThan(0.65);
    // Far closer than the dashes of a route for flights by sight.
    expect(corner.step).toBeGreaterThan(4);
    expect(corner.step).toBeLessThan(16);
  }
});

test('a holding pattern is a closed line in its own colour, with an arrow on the way back', async ({
  run,
}) => {
  const found = await run(async () => {
    const [south, north, west, east] = [49.96, 50, 9.88, 10];
    const bend = (x: number, from: number, side: number) =>
      Array.from({ length: 25 }, (_, i) => {
        const angle = (Math.PI * i) / 24;
        return [
          x + side * 0.03 * Math.sin(angle),
          from + ((49.96 + 50 - 2 * from) * (1 - Math.cos(angle))) / 2,
          0,
        ];
      });
    const around = [...bend(east, north, 1), ...bend(west, south, -1), [east, north, 0]];
    const track = [
      [west, north, 0],
      [east, north, 0],
    ];
    const rows = (lines?: { kind: 'hold'; path: number[][] }[]) => [
      { uid: 'a', legs: [{ type: 'HM', end_fix: 'FIXED', path: track, lines }] },
    ];
    const camera = { longitude: 9.94, latitude: 49.98, zoom: 10.5, pitch: 0 };
    const color = (longitude: number, latitude: number): number[] => {
      const [x, y] = stage.place(longitude, latitude);
      return stage.pixels().color(x, y);
    };
    /** How thick the line is near a place, in pixels. */
    const width = (longitude: number, latitude: number): number => {
      const { light } = stage.pixels();
      const [x, y] = stage.place(longitude, latitude);
      const thick = (at: number): number =>
        Array.from({ length: 41 }, (_, i) => light(at, y + i - 20)).filter((value) => value > 40).length;
      return Math.max(...Array.from({ length: 17 }, (_, i) => thick(x + i - 8)));
    };
    await stage.procedures(rows(), { camera });
    const way = color(9.9, north);
    await stage.procedures(rows([{ kind: 'hold', path: around }]), { camera });
    return {
      way,
      parts: [color(9.9, north), color(9.9, south), color(10.03, 49.98), color(9.85, 49.98)],
      inside: color(9.94, 49.98),
      // Only the outbound side has an arrow, in its middle. What is beside it is as thick as a line.
      inbound: [width(9.9, north), width(9.94, north), width(9.98, north)],
      outbound: [width(9.9, south), width(9.94, south), width(9.98, south)],
    };
  });
  const [first, ...others] = found.parts;
  for (const other of others)
    other.forEach((value, i) => expect(Math.abs(value - first![i]!)).toBeLessThan(12));
  const apart = Math.hypot(...first!.map((value, i) => value - found.way[i]!));
  expect(apart).toBeGreaterThan(25);
  expect(Math.max(...found.inside)).toBe(0);
  const [before, middle, after] = found.outbound;
  expect(middle).toBeGreaterThan(before! + 4);
  expect(after).toBe(before);
  expect(new Set(found.inbound).size).toBe(1);
});

test('an arrow is straight, also shortly before a bend', async ({ run }) => {
  const [above, below] = await run(async () => {
    const path = [
      [9.95, 50],
      [10.05, 50],
      [10.05, 50.05],
    ];
    const camera = { longitude: 10, latitude: 50, zoom: 9.6, pitch: 0 };
    await stage.procedures([{ uid: 'a', legs: [{ path }] }], { camera });
    const { light } = stage.pixels();
    const [from, y] = stage.place(9.95, 50);
    const [to] = stage.place(10.05, 50);
    const begin = (row: number): number => {
      let x = from;
      while (x < to && light(x, row) < 128) x++;
      return x - from;
    };
    return [begin(y - 4), begin(y + 4)];
  });
  // The arrow is 90 pixels after the beginning.
  expect(above).toBeGreaterThan(70);
  expect(above).toBeLessThan(90);
  expect(Math.abs(above! - below!)).toBeLessThanOrEqual(1);
});

test('in 3D a procedure has its height, and one without heights lies on the ground', async ({ run }) => {
  const light = await run(async () => {
    const way = (latitude: number, metres?: number) => ({
      path: [9.8, 10.2].map((longitude) =>
        metres === undefined ? [longitude, latitude] : [longitude, latitude, metres],
      ),
    });
    const rows = [
      { uid: 'high', legs: [way(49.95, 3000)] },
      { uid: 'flat', legs: [way(49.88)] },
    ];
    const camera = { longitude: 10, latitude: 50, zoom: 9, pitch: 60 };
    await stage.procedures(rows, { camera, altitudeScale: 5 });
    const near = (latitude: number, metres: number): number => {
      const { light } = stage.pixels();
      const [x, y] = stage.place(9.93, latitude, metres);
      return Math.max(...[-1, 0, 1].map((dy) => light(x, y + dy)));
    };
    const found = {
      high: near(49.95, 3000),
      below: near(49.95, 0),
      flat: near(49.88, 0),
      above: near(49.88, 3000),
    };
    // In 2D it is where it is on the ground, whatever its height.
    await stage.show({ camera: { pitch: 0 }, altitudeScale: 0 });
    return { ...found, plan: near(49.95, 0) };
  });
  expect(light.high).toBeGreaterThan(150);
  expect(light.flat).toBeGreaterThan(150);
  expect(light.below).toBe(0);
  expect(light.above).toBe(0);
  expect(light.plan).toBeGreaterThan(150);
});

test('the selected one stands out with uprights in 3D, and the others are paler', async ({ run }) => {
  const light = await run(async () => {
    const way = (latitude: number) => ({
      end_fix: 'FIXED',
      path: [
        [9.8, latitude, 3000],
        [10.1, latitude, 3000],
      ],
    });
    const rows = [
      { uid: 'a', legs: [way(50)] },
      // Near a runway, many lie on each other.
      ...Array.from({ length: 12 }, (_, i) => ({ uid: `b${i}`, legs: [way(49.9)] })),
    ];
    const camera = { longitude: 10, latitude: 50, zoom: 9, pitch: 60 };
    await stage.procedures(rows, { camera, altitudeScale: 5 });
    const look = () => {
      const { light } = stage.pixels();
      const near = (longitude: number, latitude: number, metres: number): number => {
        const [x, y] = stage.place(longitude, latitude, metres);
        return Math.max(...[-1, 0, 1].map((dx) => light(x + dx, y)));
      };
      return { other: near(9.93, 49.9, 3000), upright: near(10.1, 50, 1500) };
    };
    const before = look();
    const [set] = stage.store.get().aero.sets;
    await stage.show({ view: { selectedProcedure: { set: set!, uid: 'a', name: '' } } });
    const after = look();
    await stage.show({ view: { selectedProcedure: null } });
    return { before, after };
  });
  expect(light.before.upright).toBe(0);
  expect(light.after.upright).toBeGreaterThan(40);
  expect(light.after.other).toBeLessThan(0.6 * light.before.other);
  expect(light.after.other).toBeGreaterThan(20);
});

test('it is found where it is drawn, also in 3D', async ({ run }) => {
  const names = await run(async () => {
    const way = (latitude: number) => ({
      path: [
        [9.8, latitude, 3000],
        [10.2, latitude, 3000],
      ],
    });
    const rows = [
      { uid: 'a', name: 'A', legs: [way(50)] },
      { uid: 'b', name: 'B', legs: [way(49.9)] },
    ];
    const at = (metres: number) => {
      const [x, y] = stage.place(9.93, 50, metres);
      return stage.aero.proceduresAt(x, y).map(({ name }) => name);
    };
    await stage.procedures(rows, {
      camera: { longitude: 10, latitude: 50, zoom: 9, pitch: 60 },
      altitudeScale: 5,
    });
    const found = { high: at(3000), ground: at(0), plan: [] as string[] };
    await stage.show({ camera: { pitch: 0 }, altitudeScale: 0 });
    return { ...found, plan: at(0) };
  });
  expect(names).toEqual({ high: ['A'], ground: [], plan: ['A'] });
});

test('nothing of procedures stays on the graphics card when they are off', async ({ run }) => {
  const [empty, full, again, full2] = await run(async () => {
    const take = () => ({ buffers: stage.memory.buffers, textures: stage.memory.textures });
    const legs = [
      {
        ...{ end_fix: 'FIXED', height_rule: 'at', lower_text: '4000 ft MSL' },
        path: [
          [9.8, 50, 1000],
          [10.2, 50, 1200],
        ],
      },
    ];
    const rows = [{ uid: 'a', legs }];
    const on = { procedures: true, labels: true };
    const camera = { longitude: 10, latitude: 50, zoom: 10, pitch: 0 };
    // Some things are made once and kept, for example the letters.
    await stage.procedures(rows, { camera, view: on });
    const selected = () => ({ set: stage.store.get().aero.sets[0]!, uid: 'a', name: '' });
    await stage.show({ view: { selectedProcedure: selected() } });
    const off = { procedures: false, selectedProcedure: null, labels: false };
    await stage.show({ view: off });
    const empty = take();
    await stage.show({ view: { ...on, selectedProcedure: selected() } });
    const full = take();
    await stage.show({ view: off });
    const again = take();
    await stage.show({ view: { ...on, selectedProcedure: selected() } });
    return [empty, full, again, take()] as const;
  });
  expect(full.buffers).toBeGreaterThan(empty.buffers);
  expect(again).toEqual(empty);
  expect(full2).toEqual(full);
});
