import { describe, expect, it, vi } from 'vitest';
import { PlaybackClock } from '../src/playback.ts';

/** A dataset from 1000 to 9000 and a map that shows what the clock says. */
function setup(window: [number, number] = [1000, 9000]) {
  const shown: { window: [number, number]; cursor: number | null; settled: boolean }[] = [];
  let state = window;
  const requestFrame = vi.fn();
  const onSettings = vi.fn();
  const clock = new PlaybackClock({
    period: () => [1000, 9000],
    window: () => state,
    show(next, cursor, settled) {
      shown.push({ window: next, cursor, settled });
      if (settled) state = next;
    },
    onSettings,
    requestFrame,
  });
  clock.speed = 100;
  clock.trail = 600;
  let now = 0;
  const run = (frames: number, step = 20) => {
    for (let i = 0; i < frames; i++) clock.advance((now += step));
  };
  return { clock, shown, onSettings, requestFrame, run, last: () => shown.at(-1)!, state: () => state };
}

describe('PlaybackClock', () => {
  it('starts at the beginning of the window, runs at its speed and draws a trail behind the cursor', () => {
    const t = setup([3000, 5000]);
    t.clock.play();
    expect(t.last()).toEqual({ window: [2400, 3000], cursor: 3000, settled: true });
    t.run(51);
    expect(t.last().cursor).toBeCloseTo(3000 + 100);
    expect(t.last().window).toEqual([t.last().cursor! - 600, t.last().cursor]);
  });

  it('tells the state only a few times per second, but every frame to the listeners', () => {
    const t = setup();
    const ticks = vi.fn();
    t.clock.onTick(ticks);
    t.clock.play();
    t.shown.length = 0;
    ticks.mockClear();
    t.run(100, 16);
    expect(ticks).toHaveBeenCalledTimes(100);
    const settled = t.shown.filter((entry) => entry.settled).length;
    expect(settled).toBeGreaterThanOrEqual(6);
    expect(settled).toBeLessThanOrEqual(8);
  });

  it('does not jump after the page was hidden', () => {
    const t = setup();
    t.clock.play();
    t.run(1);
    t.run(1, 60_000);
    expect(t.last().cursor).toBeLessThanOrEqual(1000 + 25);
  });

  it('tells the exact moment on pause, goes on from there, and stops with the old window', () => {
    const t = setup([3000, 5000]);
    t.clock.play();
    t.run(4);
    t.clock.pause();
    const { cursor } = t.last();
    expect(t.last().settled).toBe(true);
    t.run(5);
    expect(t.last().cursor).toBe(cursor);
    t.clock.play();
    expect(t.last().cursor).toBe(cursor);
    t.clock.stop();
    expect(t.last()).toEqual({ window: [3000, 5000], cursor: null, settled: true });
    expect(t.clock.playing).toBe(false);
  });

  it('pauses at the end of the data and starts again where it had started', () => {
    const t = setup([8900, 9000]);
    t.clock.play();
    t.run(100);
    expect(t.clock.playing).toBe(false);
    expect(t.last().cursor).toBe(9000);
    t.clock.play();
    expect(t.last().cursor).toBe(8900);
  });

  it('starts from the beginning of the recording if the window lies at its very end', () => {
    const t = setup([9000, 9000]);
    t.clock.play();
    expect(t.last().cursor).toBe(1000);
  });

  it('requests frames only while playing', () => {
    const t = setup();
    t.clock.play();
    t.run(3);
    expect(t.requestFrame).toHaveBeenCalledTimes(4);
    t.clock.pause();
    t.run(3);
    expect(t.requestFrame).toHaveBeenCalledTimes(4);
  });

  it('follows a cursor that somebody else sets, and keeps the trail', () => {
    const t = setup([3000, 5000]);
    t.clock.play();
    t.clock.seek(5000);
    expect(t.last()).toMatchObject({ window: [4400, 5000], cursor: 5000 });
    t.clock.seek(1200);
    expect(t.last().window).toEqual([1000, 1200]);
    expect(t.clock.trail).toBe(600);
    expect(t.clock.playing).toBe(true);
    t.clock.stop();
    expect(t.last().window).toEqual([3000, 5000]);
  });

  it('ends with another window than the one from before', () => {
    const t = setup();
    t.clock.play();
    t.clock.leave([6000, 7000]);
    expect(t.last()).toEqual({ window: [6000, 7000], cursor: null, settled: true });
    expect([t.clock.playing, t.clock.trail]).toEqual([false, 600]);
  });

  it('tells its settings, with the window that a stop brings back', () => {
    const t = setup([3000, 5000]);
    t.clock.play();
    expect(t.onSettings).toHaveBeenLastCalledWith({ speed: 100, trail: 600, window: [3000, 5000] });
    t.clock.stop();
    expect(t.onSettings).toHaveBeenLastCalledWith({ speed: 100, trail: 600, window: null });
  });

  it('goes on with the settings of a saved view', () => {
    const t = setup();
    t.clock.configure({ speed: 300, trail: 100, window: [2000, 4000] });
    t.clock.seek(3000);
    expect(t.last().window).toEqual([2900, 3000]);
    t.clock.stop();
    expect(t.last().window).toEqual([2000, 4000]);
  });

  it('shows a longer trail at once while paused', () => {
    const t = setup();
    const changed = vi.fn();
    t.clock.seek(5000);
    t.clock.onChange(changed);
    t.clock.trail = 1200;
    expect(t.last().window).toEqual([3800, 5000]);
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it('ignores speeds and trails that make no sense', () => {
    const { clock } = setup();
    clock.speed = 0;
    clock.speed = NaN;
    clock.trail = -5;
    expect([clock.speed, clock.trail]).toEqual([100, 600]);
  });
});
