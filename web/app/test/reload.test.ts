import { expect, it } from 'vitest';
import { AIRSPACE, placeInAddress } from '../src/reload';

it('reads the recording from the address, and nothing from a damaged one', () => {
  expect(placeInAddress('#germany%20day')).toBe('germany day');
  expect(placeInAddress('#%E0%A4%A')).toBeNull();
  expect(placeInAddress('')).toBeNull();
});

it('has a name for the airspaces alone that no recording can have', () => {
  expect(placeInAddress(`#${encodeURIComponent(AIRSPACE)}`)).toBe(AIRSPACE);
  // The server makes ids of these alone.
  expect(AIRSPACE).not.toMatch(/^[A-Za-z0-9_.-]+$/);
});
