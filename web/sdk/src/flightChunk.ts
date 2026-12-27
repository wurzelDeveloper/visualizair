import { FIRST, LAST, MISSING_ALTITUDE, MISSING_RATE } from '@visualizair/tracks';
import type { FlightDetail, TrackChunk } from './types.ts';

const LARGEST_RATE = 32767;

/** The rows of one flight in a loaded chunk, without copying them; null if it has none there. */
export function rowsOfFlight(chunk: TrackChunk, flight: number): TrackChunk | null {
  const start = firstRow(chunk.meta, flight);
  const end = firstRow(chunk.meta, flight + 1);
  if (start === end) return null;
  return {
    ...chunk,
    key: `${chunk.key}#${flight}`,
    length: end - start,
    timeMin: chunk.time[start]!,
    timeMax: chunk.time[end - 1]!,
    position: chunk.position.subarray(2 * start, 2 * end),
    altitude: chunk.altitude.subarray(start, end),
    time: chunk.time.subarray(start, end),
    rates: chunk.rates.subarray(2 * start, 2 * end),
    meta: chunk.meta.subarray(start, end),
  };
}

/** First row with this flight index or a higher one. Rows are sorted by it. */
function firstRow(meta: Uint32Array, flight: number): number {
  let low = 0;
  let high = meta.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (meta[middle]! >>> 2 < flight) low = middle + 1;
    else high = middle;
  }
  return low;
}

/** The drawable points of a flight, prepared like the chunks of the server. Null if it has none. */
export function chunkOfDetail(detail: FlightDetail, flight: number): TrackChunk | null {
  const column = (name: string) => detail.columns[name] as ArrayLike<number | boolean | null> | undefined;
  const plausible = column('plausible');
  const rows = Array.from({ length: detail.length }, (_, i) => i).filter((i) => plausible?.[i] !== false);
  if (rows.length === 0) return null;
  const timestamp = column('timestamp') as ArrayLike<number>;
  const longitude = column('longitude') as ArrayLike<number>;
  const latitude = column('latitude') as ArrayLike<number>;
  const altitude = column('altitude_m');
  const altitudePlausible = column('altitude_plausible');
  const gapBefore = column('gap_before');
  const rate = (name: string, row: number, steps: number): number => {
    const value = column(name)?.[row];
    if (typeof value !== 'number') return MISSING_RATE;
    return Math.max(-LARGEST_RATE, Math.min(LARGEST_RATE, Math.round(value * steps)));
  };
  const length = rows.length;
  const epoch = Math.floor(timestamp[rows[0]!]!);
  const chunk: TrackChunk = {
    key: `flight/${detail.id}`,
    level: 'raw',
    length,
    epoch,
    timeMin: timestamp[rows[0]!]! - epoch,
    timeMax: timestamp[rows[length - 1]!]! - epoch,
    position: new Float32Array(2 * length),
    altitude: new Float32Array(length),
    time: new Float32Array(length),
    rates: new Int16Array(2 * length),
    meta: new Uint32Array(length),
  };
  rows.forEach((row, i) => {
    chunk.position[2 * i] = longitude[row]!;
    chunk.position[2 * i + 1] = latitude[row]!;
    const height = altitudePlausible?.[row] === false ? null : altitude?.[row];
    chunk.altitude[i] = typeof height === 'number' ? height : MISSING_ALTITUDE;
    chunk.time[i] = timestamp[row]! - epoch;
    chunk.rates[2 * i] = rate('groundspeed_ms', row, 10);
    chunk.rates[2 * i + 1] = rate('vertical_rate_ms', row, 100);
    const first = i === 0 || gapBefore?.[row] === true;
    const last = i === length - 1 || gapBefore?.[rows[i + 1]!] === true;
    chunk.meta[i] = (flight << 2) | (first ? FIRST : 0) | (last ? LAST : 0);
  });
  return chunk;
}
