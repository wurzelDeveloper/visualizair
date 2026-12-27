import { describe, expect, it } from 'vitest';
import { DAY, HOUR } from '../src/time';
import { density } from '../src/timeline/density';
import { axisTop, histogramInterval, timeTicks } from '../src/timeline/ticks';
import { nextWindow, typedTime, withSide } from '../src/timeline/window';

const at = (iso: string) => Date.parse(iso) / 1000;

/** One stretch for each flight. */
const stretches = (start: number[], end: number[]) => ({ flight: start.map((_, i) => i), start, end });

describe('density', () => {
  it('counts a flight only for the part of an interval in which it flies', () => {
    // From the middle of the first interval to a quarter of the third.
    expect([...density(stretches([5], [22.5]), null, 0, 10, 4)]).toEqual([0.5, 1, 0.25, 0]);
    expect([...density(stretches([2], [4]), null, 0, 10, 2)]).toEqual([expect.closeTo(0.2), 0]);
  });

  it('cuts flights at the ends of the visible part', () => {
    expect([...density(stretches([-100, 25], [100, 1000]), null, 0, 10, 3)]).toEqual([1, 1, 1.5]);
    expect([...density(stretches([-100, 40], [-50, 50]), null, 0, 10, 3)]).toEqual([0, 0, 0]);
  });

  it('agrees with a slow count for many flights', () => {
    const starts = Array.from({ length: 500 }, (_, i) => (i * 7919) % 1000);
    const ends = starts.map((start, i) => start + ((i * 104729) % 300));
    const levels = density(stretches(starts, ends), null, 100, 25, 30);
    levels.forEach((level, k) => {
      const [from, to] = [100 + k * 25, 125 + k * 25];
      const overlap = starts.reduce(
        (sum, start, i) => sum + Math.max(0, Math.min(to, ends[i]!) - Math.max(from, start)),
        0,
      );
      expect(level).toBeCloseTo(overlap / 25, 3);
    });
  });

  it('leaves out hidden flights', () => {
    expect([...density(stretches([0, 0], [10, 10]), Uint8Array.of(0, 1), 0, 10, 1)]).toEqual([1]);
  });

  it('counts a flight only while it is received in the air', () => {
    const withHole = { flight: [1, 1], start: [0, 30], end: [10, 40] };
    expect([...density(withHole, Uint8Array.of(0, 1), 0, 10, 4)]).toEqual([1, 0, 0, 1]);
    expect([...density(withHole, Uint8Array.of(1, 0), 0, 10, 4)]).toEqual([0, 0, 0, 0]);
  });
});

describe('histogramInterval', () => {
  it('never cuts days into parts of different length', () => {
    expect(histogramInterval(3 * HOUR)).toBe(DAY);
    for (let wanted = 1; wanted < DAY; wanted *= 1.3) expect(DAY % histogramInterval(wanted)).toBe(0);
  });
});

describe('timeTicks', () => {
  const labels = (from: string, to: string, most: number) =>
    timeTicks(at(from), at(to), most).map((tick) => tick.label);

  it('names hours, and the day at midnight', () => {
    expect(labels('2026-09-18T18:00:00Z', '2026-09-19T06:00:00Z', 5)).toEqual([
      ...['18:00', '21:00', 'Sat 19 Sep', '03:00', '06:00'],
    ]);
  });
  it('shows seconds when zoomed in', () => {
    expect(labels('2026-09-18T10:00:00Z', '2026-09-18T10:01:00Z', 5)).toContain('10:00:15');
  });
  it('names months, and the year in January', () => {
    expect(labels('2025-10-15T00:00:00Z', '2026-03-10T00:00:00Z', 8)).toEqual([
      'Nov',
      'Dec',
      '2026',
      'Feb',
      'Mar',
    ]);
  });
  it('starts days again with every month', () => {
    const days = labels('2026-01-20T00:00:00Z', '2026-02-25T00:00:00Z', 10);
    expect(days).toEqual([
      ...['Wed 21 Jan', 'Mon 26 Jan', 'Sun 1 Feb', 'Fri 6 Feb', 'Wed 11 Feb', 'Mon 16 Feb', 'Sat 21 Feb'],
    ]);
  });
  it('keeps to about the wanted number at every zoom', () => {
    const from = at('2025-01-01T00:00:00Z');
    for (let span = 60; span < 3 * 366 * DAY; span *= 1.7) {
      const { length } = timeTicks(from + 1234, from + 1234 + span, 12);
      expect(length).toBeGreaterThan(2);
      expect(length).toBeLessThan(16);
    }
  });
});

it('ends axes at round numbers just above the values', () => {
  expect([0, 0.7, 1, 1011, 41995, 200, 451].map(axisTop)).toEqual([1, 0.8, 1, 1200, 50000, 200, 500]);
});

describe('withSide', () => {
  const period: [number, number] = [0, 1000];
  it('changes one side', () => {
    expect(withSide([100, 200], 0, 150, period)).toEqual([150, 200]);
    expect(withSide([100, 200], 1, 900, period)).toEqual([100, 900]);
  });
  it('moves the window with its length if start and end would change places', () => {
    expect(withSide([100, 200], 0, 500, period)).toEqual([500, 600]);
    expect(withSide([500, 600], 1, 300, period)).toEqual([200, 300]);
  });
  it('stays inside the recording', () => {
    expect(withSide([100, 200], 0, -50, period)).toEqual([0, 200]);
    expect(withSide([100, 200], 0, 950, period)).toEqual([950, 1000]);
    expect(withSide([100, 200], 0, 1000, period)).toBeNull();
    expect(withSide([100, 200], 1, 0, period)).toBeNull();
  });
});

describe('typedTime', () => {
  const typed = (text: string, from: string, to: string) => {
    const time = typedTime(text, 1, [at(from), at(to)]);
    return time === null ? null : new Date(time * 1000).toISOString().slice(0, 16);
  };
  it('means the day of the start if the end lay on another one', () => {
    expect(typed('11:00', '2026-09-19T08:00Z', '2026-09-21T00:00Z')).toBe('2026-09-19T11:00');
    expect(typed('11:00', '2026-09-19T08:00Z', '2026-09-19T09:00Z')).toBe('2026-09-19T11:00');
  });
  it('means the morning after for a window over midnight', () => {
    expect(typed('07:00', '2026-09-19T22:00Z', '2026-09-20T06:00Z')).toBe('2026-09-20T07:00');
  });
  it('believes a date, and refuses what is no time', () => {
    expect(typed('20 Sep 05:00', '2026-09-19T22:00Z', '2026-09-20T06:00Z')).toBe('2026-09-20T05:00');
    expect(typed('later', '2026-09-19T22:00Z', '2026-09-20T06:00Z')).toBeNull();
  });
});

describe('nextWindow', () => {
  const next = (window: [number, number], visible = [1, 1]) =>
    nextWindow(window, [0, 1000], [100, 700], [200, 800], Uint8Array.from(visible));
  it('goes on in steps of its length to the next flight', () => {
    expect(next([300, 350])).toEqual([700, 750]);
    expect(next([310, 350])).toEqual([670, 710]);
  });
  it('goes back if none follows', () => {
    expect(next([900, 950])).toEqual([800, 850]);
    expect(next([300, 350], [1, 0])).toEqual([200, 250]);
  });
  it('finds nothing without flights', () => expect(next([300, 350], [0, 0])).toBeNull());
});
