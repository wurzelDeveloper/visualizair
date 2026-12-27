import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Loader } from '../src/loader.ts';
import type { ChunkInfo, Level, LoadProgress, TrackChunk } from '../src/types.ts';
import { airportYear, countryMonth, DAY, denseDay, HOUR, lightDay } from './chunks.ts';

/** A server with answers under control of the test, and the map behind the loader. */
function setup(chunks: ChunkInfo[], budget = 10e6) {
  const infos = new Map(chunks.map((info) => [info.key, info]));
  const asked: string[] = [];
  const open: { id: string; answer(): void; fail(message: string): void }[] = [];
  const maps: TrackChunk[][] = [];
  const progress: LoadProgress[] = [];
  let aborted = 0;
  let mostParallel = 0;
  let mostPoints = 0;
  const loader = new Loader({
    chunks,
    budget,
    fetch(key: string, level: Level, signal: AbortSignal) {
      const id = `${key} ${level}`;
      asked.push(id);
      return new Promise((resolve, reject) => {
        const request = {
          id,
          answer: () => {
            open.splice(open.indexOf(request), 1);
            resolve({ key, level, length: infos.get(key)!.points[level] } as TrackChunk);
          },
          fail: (message: string) => {
            open.splice(open.indexOf(request), 1);
            reject(new Error(message));
          },
        };
        open.push(request);
        mostParallel = Math.max(mostParallel, open.length);
        signal.addEventListener('abort', () => {
          aborted += 1;
          const index = open.indexOf(request);
          if (index >= 0) open.splice(index, 1);
          reject(new DOMException('aborted', 'AbortError'));
        });
      });
    },
    onChunks(map) {
      maps.push(map);
      mostPoints = Math.max(
        mostPoints,
        map.reduce((sum, chunk) => sum + chunk.length, 0),
      );
    },
    onProgress: (value) => progress.push(value),
  });
  return {
    loader,
    asked,
    open,
    maps,
    progress,
    counts: () => ({ aborted, mostParallel, mostPoints }),
    levels: () => new Map(maps.at(-1)?.map((chunk) => [chunk.key, chunk.level])),
    /** Answers everything until nothing is open. */
    async finish() {
      while (open.length > 0) {
        open[0]!.answer();
        await vi.advanceTimersByTimeAsync(0);
      }
    },
  };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe('Loader', () => {
  it('loads a whole day coarse first, then in detail, and never removes a chunk before its successor is there', async () => {
    const t = setup(lightDay);
    t.loader.update([0, DAY], 0);
    expect(t.open).toHaveLength(6);
    await t.finish();
    expect(t.asked.slice(0, 24).every((id) => id.endsWith('30s'))).toBe(true);
    expect(t.asked.slice(24).every((id) => id.endsWith('raw'))).toBe(true);
    expect(t.asked).toHaveLength(48);
    expect(t.counts().mostParallel).toBe(6);
    for (let i = 1; i < t.maps.length; i++) {
      const now = new Set(t.maps[i]!.map((chunk) => chunk.key));
      for (const chunk of t.maps[i - 1]!) expect(now.has(chunk.key)).toBe(true);
      // Always in order of time, so that a new level is drawn at the same place in the stack.
      const order = t.maps[i]!.map((chunk) => lightDay.findIndex((info) => info.key === chunk.key));
      expect(order).toEqual(order.toSorted((a, b) => a - b));
    }
    const fractions = t.progress.map((p) => p.fraction);
    expect(fractions).toEqual(fractions.toSorted((a, b) => a - b));
    expect(t.progress.at(-1)).toMatchObject({ fraction: 1, limited: false, loaded: { raw: 24, '30s': 0 } });
    expect(t.progress.at(-2)!.fraction).toBeLessThan(1);
  });

  it('completes the window before the rest of the period', async () => {
    const t = setup(airportYear);
    t.loader.update([200 * DAY + 5 * HOUR, 200 * DAY + 6 * HOUR], 200 * DAY + 5 * HOUR);
    await t.finish();
    expect(t.asked[0]).toBe('200/all 30s');
    expect(t.asked.indexOf('200/all raw')).toBeLessThanOrEqual(6);
    expect(t.levels().size).toBe(366);
  });

  it('stays within the budget at every moment, also when the window moves', async () => {
    for (const chunks of [denseDay, countryMonth]) {
      const t = setup(chunks);
      const length = chunks.at(-1)!.end;
      for (let start = 0; start < length; start += length / 11) {
        t.loader.update([start, start + length / 40], start);
        await vi.advanceTimersByTimeAsync(250);
        await t.finish();
        expect(t.progress.at(-1)!.fraction).toBe(1);
      }
      expect(t.counts().mostPoints).toBeLessThanOrEqual(10e6);
    }
  });

  it('cancels what the moving window no longer needs', async () => {
    const t = setup(countryMonth);
    t.loader.update([0, HOUR], 0);
    t.loader.update([20 * DAY, 20 * DAY + HOUR], 20 * DAY);
    await vi.advanceTimersByTimeAsync(250);
    expect(t.counts().aborted).toBeGreaterThan(0);
    expect(t.open.map(({ id }) => id)).toContain('20/all 30s');
    expect(t.open.map(({ id }) => id)).not.toContain('0/all 30s');
    await t.finish();
    expect(t.levels().has('0/all')).toBe(false);
  });

  it('plans at most five times per second, and does not miss the last position', async () => {
    const t = setup(countryMonth);
    for (let i = 0; i <= 60; i++) {
      const start = (i / 60) * 24.5 * DAY;
      t.loader.update([start, start + HOUR], start);
      await vi.advanceTimersByTimeAsync(16);
    }
    await vi.advanceTimersByTimeAsync(250);
    await t.finish();
    expect(t.levels().get('24/all')).toBe('5s');
    expect(t.asked.length).toBeLessThan(45);
  });

  it('asks for little during playback at x600 with a slow server', async () => {
    const t = setup(denseDay);
    // 16 ms per frame, 9.6 recorded seconds; a request takes 300 ms.
    let frame = 0;
    for (let cursor = 0; cursor < DAY; cursor += 9.6) {
      t.loader.update([cursor - HOUR / 2, cursor], cursor);
      if (frame++ % 19 === 0) for (const request of [...t.open]) request.answer();
      await vi.advanceTimersByTimeAsync(16);
    }
    expect(new Set(t.asked).size).toBe(t.asked.length);
    expect(t.asked.length).toBeLessThanOrEqual(48);
    expect(t.counts()).toMatchObject({ aborted: 0 });
    expect(t.counts().mostPoints).toBeLessThanOrEqual(10e6);
  });

  it('takes the coarse level from memory when the budget becomes smaller', async () => {
    const t = setup(lightDay);
    t.loader.update([0, DAY], 0);
    await t.finish();
    const before = t.asked.length;
    t.loader.setBudget(2e6);
    expect(new Set(t.levels().values())).toEqual(new Set(['30s']));
    expect(t.levels().size).toBe(24);
    expect(t.asked).toHaveLength(before);
    expect(t.progress.at(-1)!.limited).toBe(true);
    t.loader.setBudget(10e6);
    await t.finish();
    expect(new Set(t.levels().values())).toEqual(new Set(['raw']));
  });

  it('repeats failed requests with growing pauses, tells after the third, and forgets the message on success', async () => {
    const t = setup(lightDay.slice(0, 1));
    t.loader.update([0, HOUR], 0);
    for (const pause of [1000, 2000]) {
      t.open[0]!.fail('No connection');
      await vi.advanceTimersByTimeAsync(pause - 1);
      expect(t.open).toHaveLength(0);
      expect(t.progress.at(-1)!.error).toBeNull();
      await vi.advanceTimersByTimeAsync(1);
      expect(t.open).toHaveLength(1);
    }
    t.open[0]!.fail('No connection');
    await vi.advanceTimersByTimeAsync(0);
    expect(t.progress.at(-1)).toMatchObject({ error: 'No connection', fraction: 0 });
    await vi.advanceTimersByTimeAsync(4000);
    await t.finish();
    expect(t.progress.at(-1)).toMatchObject({ error: null, fraction: 1 });
  });

  it('is silent after destroy', async () => {
    const t = setup(lightDay);
    t.loader.update([0, DAY], 0);
    t.open[0]!.fail('x');
    await vi.advanceTimersByTimeAsync(0);
    const { length } = t.progress;
    t.loader.update([0, HOUR], 0);
    t.loader.destroy();
    expect(t.open).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(t.progress).toHaveLength(length);
    expect(t.maps).toHaveLength(0);
    expect(t.asked.length).toBeLessThanOrEqual(7);
  });
});
