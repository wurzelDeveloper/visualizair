import { describe, expect, it } from 'vitest';
import { type Plan, planLoading } from '../src/plan.ts';
import type { ChunkInfo, Level } from '../src/types.ts';
import { airportYear, chunksOf, countryMonth, DAY, denseDay, HOUR, lightDay } from './chunks.ts';

const BUDGET = 10e6;

function plan(
  chunks: ChunkInfo[],
  window: [number, number],
  budget = BUDGET,
  previous: Plan | null = null,
  focus = window[0],
): Plan {
  return planLoading({ chunks, window, focus, budget, previous, loaded: previous?.levels ?? new Map() });
}

const points = (chunks: ChunkInfo[], { levels }: Plan): number =>
  chunks.reduce((sum, chunk) => sum + (levels.has(chunk.key) ? chunk.points[levels.get(chunk.key)!] : 0), 0);

const count = ({ levels }: Plan, level: Level): number =>
  [...levels.values()].filter((l) => l === level).length;

/** Indices of the chunks at a level, in order of time. */
const at = (chunks: ChunkInfo[], { levels }: Plan, level: Level): number[] =>
  chunks.flatMap((chunk, i) => (levels.get(chunk.key) === level ? [i] : []));

const connected = (indices: number[]): boolean =>
  indices.every((n, i) => i === 0 || n === indices[i - 1]! + 1);

/** What must be downloaded to get from one plan to the next. The 30 s level is kept in memory by the loader. */
const requests = (before: Plan | null, after: Plan): string[] =>
  [...after.levels].flatMap(([key, level]) => {
    const old = before?.levels.get(key);
    if (old === undefined) return level === '30s' ? [`${key} 30s`] : [`${key} 30s`, `${key} ${level}`];
    return old === level || level === '30s' ? [] : [`${key} ${level}`];
  });

describe('a dense day, 40M raw points', () => {
  it('shows the whole day at 5 s', () => {
    const p = plan(denseDay, [0, DAY]);
    expect(count(p, '5s')).toBe(24);
    expect(p.limited).toBe(true);
    expect(points(denseDay, p)).toBeLessThanOrEqual(BUDGET);
  });

  it('shows half an hour in the morning raw, with everything else at 30 s or better', () => {
    const window: [number, number] = [5 * HOUR, 5.5 * HOUR];
    const p = plan(denseDay, window);
    expect(p.levels.size).toBe(24);
    expect(p.limited).toBe(false);
    for (const chunk of denseDay) {
      const overlaps = chunk.start <= window[1] && chunk.end >= window[0];
      if (overlaps) expect(p.levels.get(chunk.key)).toBe('raw');
    }
    expect(connected(at(denseDay, p, 'raw'))).toBe(true);
    expect(points(denseDay, p)).toBeLessThanOrEqual(BUDGET);
  });

  it('shows half an hour at noon at 5 s, because its four chunks do not fit at raw', () => {
    const p = plan(denseDay, [12 * HOUR, 12.5 * HOUR]);
    expect(p.detail).toBe('5s');
    expect(count(p, '30s')).toBe(0);
    expect(p.limited).toBe(true);
  });
});

it('a light day fits completely at raw, wherever the window is', () => {
  for (const window of [
    [0, DAY],
    [12 * HOUR, 12.5 * HOUR],
    [23 * HOUR, DAY],
  ] as [number, number][]) {
    const p = plan(lightDay, window);
    expect(count(p, 'raw')).toBe(24);
    expect(p.limited).toBe(false);
  }
});

describe('a year of one airport', () => {
  it('shows the year at 30 s without a mix of levels', () => {
    const p = plan(airportYear, [0, 366 * DAY]);
    expect(count(p, '30s')).toBe(366);
    expect(p.limited).toBe(true);
  });

  it('shows a week raw, keeps the year at 30 s and spends the rest on the neighbours', () => {
    const window: [number, number] = [100 * DAY, 107 * DAY];
    const p = plan(airportYear, window);
    expect(p.levels.size).toBe(366);
    const raw = at(airportYear, p, 'raw');
    expect(connected(raw)).toBe(true);
    expect(raw[0]).toBeLessThan(100);
    expect(raw.at(-1)).toBeGreaterThan(107);
    expect(p.limited).toBe(false);
    expect(points(airportYear, p)).toBeGreaterThan(0.95 * BUDGET);
    expect(points(airportYear, p)).toBeLessThanOrEqual(BUDGET);
  });

  it('puts the chunks of the window first', () => {
    const p = plan(airportYear, [100 * DAY + 3 * HOUR, 102 * DAY - 1]);
    expect([...p.levels.keys()].slice(0, 3)).toEqual(['100/all', '101/all', '102/all']);
    expect(p.inWindow).toBe(2);
  });
});

