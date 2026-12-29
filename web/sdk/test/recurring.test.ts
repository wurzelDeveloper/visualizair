import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { effective, isInPeriods, recurringPeriods, zoneName } from '../src/recurring.ts';
import type { RecurringTime } from '../src/types.ts';
import { atMost } from './speed';

/** The tests of the engine read the same file. */
const file = `${import.meta.dirname}/../../../packages/visualizair/tests/recurring_cases.json`;
const cases = JSON.parse(readFileSync(file, 'utf8')) as {
  name: string;
  recurring: RecurringTime;
  start: number;
  end: number;
  periods: [number, number][];
}[];

describe('recurringPeriods', () => {
  it('has the cases that the engine is tested with', () => expect(cases.length).toBeGreaterThan(30));

  it.each(cases)('$name', ({ recurring, start, end, periods }) => {
    const found = recurringPeriods(recurring, start, end);
    expect([...found]).toEqual(periods.flat());
  });

  it('is quick enough to follow the hand, for ten years', () => {
    const begin = performance.now();
    const mornings = { days: [0, 1, 2, 3, 4], from: 6 * 3600, to: 9 * 3600, zone: 'Europe/Berlin' };
    const periods = recurringPeriods(mornings, 1.4e9, 1.4e9 + 3650 * 86400);
    expect(periods.length / 2).toBeGreaterThan(2600);
    expect(performance.now() - begin).toBeLessThan(atMost(150));
  });
});

describe('a recurring time', () => {
  const time = (days: number[] | null, from: number | null, to: number | null) => ({
    ...{ days, from, to, zone: 'UTC' },
  });

  it('that leaves nothing out is none', () => {
    expect(effective(null)).toBeNull();
    expect(effective(time(null, null, null))).toBeNull();
    expect(effective(time([6, 5, 4, 3, 2, 1, 0], 0, 86400))).toBeNull();
    expect(effective(time(null, 3600, 3600))).toBeNull();
    for (const some of [time([0], null, null), time(null, 0, 3600), time(null, 3600, null)]) {
      expect(effective(some)).toBe(some);
    }
  });

  it('touches what goes on into a span, but not what begins at its end', () => {
    const periods = Float64Array.of(100, 200, 300, 400);
    expect(isInPeriods(periods, 50, 100)).toBe(true);
    expect(isInPeriods(periods, 50, 99)).toBe(false);
    expect(isInPeriods(periods, 200, 299)).toBe(false);
    expect(isInPeriods(periods, 400, 500)).toBe(false);
    expect(isInPeriods(null, 400, 500)).toBe(true);
  });
});

describe('zoneName', () => {
  it('writes a zone as the engine wants it, and refuses what is none', () => {
    expect(zoneName('europe/berlin')).toBe('Europe/Berlin');
    expect(zoneName('utc')).toBe('UTC');
    // Whichever of the two names the browser prefers.
    expect(zoneName('Asia/Calcutta')).toBe('Asia/Calcutta');
    expect(zoneName('Asia/Kolkata')).toBe('Asia/Kolkata');
    for (const wrong of ['', 'Hamburg', '+02:00', 'Europe/', '../x']) expect(zoneName(wrong)).toBeNull();
  });
});
