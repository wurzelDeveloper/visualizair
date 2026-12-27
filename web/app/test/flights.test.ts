import { describe, expect, it } from 'vitest';
import { lines, lowEnds, nearest, toCsv, trackSeries, type TrackSeries } from '../src/details/track';
import { rowsOf, sortedIndices } from '../src/flights/order';
import { flightTable } from './table';

describe('sortedIndices', () => {
  const flights = flightTable({
    callsign: ['KLM1', null, 'AFR1', 'KLM1', ''],
    altitude_max_m: Float32Array.of(5, NaN, -1, 9, 5),
  });
  it('sorts text, with missing values last in both directions', () => {
    expect([...sortedIndices(flights, { column: 'callsign', descending: false })]).toEqual([2, 0, 3, 1, 4]);
    expect([...sortedIndices(flights, { column: 'callsign', descending: true })]).toEqual([0, 3, 2, 1, 4]);
  });
  it('sorts numbers the same way', () => {
    expect([...sortedIndices(flights, { column: 'altitude_max_m', descending: false })]).toEqual([
      2, 0, 4, 3, 1,
    ]);
    expect([...sortedIndices(flights, { column: 'altitude_max_m', descending: true })]).toEqual([
      3, 0, 4, 2, 1,
    ]);
  });
});

it('keeps the order while filtering, by mask and by time', () => {
  const order = Int32Array.of(2, 0, 1);
  const all = Uint8Array.of(1, 1, 1);
  expect([...rowsOf(order, Uint8Array.of(1, 0, 1), null)]).toEqual([2, 0]);
  const during = { starts: [0, 10, 20], ends: [9, 19, 29], window: [9, 12] as [number, number] };
  expect([...rowsOf(order, all, during)]).toEqual([0, 1]);
});

describe('trackSeries', () => {
  it('takes implausible altitudes out of the line, keeps them as marks, and interrupts the line at holes', () => {
    const series = trackSeries({
      id: 1,
      length: 4,
      kinds: {},
      columns: {
        timestamp: [10, 20, 30, 40],
        altitude_m: [3048, 30480, null, 6096],
        plausible: [true, true, true, true],
        altitude_plausible: [true, false, null, true],
        gap_before: [false, false, false, true],
      },
    });
    expect([...series.altitude].map((value) => Math.round(value))).toEqual([10000, NaN, NaN, 20000]);
    expect(series.odd).toEqual([{ time: 20, altitude: 100000 }]);
    expect([...series.breaks]).toEqual([0, 0, 0, 1]);
  });
  it('does not trust the speed of an impossible position, but that of a wrong altitude', () => {
    const { speed } = trackSeries({
      id: 1,
      length: 2,
      kinds: {},
      columns: {
        timestamp: [0, 1],
        altitude_m: [100, 100],
        groundspeed_ms: [100, 100],
        plausible: [false, true],
        altitude_plausible: [true, false],
      },
    });
    expect(speed[0]).toBeNaN();
    expect(speed[1]).toBeCloseTo(194.38, 1);
  });
});

describe('lines of the chart', () => {
  const series = (times: number[], breaks: number[]) =>
    ({ times: Float64Array.from(times), breaks: Uint8Array.from(breaks), lineGap: 120 }) as TrackSeries;

  it('stop at a hole in the reception, also if the point after it has no value', () => {
    const values = Float32Array.of(1, 2, NaN, 4, 5);
    expect(lines(series([0, 10, 20, 30, 40], [1, 0, 1, 0, 0]), values)).toEqual([
      [0, 1],
      [3, 4],
    ]);
    expect(lines(series([0, 10, 20, 30, 40], [1, 0, 0, 0, 0]), values)).toEqual([[0, 1, 3, 4]]);
  });

  it('stop where a value is missing for longer than a hole may be', () => {
    const values = Float32Array.of(1, NaN, NaN, 4);
    expect(lines(series([0, 60, 119, 120], [1, 0, 0, 0]), values)).toEqual([[0, 3]]);
    expect(lines(series([0, 60, 120, 121], [1, 0, 0, 0]), values)).toEqual([[0], [3]]);
  });

  it('go on over a point with an impossible position, although that is marked as a break', () => {
    const found = trackSeries({
      id: 1,
      length: 3,
      kinds: {},
      columns: {
        timestamp: [0, 1, 2],
        altitude_m: [100, 100, 100],
        plausible: [true, false, true],
        gap_before: [true, true, false],
      },
    });
    expect(lines(found, found.altitude)).toEqual([[0, 2]]);
  });
});

it('says whether a flight begins and ends low', () => {
  const altitude = Float32Array.of(NaN, 3000, 35000, 12000, NaN);
  expect(lowEnds({ altitude } as TrackSeries, 5000)).toEqual({ start: true, end: false });
  expect(lowEnds({ altitude: Float32Array.of(NaN) } as TrackSeries, 5000)).toEqual({
    start: false,
    end: false,
  });
});

it('finds the nearest point in time', () => {
  const times = Float64Array.of(0, 10, 20);
  expect([-5, 4, 6, 15, 16, 99].map((time) => nearest(times, time))).toEqual([0, 0, 1, 1, 2, 2]);
  expect(nearest(new Float64Array(0), 5)).toBe(-1);
});

it('writes CSV that a spreadsheet reads back', () => {
  const text = toCsv({
    id: 1,
    length: 2,
    kinds: { timestamp: 'time', delivered: 'date' },
    columns: {
      timestamp: [1789689600.16, 1789689601],
      altitude_m: [Math.fround(1234.56), null],
      callsign: ['A "quoted", one', null],
      plausible: [true, false],
      delivered: [1789689600, null],
    },
  });
  expect(text).toBe(
    'timestamp,altitude_m,callsign,plausible,delivered\n' +
      '2026-09-18T00:00:00.160Z,1234.56,"A ""quoted"", one",true,2026-09-18\n' +
      '2026-09-18T00:00:01.000Z,,,false,\n',
  );
});