describe('a month of country days, too large even at 30 s', () => {
  it('loads from the start of the window as much as fits, and says so', () => {
    const p = plan(countryMonth, [0, 30 * DAY]);
    expect(at(countryMonth, p, '30s')).toEqual([0, 1, 2, 3, 4]);
    expect(p.limited).toBe(true);
    expect(p.inWindow).toBe(5);
    expect(points(countryMonth, p)).toBeLessThanOrEqual(BUDGET);
  });

  it('gives a short window detail and leaves out days that are far away', () => {
    const p = plan(countryMonth, [15 * DAY + 10 * HOUR, 15 * DAY + 11 * HOUR]);
    expect(p.levels.get('15/all')).toBe('5s');
    expect(p.levels.size).toBeGreaterThanOrEqual(4);
    expect(connected(countryMonth.flatMap((c, i) => (p.levels.has(c.key) ? [i] : [])))).toBe(true);
    expect(points(countryMonth, p)).toBeLessThanOrEqual(BUDGET);
  });
});

describe('playback at x600', () => {
  /** Half an hour of trail, four plans per second, each step 150 recorded seconds. */
  function play(
    chunks: ChunkInfo[],
    from: number,
    to: number,
    trail = HOUR / 2,
  ): { asked: string[]; plans: Plan[] } {
    const asked: string[] = [];
    const plans: Plan[] = [];
    let previous: Plan | null = null;
    for (let cursor = from; cursor <= to; cursor += 150) {
      const p = plan(chunks, [cursor - trail, cursor], BUDGET, previous, cursor);
      asked.push(...requests(previous, p));
      expect(points(chunks, p)).toBeLessThanOrEqual(BUDGET);
      plans.push(p);
      previous = p;
    }
    return { asked, plans };
  }

  it('asks for each chunk of the dense day once per level', () => {
    const { asked, plans } = play(denseDay, 0, DAY);
    expect(new Set(asked).size).toBe(asked.length);
    expect(asked.length).toBeLessThanOrEqual(48);
    // The aircraft in the air at the cursor are mostly from the youngest chunks, and these are always raw.
    for (const p of plans) expect([...p.levels.values()][0]).toBe('raw');
  });

  it('does not switch back and forth when the window is only a little too large', () => {
    const { asked } = play(denseDay, 0, DAY, 2 * HOUR);
    expect(asked.length).toBeLessThanOrEqual(55);
  });

  it('has the next chunk of the dense day ready before it enters the window', () => {
    const { plans } = play(denseDay, 0, DAY);
    let late = 0;
    for (let i = 1; i < plans.length; i++) {
      const newest = [...plans[i]!.levels.keys()][0]!;
      if (plans[i - 1]!.levels.get(newest) === '30s') late += 1;
    }
    // In the ten busiest hours the window alone fills the budget.
    expect(late).toBeLessThanOrEqual(10);
  });

  it('asks nothing at all on a day that is loaded completely', () => {
    let previous: Plan | null = plan(lightDay, [0, DAY]);
    for (let cursor = 0; cursor <= DAY; cursor += 150) {
      const p: Plan = plan(lightDay, [cursor - HOUR, cursor], BUDGET, previous, cursor);
      expect(requests(previous, p)).toEqual([]);
      previous = p;
    }
  });

  it('asks for each day of a year once', { timeout: 30_000 }, () => {
    const { asked } = play(airportYear, 100 * DAY, 130 * DAY);
    expect(new Set(asked).size).toBe(asked.length);
  });
});

