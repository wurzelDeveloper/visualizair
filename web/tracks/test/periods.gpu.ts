import { readFileSync } from 'node:fs';
import { expect } from '@playwright/test';
import type { TestPage } from './page/main.ts';
import { test } from './run.ts';

declare const stage: TestPage;

const file = `${import.meta.dirname}/../../../packages/visualizair/tests/recurring_cases.json`;
const cases = JSON.parse(readFileSync(file, 'utf8')) as {
  name: string;
  start: number;
  end: number;
  periods: [number, number][];
}[];

test('a line between two points is cut at the limits of every span that it crosses', async ({ run }) => {
  const { colors, box, west, east } = await run(async () => {
    const { EPOCH } = stage;
    const points = [9.6, 10.4].map((lon, i) => ({ lon, lat: 50, time: 80 * i }));
    await stage.show({
      chunks: [stage.chunkOf([{ flight: 0, points }])],
      width: 6,
      periods: Float64Array.from([-50, 10, 20, 30, 50, 70, 500, 600], (time) => EPOCH + time),
      timeWindow: [EPOCH + 5, EPOCH + 65],
    });
    const at = (time: number) => stage.colorAt(9.6 + time / 100, 50)[0];
    return {
      colors: [2, 7, 15, 25, 40, 60, 68].map(at),
      box: stage.drawn().box,
      ...{ west: stage.place(9.65, 50)[0], east: stage.place(10.25, 50)[0] },
    };
  });
  expect(colors).toEqual([0, 255, 0, 255, 0, 255, 0]);
  expect(Math.abs(box.left - west)).toBeLessThan(1.5);
  expect(Math.abs(box.right + 1 - east)).toBeLessThan(1.5);
});

test('the first moment of a span belongs to it, its end does not', async ({ run }) => {
  const counts = await run(async () => {
    const { EPOCH } = stage;
    // Late in a chunk of a day, where 32 bits round most.
    const dot = { flight: 0, points: [{ lon: 9.8, lat: 50, time: 86_000 }] };
    const line = {
      flight: 1,
      points: [10, 10.2].map((lon, i) => ({ lon, lat: 50, time: 86_000 + 60 * i })),
    };
    const chunks = [stage.chunkOf([dot, line])];
    const count = async (...periods: number[]) => {
      await stage.show({ chunks, width: 4, periods: Float64Array.from(periods, (time) => EPOCH + time) });
      return stage.drawn().count;
    };
    return {
      before: await count(85_000, 86_000),
      after: await count(86_060, 87_000),
      from: await count(86_000, 86_001),
      none: await count(),
      elsewhere: await count(0, 100, 90_000, 90_100),
    };
  });
  expect(counts).toMatchObject({ before: 0, none: 0, elsewhere: 0 });
  // The last point of the line lies in the span that begins there, but no part of the line.
  expect(counts.after).toBeLessThan(40);
  expect(counts.from).toBeGreaterThan(10);
});

test('both changes of summer time, and all other cases that the engine is tested with', async ({ run }) => {
  test.setTimeout(120_000);
  const wrong = await run(async (all: typeof cases) => {
    const found: string[] = [];
    for (const { name, start, end, periods } of all) {
      // One long flight from the left to the right through the whole recording, with a point every ten minutes, cut into
      // chunks as the server does it.
      const [west, east] = [9.55, 10.45];
      const lonOf = (time: number) => west + ((east - west) * (time - start)) / (end - start);
      const times: number[] = [];
      for (let time = start; time < end; time += 600) times.push(time);
      times.push(end);
      const points = times.map((time) => ({ lon: lonOf(time), lat: 50, time: time - stage.EPOCH }));
      const chunk = stage.chunkOf([{ flight: 0, points }], start);
      await stage.show({ chunks: [chunk], width: 1.5, periods: Float64Array.from(periods.flat()) });
      const picture = stage.pixels();
      const y = Math.floor(stage.place(10, 50)[1]);
      const limits = periods.flat().map((time) => stage.place(lonOf(time), 50)[0]);
      const [first, last] = [west, east].map((lon) => stage.place(lon, 50)[0]) as [number, number];
      const isDrawnAt = (x: number) => [-1, 0, 1].some((dy) => picture.color(x, y + dy)[0] > 0);
      for (const [from, to] of periods) {
        const [begin, finish] = [Math.max(from, start), Math.min(to, end)];
        const x = Math.floor(stage.place(lonOf((begin + finish) / 2), 50)[0]);
        // A span shorter than a pixel is a dot that may lie in the pixel before.
        if (finish > begin && ![0, 1].some((dx) => isDrawnAt(x - dx)))
          found.push(`${name}: the span at pixel ${x} is missing`);
      }
      for (let x = 0; x < picture.width; x++) {
        const middle = x + 0.5;
        // At a limit a pixel is neither the one nor the other, and a line begins with a piece as long as it is wide.
        if ([first, last, ...limits].some((limit) => Math.abs(middle - limit) < 2.1)) continue;
        const time = start + ((end - start) * (middle - first)) / (last - first);
        const isWanted =
          middle > first && middle < last && periods.some(([from, to]) => time >= from && time < to);
        const isDrawn = isDrawnAt(x);
        if (isWanted !== isDrawn) {
          found.push(`${name}: pixel ${x} is ${isDrawn ? '' : 'not '}drawn`);
          break;
        }
      }
    }
    return found;
  }, cases);
  expect(cases.length).toBeGreaterThan(30);
  expect(wrong).toEqual([]);
});

