import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { PixelRatio } from '../src/pixelRatio.ts';

/** A map that takes `cost` ms for a frame at full resolution, half of it for the pixels. */
class FakeMap {
  ratio = 1;
  moving = false;
  cost = 60;
  private listener = () => {};
  on(_: 'render', listener: () => void): void {
    this.listener = listener;
  }
  isMoving = () => this.moving;
  getPixelRatio = () => this.ratio;
  setPixelRatio(ratio: number): void {
    this.ratio = ratio;
  }
  redraw(): void {
    this.listener();
  }
  /** Moves for so many frames, then rests. Returns the resolution of each frame. */
  move(frames: number): number[] {
    this.moving = true;
    const ratios: number[] = [];
    for (let i = 0; i < frames; i++) {
      vi.advanceTimersByTime(this.cost * (0.5 + 0.5 * (this.ratio / window.devicePixelRatio) ** 2));
      ratios.push(this.ratio);
      this.listener();
    }
    this.moving = false;
    vi.advanceTimersByTime(1000);
    return ratios;
  }
}

let map: FakeMap;
let pixelRatio: PixelRatio;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('window', { devicePixelRatio: 1, addEventListener() {}, removeEventListener() {} });
  map = new FakeMap();
  pixelRatio = new PixelRatio(map as unknown as MapLibreMap);
});
afterEach(() => {
  pixelRatio.destroy();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test('a slow movement gets fewer pixels, and the resting map all of them', () => {
  const ratios = map.move(60);
  expect(ratios.slice(0, 20)).toEqual(Array(20).fill(1));
  expect(ratios.at(-1)).toBe(0.5);
  expect(map.ratio).toBe(1);
});

test('the next movement starts with what was enough before', () => {
  map.move(60);
  expect(map.move(10).slice(2)).toEqual(Array(8).fill(0.5));
});

test('once the map is fast, the full resolution comes back, but not during a movement', () => {
  map.move(60);
  map.cost = 20;
  expect(new Set(map.move(60).slice(2))).toEqual(new Set([0.5]));
  expect(new Set(map.move(60))).toEqual(new Set([1]));
});

test('a fast movement and slow frames without a movement change nothing', () => {
  map.cost = 25;
  expect(new Set(map.move(60))).toEqual(new Set([1]));
  for (let i = 0; i < 60; i++) {
    vi.advanceTimersByTime(100);
    map.redraw();
  }
  expect(map.ratio).toBe(1);
});

test('a fine screen goes down in steps', () => {
  window.devicePixelRatio = 2;
  map.ratio = 2;
  map.cost = 100;
  expect([...new Set(map.move(80))]).toEqual([2, 1, 0.5]);
  expect(map.ratio).toBe(2);
});
