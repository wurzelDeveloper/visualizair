import { expect, it } from 'vitest';
import { factText, pageScopeText, scopeText, wholeScopeText } from '../src/analyses/scope';

const midnight = Date.UTC(2026, 8, 18) / 1000;
const day = { start: midnight + 30, end: midnight + 86_399 };
const week = { start: midnight, end: midnight + 7 * 86_400 };
const all = { start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null };

it('says what an analysis uses', () => {
  const flights = 1204;
  expect(pageScopeText({ ...all, flights, everything: true }, 1204, day)).toBe(
    'Uses the whole recording: 1,204 flights.',
  );
  const some = { ...all, start: midnight + 6 * 3600, end: midnight + 9 * 3600, altitudeMax: 3048 };
  // Of all that pass the filters, only those that fly in these hours.
  expect(pageScopeText({ ...some, flights, everything: false }, 97, day)).toBe(
    'Uses the current filters: 97 flights, 06:00 to 09:00, up to 10,000 ft.',
  );
  expect(pageScopeText({ ...some, flights, everything: false }, null, day)).toBe(
    'Uses the current filters: 06:00 to 09:00, up to 10,000 ft.',
  );
  expect(scopeText(some, 1, week)).toBe('1 flight, Fri 18 Sep 06:00 to 09:00, up to 10,000 ft');
});

it('names the other filters last, each as above the tabs', () => {
  const filters = ['Runway use: landing, 23', 'Type: A320'];
  expect(scopeText(all, 12, week, filters)).toBe('12 flights; Runway use: landing, 23; Type: A320');
  expect(wholeScopeText(all, 12, week, filters)).toBe(
    '12 flights, the whole recording; Runway use: landing, 23; Type: A320',
  );
});

it('names weekdays and hours after the period', () => {
  const recurring = { days: [5, 6], from: null, to: null, zone: 'UTC' };
  expect(scopeText({ ...all, recurring }, 12, week)).toBe('12 flights, Sat, Sun, all day UTC');
  expect(wholeScopeText({ ...all, recurring }, 12, week)).not.toContain('whole recording');
  expect(wholeScopeText(all, 12, week)).toContain('whole recording');
});

it('names whole days without a time of day', () => {
  const two = { ...all, start: midnight, end: midnight + 2 * 86_400 };
  expect(scopeText(two, 1204, week)).toBe('1,204 flights, 2026-09-18 to 2026-09-19');
  expect(scopeText({ ...all, start: midnight, end: midnight + 86_400 }, 1204, week)).toBe(
    '1,204 flights, 2026-09-18',
  );
});

it('fills in the end that is open', () => {
  expect(scopeText({ ...all, end: midnight + 3600 }, 1204, day)).toBe('1,204 flights, 00:00:30 to 01:00:00');
});

it('writes facts without losing small numbers', () => {
  expect(['Jet', 19895, 12.3456, 0.00012345, 0, NaN].map(factText)).toEqual([
    'Jet',
    '19,895',
    '12.35',
    '0.000123',
    '0',
    'not known',
  ]);
});
