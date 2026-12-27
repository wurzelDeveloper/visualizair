import type { ChunkInfo, Level } from '../src/types.ts';

export const HOUR = 3600;
export const DAY = 24 * HOUR;

/**
 * Chunks of `length` seconds from time 0 on. `total` is the number of points of all of them together; `shape` says how
 * they spread. Flights last up to `longest` seconds, so the chunks overlap.
 */
export function chunksOf(
  count: number,
  length: number,
  total: Record<Level, number>,
  longest = 2 * HOUR,
  shape: (i: number) => number = () => 1,
): ChunkInfo[] {
  const sum = Array.from({ length: count }, (_, i) => shape(i)).reduce((a, b) => a + b, 0);
  return Array.from({ length: count }, (_, i) => {
    const part = shape(i) / sum;
    return {
      key: `${Math.floor((i * length) / DAY)}/${length === DAY ? 'all' : (i * length) / HOUR}`,
      epoch: i * length,
      start: i * length,
      end: Math.min((i + 1) * length + longest, count * length),
      firstFlight: i * 100,
      endFlight: (i + 1) * 100,
      points: {
        '30s': Math.round(total['30s'] * part),
        '5s': Math.round(total['5s'] * part),
        raw: Math.round(total.raw * part),
      },
    };
  });
}

const M = 1e6;
/** Traffic by day: little at night, two peaks. */
const byHour = (i: number): number => 0.15 + Math.max(0, Math.sin(((i - 4) / 18) * Math.PI));

/** The 1 Hz day over Germany. */
export const denseDay = chunksOf(
  24,
  HOUR,
  { raw: 40.1 * M, '5s': 8.05 * M, '30s': 1.5 * M },
  2 * HOUR,
  byHour,
);
/** The real day over Germany. */
export const lightDay = chunksOf(24, HOUR, { raw: 6 * M, '5s': 4.18 * M, '30s': 1.84 * M }, 2 * HOUR, byHour);
/** A year around Hamburg. */
export const airportYear = chunksOf(366, DAY, { raw: 76.7 * M, '5s': 17 * M, '30s': 4.5 * M }, 2 * HOUR);
/** A month of days like the real one: too much even at 30 s. */
export const countryMonth = chunksOf(30, DAY, { raw: 180 * M, '5s': 125 * M, '30s': 55 * M }, 2 * HOUR);
