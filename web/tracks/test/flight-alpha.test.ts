import { expect, test } from 'vitest';
import { fainterAlpha, flightAlpha, ownColorAlpha } from '../src/flight-alpha.ts';

test('the alpha of a flight holds its opacity and two switches', () => {
  expect([flightAlpha(1, false), flightAlpha(1, true), flightAlpha(1, true, true)]).toEqual([63, 191, 255]);
  expect(flightAlpha(0.25, false)).toBe(32);
});

test('only 0 hides, and faint opacities stay apart', () => {
  expect([flightAlpha(0, true, true), flightAlpha(NaN, true)]).toEqual([0, 0]);
  expect(flightAlpha(0.0001, false)).toBe(1);
  const faint = [0.03, 0.04, 0.05, 0.06].map((opacity) => flightAlpha(opacity, false));
  expect(new Set(faint).size).toBe(4);
});

test('a finished byte can get a colour of its own or become fainter', () => {
  expect(ownColorAlpha(flightAlpha(0.3, false, true))).toBe(flightAlpha(0.3, true, true));
  expect(fainterAlpha(flightAlpha(1, true), 0.25)).toBe(flightAlpha(0.25, true));
  expect(fainterAlpha(flightAlpha(0.0001, false, true), 0.1)).toBe(flightAlpha(0.0001, false, true));
  expect([ownColorAlpha(0), fainterAlpha(0, 0.5)]).toEqual([0, 0]);
});
