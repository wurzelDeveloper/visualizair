import { FIRST, LAST, MISSING_ALTITUDE, MISSING_RATE, type TrackChunk } from '../src/chunk.ts';

/** Midnight of a day: 32 bits are too few for seconds since then, as in real data. */
export const EPOCH = 1789689600;

export interface Point {
  lon: number;
  lat: number;
  /** Seconds since `EPOCH`. */
  time: number;
  altitude?: number;
  /** Metres per second. */
  speed?: number;
  rate?: number;
}

/** A chunk of stretches without holes. A flight with several stretches has holes between them. */
export function chunkOf(stretches: { flight: number; points: Point[] }[], epoch = EPOCH): TrackChunk {
  const rows = stretches.flatMap(({ flight, points }) =>
    points.map((point, i) => ({
      ...point,
      meta: (flight << 2) | (i === 0 ? FIRST : 0) | (i === points.length - 1 ? LAST : 0),
    })),
  );
  const time = Float32Array.from(rows, (row) => row.time + EPOCH - epoch);
  return {
    key: `chunk-${epoch}`,
    level: 'raw',
    length: rows.length,
    epoch,
    timeMin: Math.min(...time),
    timeMax: Math.max(...time),
    position: Float32Array.from(rows.flatMap((row) => [row.lon, row.lat])),
    altitude: Float32Array.from(rows, (row) => row.altitude ?? MISSING_ALTITUDE),
    time,
    rates: Int16Array.from(
      rows.flatMap(({ speed, rate }) => [
        speed === undefined ? MISSING_RATE : Math.round(speed * 10),
        rate === undefined ? MISSING_RATE : Math.round(rate * 100),
      ]),
    ),
    meta: Uint32Array.from(rows, (row) => row.meta),
  };
}
