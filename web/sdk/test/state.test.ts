import { describe, expect, it } from 'vitest';
import {
  type Box,
  boxAround,
  cameraFor,
  datasetDefaults,
  initialState,
  isInSight,
  isSameFlight,
  leavesOut,
} from '../src/state.ts';
import type { ViewerState } from '../src/types.ts';
import { flightsOf } from './table.ts';

it('knows a flight again after other files have come, and not another one with its number', () => {
  const files = (callsign: string[], start: number[]) =>
    flightsOf({ flight_id: [1, 2], icao24: ['3c0001', '3c0002'], callsign, start, end: [50, 60] });
  const before = files(['ACR1', 'LOW2'], [10, 20]);
  const now = files(['ACR1', 'LOW2'], [10, 30]);
  expect([1, 2].map((id) => isSameFlight(id, before, now))).toEqual([true, false]);
  expect(isSameFlight(1, before, files(['HOP3', 'LOW2'], [10, 20]))).toBe(false);
});

describe('a box around others', () => {
  it('is the smallest one, also across 180 degrees', () => {
    const germany: Box = [5.5, 47, 15.5, 55];
    const fiji: Box = [177, -20, -178, -12];
    const alaska: Box = [-170, 52, -130, 71];
    expect(boxAround([])).toBeNull();
    for (const box of [germany, fiji, alaska, [-180, -10, -170, 0], [170, 0, 180, 5]] as Box[])
      expect(boxAround([box])).toEqual(box);
    expect(boxAround([germany, [-5, 42, 9.5, 51]])).toEqual([-5, 42, 15.5, 55]);
    expect(boxAround([alaska, fiji])).toEqual([177, -20, -130, 71]);
    // One inside another does not hide how far that goes.
    expect(
      boxAround([
        [0, 0, 50, 10],
        [10, 0, 20, 10],
        [60, 0, 61, 1],
      ]),
    ).toEqual([0, 0, 61, 10]);
    expect(boxAround([[-180, -60, 180, 60], germany])).toEqual([-180, -60, 180, 60]);
    expect(
      boxAround([
        [-180, 0, 0, 1],
        [0, 0, 180, 1],
      ]),
    ).toEqual([-180, 0, 180, 1]);
  });

  it('is shown whole by the camera', () => {
    const camera = cameraFor(
      boxAround([
        [177, -20, 180, -12],
        [-180, -20, -178, -12],
      ]),
      800,
      600,
    );
    expect(camera.longitude).toBeCloseTo(179.5);
    expect(camera.zoom).toBeGreaterThan(5);
  });
});

describe('isInSight', () => {
  const view: Box = [5, 45, 15, 55];

  it('finds what lies in the view in any turn of the world', () => {
    expect(isInSight([14, 54, 20, 60], view, 6)).toBe(true);
    expect(isInSight([16, 46, 20, 50], view, 6)).toBe(false);
    expect(isInSight([6, 56, 10, 60], view, 6)).toBe(false);
    expect(isInSight([-100, 0, 100, 80], view, 6)).toBe(true);
    const fiji: Box = [177, -20, -178, -12];
    expect(isInSight(fiji, [-183, -30, -175, 0], 6)).toBe(true);
    expect(isInSight(fiji, [178, -30, 186, 0], 6)).toBe(true);
    expect(isInSight(fiji, [-177, -30, -170, 0], 6)).toBe(false);
  });

  it('does not count what is too small to be found', () => {
    expect(isInSight([6, 49.5, 6.5, 50.2], view, 9)).toBe(true);
    expect(isInSight([6, 49.5, 6.5, 50.2], view, 4)).toBe(false);
  });
});

describe('leavesOut', () => {
  const day = { start: 100, end: 200 };
  const whole: ViewerState = {
    ...initialState(),
    ...datasetDefaults(day, initialState().camera),
  };

  it('is false for the whole recording, wherever the map is and whatever is chosen', () => {
    const camera = { ...whole.camera, zoom: 9 };
    expect(leavesOut({ ...whole, camera, selection: [5], theme: 'dark' }, day)).toBe(false);
    const playback = { ...whole.playback, window: [100, 200] as [number, number] };
    expect(leavesOut({ ...whole, playback, timeWindow: [120, 130], cursor: 130 }, day)).toBe(false);
  });

  it('is true for each thing that hides flights', () => {
    const changes: Partial<ViewerState>[] = [
      { timeWindow: [100, 199] },
      { playback: { ...whole.playback, window: [110, 200] } },
      { recurring: { days: [1], from: null, to: null, zone: 'UTC' } },
      { altitude: [null, 3000] },
      { filter: { ...whole.filter, text: 'dlh' } },
      { showTracks: false },
    ];
    for (const change of changes) expect(leavesOut({ ...whole, ...change }, day)).toBe(true);
  });
});
