import { FIRST, LAST, MISSING_ALTITUDE, MISSING_RATE } from '@visualizair/tracks';
import { expect, it } from 'vitest';
import { chunkOfDetail, rowsOfFlight } from '../src/flightChunk.ts';
import type { TrackChunk } from '../src/types.ts';

it('finds the rows of one flight without copying them', () => {
  const flights = [4, 4, 4, 7, 9, 9];
  const length = flights.length;
  const chunk: TrackChunk = {
    key: 'k',
    level: 'raw',
    length,
    epoch: 100,
    timeMin: 0,
    timeMax: 5,
    position: Float32Array.from({ length: 2 * length }, (_, i) => i),
    altitude: Float32Array.from({ length }, (_, i) => 10 * i),
    time: Float32Array.of(0, 1, 2, 0, 3, 5),
    rates: Int16Array.from({ length: 2 * length }, (_, i) => i),
    meta: Uint32Array.from(flights, (flight) => flight << 2),
  };
  const rows = rowsOfFlight(chunk, 9)!;
  expect(rows).toMatchObject({ length: 2, epoch: 100, timeMin: 3, timeMax: 5 });
  expect([...rows.position]).toEqual([8, 9, 10, 11]);
  expect([...rows.altitude]).toEqual([40, 50]);
  expect(rows.position.buffer).toBe(chunk.position.buffer);
  expect(rowsOfFlight(chunk, 4)!.length).toBe(3);
  expect(rowsOfFlight(chunk, 7)!.length).toBe(1);
  for (const absent of [0, 5, 8, 10]) expect(rowsOfFlight(chunk, absent)).toBeNull();
});

it('prepares a flight like the server does: no implausible rows, holes and missing values marked', () => {
  const chunk = chunkOfDetail(
    {
      id: 77,
      length: 6,
      kinds: {},
      columns: {
        timestamp: [1000.5, 1001, 1002, 1003, 1050, 1051],
        longitude: [10, 10.1, 99, 10.3, 10.4, 10.5],
        latitude: [50, 50.1, 0, 50.3, 50.4, 50.5],
        altitude_m: [100, 200, 300, null, 40000, 600],
        altitude_plausible: [true, true, true, true, false, true],
        plausible: [true, true, false, true, true, true],
        gap_before: [false, false, true, false, true, false],
        groundspeed_ms: [100.04, null, 1, 1, 99999, 1],
        vertical_rate_ms: [-1.234, null, 1, 1, -99999, 1],
      },
    },
    5,
  )!;
  expect(chunk).toMatchObject({ length: 5, epoch: 1000, timeMin: 0.5, timeMax: 51, level: 'raw' });
  expect([...chunk.time]).toEqual([0.5, 1, 3, 50, 51]);
  expect([...chunk.altitude]).toEqual([100, 200, MISSING_ALTITUDE, MISSING_ALTITUDE, 600]);
  expect([...chunk.rates].slice(0, 8)).toEqual([
    1000,
    -123,
    MISSING_RATE,
    MISSING_RATE,
    10,
    100,
    32767,
    -32767,
  ]);
  expect([...chunk.meta].map((meta) => meta >>> 2)).toEqual([5, 5, 5, 5, 5]);
  expect([...chunk.meta].map((meta) => meta & 3)).toEqual([FIRST, 0, LAST, FIRST, LAST]);
});

it('gives nothing for a flight without a plausible point', () => {
  expect(
    chunkOfDetail({ id: 1, length: 1, kinds: {}, columns: { timestamp: [1], plausible: [false] } }, 0),
  ).toBeNull();
});
