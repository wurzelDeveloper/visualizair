import { FIRST, LAST, MISSING_ALTITUDE } from '@visualizair/tracks';
import { describe, expect, it } from 'vitest';
import { flightsOnMap } from '../src/onMap.ts';
import type { ChunkInfo, Range, TrackChunk } from '../src/types.ts';
import { flightsOf } from './table.ts';

/** Points of a flight as [seconds, metres]; null ends a stretch, as a hole in the reception does. */
type Points = ([time: number, altitude: number | null] | null)[];

const EPOCH = 1000;

function content(flights: Points[], hidden: number[] = []) {
  const rows = flights.flatMap((points, flight) =>
    points.flatMap((point, i) => {
      if (!point) return [];
      const flags = (points[i - 1] ? 0 : FIRST) | (points[i + 1] ? 0 : LAST);
      return [{ time: point[0], altitude: point[1] ?? MISSING_ALTITUDE, meta: (flight << 2) | flags }];
    }),
  );
  const times = flights.map((points) => points.flatMap((point) => (point ? [EPOCH + point[0]] : [])));
  const chunk = {
    key: 'a',
    epoch: EPOCH,
    length: rows.length,
    time: Float32Array.from(rows, (row) => row.time),
    altitude: Float32Array.from(rows, (row) => row.altitude),
    meta: Uint32Array.from(rows, (row) => row.meta),
  } as TrackChunk;
  const info = { key: 'a', start: EPOCH, end: EPOCH + 1000, firstFlight: 0, endFlight: flights.length };
  const colors = new Uint8Array(4 * flights.length).fill(255);
  for (const flight of hidden) colors[4 * flight + 3] = 0;
  const flightTable = flightsOf({ start: times.map((all) => all[0]!), end: times.map((all) => all.at(-1)!) });
  return (
    window: [number, number],
    altitude: Range = [null, null],
    chunks = [chunk],
    periods: number[] | null = null,
  ) => {
    const shown = flightsOnMap({
      flights: flightTable,
      infos: [info as ChunkInfo],
      chunks,
      colors,
      timeWindow: [EPOCH + window[0], EPOCH + window[1]],
      periods: periods && Float64Array.from(periods, (time) => EPOCH + time),
      altitude,
    });
    expect(shown).toHaveLength(flights.length);
    return shown.reduce((sum, flag) => sum + flag, 0);
  };
}

describe('flightsOnMap', () => {
  it('counts flights that overlap the window and are not hidden', () => {
    const line: Points = [
      [100, 0],
      [200, 0],
    ];
    const count = content([line, line, line], [1]);
    expect(count([0, 1000])).toBe(2);
    expect(count([120, 130])).toBe(2); // between two points
    expect(count([200, 300])).toBe(2);
    expect(count([201, 300])).toBe(0);
    expect(count([0, 99])).toBe(0);
  });

  it('leaves out a flight that has only a hole in the window', () => {
    const count = content([[[100, 0], [200, 0], null, [500, 0], [600, 0]]]);
    expect(count([300, 400])).toBe(0);
    expect(count([150, 400])).toBe(1);
    expect(count([300, 550])).toBe(1);
  });

  it('looks at the altitude inside the window, also between two points', () => {
    const count = content([
      [
        [0, 0],
        [100, 1000],
        [200, 1000],
      ],
    ]);
    expect(count([0, 200], [400, 600])).toBe(1);
    expect(count([0, 30], [400, 600])).toBe(0);
    expect(count([45, 46], [400, 600])).toBe(1);
    expect(count([100, 200], [null, 900])).toBe(0);
  });

  it('has no place in a band for points without altitude', () => {
    const count = content([
      [
        [0, null],
        [100, null],
      ],
    ]);
    expect(count([0, 100])).toBe(1);
    expect(count([0, 100], [0, null])).toBe(0);
  });

  it('counts single points', () => {
    const count = content([[[50, 700]], [[60, 100]]]);
    expect(count([40, 55])).toBe(1);
    expect(count([0, 100], [500, null])).toBe(1);
  });

  it('believes the flight table until the points are there', () => {
    const count = content([[[100, 0], null, [600, 0]]]);
    expect(count([300, 400], [null, null], [])).toBe(1);
    expect(count([700, 800], [null, null], [])).toBe(0);
  });

  it('counts only what is at the recurring times, whose end does not belong to them', () => {
    const count = content([
      [
        [100, 0],
        [200, 0],
      ],
      [[300, 0]],
      [
        [300, 0],
        [400, 0],
      ],
    ]);
    const at = (...periods: number[]) => count([0, 1000], [null, null], undefined, periods);
    expect(at(0, 1000)).toBe(3);
    expect(at(120, 130)).toBe(1); // between two points
    expect(at(200, 300)).toBe(1); // the last point of the first flight; the others begin when it is over
    expect(at(0, 100, 201, 300)).toBe(0);
    expect(at(0, 50, 300, 301, 500, 600)).toBe(2);
    expect(at()).toBe(0);
    // Together with the time window.
    expect(count([350, 1000], [null, null], undefined, [120, 130, 300, 340])).toBe(0);
    expect(count([350, 1000], [null, null], undefined, [120, 130, 300, 360])).toBe(1);
  });

  it('looks for the altitude at the recurring times only', () => {
    const count = content([
      [
        [0, 0],
        [100, 1000],
      ],
    ]);
    const at = (...periods: number[]) => count([0, 1000], [450, 550], undefined, periods);
    expect(at(0, 44, 56, 100)).toBe(0);
    expect(at(0, 44, 50, 51, 56, 100)).toBe(1);
  });

  it('believes the flight table as long as the chunk is not there', () => {
    const count = content([
      [
        [100, 0],
        [200, 0],
      ],
    ]);
    expect(count([0, 1000], [null, null], [], [150, 160])).toBe(1);
    expect(count([0, 1000], [null, null], [], [250, 260])).toBe(0);
  });
});
