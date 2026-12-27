import { describe, expect, it } from 'vitest';
import { clock, DAY, duration, parseTime, period } from '../src/time';

const at = (iso: string) => Date.parse(iso) / 1000;
const reference = at('2026-09-18T06:30:00Z');

describe('parseTime', () => {
  it.each([
    ['2026-09-18 06:00', '2026-09-18T06:00:00Z'],
    ['2026-09-18T06:00:05Z', '2026-09-18T06:00:05Z'],
    ['2026-9-1 6', '2026-09-01T06:00:00Z'],
    ['  7:05 UTC ', '2026-09-18T07:05:00Z'],
    ['07:05:30', '2026-09-18T07:05:30Z'],
    ['24:00', '2026-09-19T00:00:00Z'],
    ['3 Oct', '2026-10-03T00:00:00Z'],
    ['Fri 18 Sep 06:00', '2026-09-18T06:00:00Z'],
    ['3 october 2025 12:30', '2025-10-03T12:30:00Z'],
  ])('reads %s', (text, expected) => {
    expect(parseTime(text, reference)).toBe(at(expected));
  });

  it('takes a date alone as the whole day', () => {
    expect(parseTime('2026-09-18', reference)).toBe(at('2026-09-18T00:00:00Z'));
    expect(parseTime('2026-09-18', reference, true)).toBe(at('2026-09-19T00:00:00Z'));
  });

  it.each(['', 'soon', '25:00', '6:75', '2026-02-31', '2026-13-01', '3 Foo', '12.5'])(
    'refuses "%s"',
    (text) => {
      expect(parseTime(text, reference)).toBeNull();
    },
  );
});

it('writes durations', () => {
  expect([42, 90, 3900, 7200, DAY, 3 * DAY + 4 * 3600].map(duration)).toEqual([
    ...['42 s', '1 min 30 s', '1 h 05 min', '2 h', '24 h', '3 d 4 h'],
  ]);
});

it('writes the clock before 1970 and with fractions', () => {
  expect(clock(-1)).toBe('23:59:59');
  expect(clock(59.99)).toBe('00:00:59');
});

it('names a period without repeating a year, and midnight ends the day before', () => {
  expect(period(at('2026-09-18T00:00:00Z'), at('2026-09-19T00:00:00Z'))).toBe('Fri 18 Sep 2026');
  expect(period(at('2026-09-18T00:00:00Z'), at('2026-10-03T12:00:00Z'))).toBe('18 Sep to 3 Oct 2026');
  expect(period(at('2025-07-01T00:00:00Z'), at('2026-06-30T12:00:00Z'))).toBe('1 Jul 2025 to 30 Jun 2026');
});
