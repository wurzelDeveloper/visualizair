import { describe, expect, it } from 'vitest';
import { flightBits, hasScope, Scopes } from '../../src/plugin/scope.ts';
import { visibleFlights } from '../../src/filter.ts';
import { initialState } from '../../src/state.ts';
import type { OpenDataset, ViewerState } from '../../src/types.ts';
import { flightsOf } from '../table.ts';
import { resultInfo } from './results.ts';

const flights = flightsOf({
  callsign: ['A', 'B', 'C', 'D'],
  altitude_min_m: [0, 0, 0, 0],
  altitude_max_m: [9000, 9000, 9000, 9000],
});
const opened = (state: ViewerState, searching = false): OpenDataset => {
  const visible = visibleFlights(flights, state.filter, null, state.altitude);
  return {
    detail: { id: 'day', version: 'v1', start: 1000, end: 2000 },
    ...{ flights, visible, visibleCount: visible.reduce((a, b) => a + b, 0), areaIds: null, searching },
  } as unknown as OpenDataset;
};
const state = (patch: Partial<ViewerState> = {}): ViewerState => ({
  ...initialState(),
  dataset: 'day',
  timeWindow: [1000, 2000],
  ...patch,
});
const of = (patch: Partial<ViewerState>, analysis: string | null = null) =>
  new Scopes().of(analysis, opened(state(patch)), state(patch));

describe('flightBits', () => {
  it('has the first flight in the lowest bit of the first byte', () => {
    const bytes = (flags: number[]) =>
      [...atob(flightBits(Uint8Array.from(flags))!)].map((c) => c.charCodeAt(0));
    expect(bytes([1, 0, 0, 0, 0, 0, 0, 0, 0, 1])).toEqual([1, 2]);
    expect(bytes([0, 1, 1])).toEqual([6]);
    expect(flightBits(Uint8Array.of(1, 1, 1))).toBeNull();
    expect(flightBits(new Uint8Array(0))).toBeNull();
  });

  it('works for a year of a large airport', () => {
    const visible = new Uint8Array(500_000).fill(1);
    visible[499_999] = 0;
    const text = atob(flightBits(visible)!);
    expect(text).toHaveLength(62_500);
    expect(text.charCodeAt(62_499)).toBe(127);
  });
});

describe('the scope of an analysis', () => {
  const everything = { start: null, end: null, altitudeMin: null, altitudeMax: null, flightBits: null };

  it('is everything without filters', () => {
    expect(of({})).toEqual(everything);
    expect(new Scopes().page(null, opened(state()), state())).toMatchObject({ flights: 4, everything: true });
  });

  it('has the time window, in playback the one from before', () => {
    expect(of({ timeWindow: [1200, 2000] })).toEqual({ ...everything, start: 1200 });
    const playback = { speed: 60, trail: 60, window: [1000, 1500] as [number, number] };
    expect(of({ timeWindow: [1300, 1360], playback })).toEqual({ ...everything, end: 1500 });
  });

  it('has the altitude band and the flights', () => {
    const filter = { ...initialState().filter, text: 'b' };
    expect(of({ filter, altitude: [null, 3000] })).toMatchObject({ altitudeMax: 3000, flightBits: 'Ag==' });
  });

  it('waits for the flights in an area', () => {
    expect(new Scopes().of(null, opened(state(), true), state())).toBeNull();
  });

  it('does not count the choice in its own table, or the table would shrink to the chosen row', () => {
    const chosen = { ids: [2], label: 'Arrivals EDDF', version: 'v1', from: 'airports.movements' };
    const filter = { ...initialState().filter, flights: chosen };
    expect(of({ filter }, 'airports.movements')!.flightBits).toBeNull();
    expect(of({ filter }, 'density.map')!.flightBits).toBe('Ag==');
  });

  it('is compared with that of a result from a notebook', () => {
    const page = new Scopes().page(null, opened(state()), state());
    const info = resultInfo('r', []);
    expect(hasScope(info, page, 'v1', 4)).toBe(true);
    expect(hasScope(info, page, 'v2', 4)).toBe(false);
    expect(hasScope(info, { ...page, start: 1 }, 'v1', 4)).toBe(false);
    // Two of four flights here and there need not be the same two.
    const some = { ...info, scope: { ...info.scope, flights: 2 } };
    expect(hasScope(some, { ...page, flights: 2 }, 'v1', 4)).toBe(false);
  });
});