it('a window that trembles at the limit of a chunk causes no requests', () => {
  for (const chunks of [denseDay, airportYear, countryMonth]) {
    const length = chunks[1]!.start;
    const middle = Math.floor(chunks.length / 2) * length;
    let previous = plan(chunks, [middle, middle + length / 2]);
    let asked = 0;
    for (let i = 0; i < 40; i++) {
      const shift = i % 2 ? 1 : -1;
      const p = plan(chunks, [middle + shift, middle + shift + length / 2], BUDGET, previous);
      if (i >= 2) asked += requests(previous, p).length;
      previous = p;
    }
    expect(asked).toBe(0);
  }
});

describe('changing the budget', () => {
  it('uses more and gives back what no longer fits', () => {
    const small = plan(denseDay, [0, DAY], 4e6);
    expect(count(small, '30s')).toBe(24);
    const medium = plan(denseDay, [0, DAY], BUDGET, small);
    expect(count(medium, '5s')).toBe(24);
    const large = plan(denseDay, [0, DAY], 50e6, medium);
    expect(count(large, 'raw')).toBe(24);
    expect(large.limited).toBe(false);
    const smallAgain = plan(denseDay, [0, DAY], 4e6, large);
    expect(points(denseDay, smallAgain)).toBeLessThanOrEqual(4e6);
    expect(smallAgain.levels.size).toBe(24);
  });

  it('always shows one chunk, even above the budget', () => {
    const p = plan(countryMonth, [3 * DAY + 5 * HOUR, 4 * DAY - 1], 1e6);
    expect([...p.levels]).toEqual([['3/all', '30s']]);
  });
});

it('keeps detail that is there as long as there is room for it', () => {
  const whole = plan(denseDay, [0, DAY]);
  const hour = plan(denseDay, [12 * HOUR, 12.5 * HOUR], BUDGET, whole);
  expect(count(hour, '5s')).toBeGreaterThan(3);
  expect(points(denseDay, hour)).toBeLessThanOrEqual(BUDGET);
});

it('does not ask for a finer level that has the same points, nor for empty chunks', () => {
  const sparse = chunksOf(4, HOUR, { raw: 4000, '5s': 4000, '30s': 4000 });
  sparse[2]!.points = { raw: 0, '5s': 0, '30s': 0 };
  const p = plan(sparse, [0, 4 * HOUR]);
  expect([...p.levels.values()]).toEqual(['30s', '30s', '30s']);
  expect(p.limited).toBe(false);
  expect(plan([], [0, 1]).levels.size).toBe(0);
});

describe('with recurring times', () => {
  /** Six to nine o'clock on each day but the last two of the week. */
  const mornings = Float64Array.from(
    Array.from({ length: 366 }, (_, day) => day)
      .filter((day) => day % 7 < 5)
      .flatMap((day) => [day * DAY + 6 * HOUR, day * DAY + 9 * HOUR]),
  );
  const withPeriods = (chunks: ChunkInfo[], window: [number, number], periods: Float64Array | null) =>
    planLoading({
      chunks,
      window,
      periods,
      focus: window[0],
      budget: BUDGET,
      previous: null,
      loaded: new Map(),
    });

  it('gives the detail to the hours that are drawn', () => {
    const without = withPeriods(denseDay, [0, DAY], null);
    const p = withPeriods(denseDay, [0, DAY], mornings);
    expect(count(without, 'raw')).toBe(0);
    // Flights that start from 4 to 9 o'clock are in the air from 6 to 9, and all their points fit.
    expect(p.inWindow).toBeLessThan(8);
    for (const i of [4, 5, 6, 7, 8]) expect(p.levels.get(denseDay[i]!.key)).toBe('raw');
    // The others stay loaded, so that switching it off shows something at once.
    expect(p.levels.size).toBe(24);
    expect(points(denseDay, p)).toBeLessThanOrEqual(BUDGET);
  });

  it('leaves whole days out of the window', () => {
    const p = withPeriods(airportYear, [0, 14 * DAY], mornings);
    const first = [...p.levels.keys()].slice(0, p.inWindow);
    expect(first).toHaveLength(10);
    expect(first).not.toContain(airportYear[5]!.key);
  });

  it('loads the recording as before if none of it is at these times', () => {
    const p = withPeriods(lightDay, [0, DAY], new Float64Array());
    expect(p.inWindow).toBe(0);
    expect(p.levels.size).toBe(24);
  });
});