test('an arrow shows only what is at these times', async ({ run }) => {
  const counts = await run(async () => {
    const { EPOCH } = stage;
    const points = [9.8, 10.2].map((lon, i) => ({ lon, lat: 50, time: 100 * i }));
    const chunks = [stage.chunkOf([{ flight: 0, points }])];
    const at = async (cursor: number, periods: number[] | null) => {
      await stage.show({
        ...{ chunks, markerSize: 30, timeWindow: [0, 1], cursor: EPOCH + cursor },
        periods: periods && Float64Array.from(periods, (time) => EPOCH + time),
      });
      return stage.drawn().count;
    };
    return [
      await at(50, null),
      await at(50, [40, 60]),
      await at(40, [40, 60]),
      await at(60, [40, 60]),
      await at(50, [0, 10, 90, 100]),
      await at(50, []),
      await at(50, null),
    ];
  });
  const [all] = counts;
  expect(all).toBeGreaterThan(100);
  expect(counts).toEqual([all, all, counts[2], 0, 0, 0, all]);
  expect(counts[2]).toBeGreaterThan(100);
});

test('nobody can click on what is left out', async ({ run }) => {
  const picked = await run(async () => {
    const { EPOCH } = stage;
    const points = [9.6, 10.4].map((lon, i) => ({ lon, lat: 50, time: 80 * i }));
    const pick = async (periods: number[]) => {
      await stage.show({
        chunks: [stage.chunkOf([{ flight: 7, points }])],
        ...{ width: 4, cursor: EPOCH + 40, markerSize: 20 },
        periods: Float64Array.from(periods, (time) => EPOCH + time),
      });
      return [10, 40, 70].map((time) => {
        const [x, y] = stage.place(9.6 + time / 100, 50);
        return stage.overlay.pickObject({ x, y, radius: 2 })?.index ?? null;
      });
    };
    return [await pick([0, 20, 60, 80]), await pick([30, 50]), await pick([])];
  });
  expect(picked).toEqual([
    [7, null, 7],
    [null, 7, null],
    [null, null, null],
  ]);
});

test('colours along the track and the casing go on in each span as if nothing were cut', async ({ run }) => {
  const colors = await run(async () => {
    const { EPOCH } = stage;
    const points = [9.6, 10.4].map((lon, i) => ({ lon, lat: 50, time: 80 * i, altitude: 1000 * i }));
    const colors = new Uint8Array(1024);
    for (let i = 0; i < 256; i++) colors.set([i, 0, 255 - i, 255], 4 * i);
    const common = {
      chunks: [stage.chunkOf([{ flight: 0, points }])],
      flightColors: stage.flightColors([0, 0, 0, stage.flightAlpha(1, false)]),
      ramp: {
        ...{ by: 'altitude' as const, colors, domain: [0, 1000] as [number, number], log: false },
        missing: [0, 255, 0] as [number, number, number],
      },
      ...{ width: 4, casingWidth: 3, casingColor: [0, 255, 0] as [number, number, number] },
    };
    const look = () =>
      [10, 25, 60].flatMap((time) => [0, 4].map((dy) => stage.colorAt(9.6 + time / 100, 50, 0, dy)));
    await stage.show(common);
    const whole = look();
    await stage.show({ ...common, periods: Float64Array.from([0, 40, 50, 80], (time) => EPOCH + time) });
    return [whole, look()];
  });
  expect(colors[0]![0]![2]).toBeGreaterThan(150);
  // The colour is mixed between the ends of what is drawn, which rounds differently.
  colors[1]!.forEach((color, i) =>
    color.forEach((value, k) => expect(Math.abs(value - colors[0]![i]![k]!)).toBeLessThanOrEqual(3)),
  );
});
