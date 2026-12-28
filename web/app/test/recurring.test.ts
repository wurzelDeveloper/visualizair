import { expect, it } from 'vitest';
import {
  daysText,
  hasOneDay,
  hoursText,
  readHours,
  recurringText,
  simplified,
} from '../src/filters/recurring';

const HOUR = 3600;
const zone = 'Europe/Berlin';

it('writes days and hours in the words of the engine', () => {
  expect(daysText([0, 1, 2, 3, 4])).toBe('Mon to Fri');
  expect(daysText([6, 5])).toBe('Sat, Sun');
  expect(daysText([0, 4, 5, 6])).toBe('Fri to Mon');
  expect(daysText([0, 2, 3])).toBe('Mon, Wed, Thu');
  const days = [0, 1, 2, 3, 4];
  expect(recurringText({ days, from: 6 * HOUR, to: 9 * HOUR, zone })).toBe(
    'Mon to Fri, 06:00 to 09:00 Europe/Berlin',
  );
  expect(recurringText({ days: null, from: 22 * HOUR, to: null, zone: 'UTC' })).toBe(
    'Every day, 22:00 to 24:00 UTC',
  );
  expect(recurringText({ days: [6], from: null, to: null, zone: 'UTC' })).toBe('Sun, all day UTC');
});

it('reads what somebody types as a time of day', () => {
  expect(['6', '6:30', '0630', '06:00:30', '24:00', ' 9 '].map(readHours)).toEqual([
    ...[6 * HOUR, 6.5 * HOUR, 6.5 * HOUR, 6 * HOUR + 30, 24 * HOUR, 9 * HOUR],
  ]);
  expect(['', 'noon', '25', '24:01', '6:70', '-1'].map(readHours)).toEqual(Array(6).fill(null));
  expect([0, 6.5 * HOUR, 6 * HOUR + 30, 24 * HOUR].map(hoursText)).toEqual([
    ...['00:00', '06:30', '06:00:30', '24:00'],
  ]);
});

it('knows when nothing is left out', () => {
  const all = { days: null, from: null, to: null, zone };
  expect(simplified(all)).toBeNull();
  expect(simplified({ ...all, days: [] })).toBeNull();
  expect(simplified({ ...all, days: [0, 1, 2, 3, 4, 5, 6], from: 0, to: 24 * HOUR })).toBeNull();
  expect(simplified({ ...all, days: [3] })).toEqual({ ...all, days: [3] });
  expect(simplified({ ...all, from: 0, to: 6 * HOUR })).toMatchObject({ from: 0, to: 6 * HOUR });
  expect(simplified({ ...all, from: 6 * HOUR, to: 24 * HOUR })).toMatchObject({ from: 6 * HOUR, to: null });
});

it('a day that ends at midnight is one day', () => {
  const start = Date.UTC(2026, 8, 18) / 1000;
  expect(hasOneDay({ start, end: start + 86_400 })).toBe(true);
  expect(hasOneDay({ start, end: start + 86_401 })).toBe(false);
});
