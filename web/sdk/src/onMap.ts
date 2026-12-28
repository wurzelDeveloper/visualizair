import { FIRST, LAST, MISSING_ALTITUDE, spansIn } from '@visualizair/tracks';
import type { ChunkInfo, FlightTable, Range, TrackChunk } from './types.ts';

export interface MapContent {
  flights: FlightTable;
  infos: readonly ChunkInfo[];
  /** What is loaded. For other flights the table alone decides, until their chunk arrives. */
  chunks: readonly TrackChunk[];
  /** The colours of the flights; alpha 0 hides one. */
  colors: Uint8Array;
  timeWindow: readonly [number, number];
  /** The spans that count, as start, end, start, end, ...; null: all. */
  periods: Float64Array | null;
  altitude: Range;
}

/**
 * Which flights, by index, have a line, or a point, inside time window, recurring times and altitude band. The flight
 * table would count too many: a flight can be in the window only with a hole in its reception, or be in the band only at
 * another time.
 */
export function flightsOnMap({
  flights,
  infos,
  chunks,
  colors,
  timeWindow,
  periods,
  altitude,
}: MapContent): Uint8Array {
  const starts = flights.column('start') as Float64Array;
  const ends = flights.column('end') as Float64Array;
  const [from, to] = timeWindow;
  const limited = altitude[0] !== null || altitude[1] !== null;
  const shown = new Uint8Array(flights.length);
  for (const info of infos) {
    // Nothing of a chunk is looked at whose flights are all at another time, or all entirely in the window.
    if (info.start > to || info.end < from) continue;
    const spans = spansIn(timeWindow, periods, info.start, info.end);
    if (spans.length === 0) continue;
    const chunk = chunks.find(({ key }) => key === info.key);
    for (let i = info.firstFlight; i < info.endFlight; i++) {
      if (colors[4 * i + 3] === 0 || starts[i]! > to || ends[i]! < from) continue;
      for (const span of spans) {
        if (starts[i]! > span[1] || ends[i]! < span[0]) continue;
        const whole = starts[i]! >= span[0] && ends[i]! <= span[1];
        if ((whole && !limited) || !chunk || isDrawn(chunk, i, span, altitude)) {
          shown[i] = 1;
          break;
        }
      }
    }
  }
  return shown;
}

/** Whether a part of the flight lies in window and band. */
function isDrawn(
  { meta, time, altitude: heights, epoch }: TrackChunk,
  flight: number,
  [from, to]: readonly [number, number],
  [min, max]: Range,
): boolean {
  const begin = from - epoch;
  const end = to - epoch;
  const low = min ?? -Infinity;
  const high = max ?? Infinity;
  const limited = min !== null || max !== null;
  // The first row at or after the beginning of the window; the line to it may begin before.
  let row = firstRow(meta, time, flight, begin);
  if (row > 0 && meta[row - 1]! >>> 2 === flight) row -= 1;
  for (; row < meta.length && meta[row]! >>> 2 === flight && time[row]! <= end; row++) {
    const flags = meta[row]!;
    const height = heights[row]!;
    if (time[row]! >= begin && (flags & FIRST) !== 0 && (flags & LAST) !== 0) {
      if (!limited || (height !== MISSING_ALTITUDE && height >= low && height <= high)) return true;
      continue;
    }
    if ((flags & LAST) !== 0 || time[row + 1]! < begin) continue;
    if (!limited) return true;
    const next = heights[row + 1]!;
    if (height === MISSING_ALTITUDE || next === MISSING_ALTITUDE) continue;
    const length = time[row + 1]! - time[row]!;
    const at = (moment: number): number =>
      length > 0 ? height + ((next - height) * (moment - time[row]!)) / length : height;
    const a = at(Math.max(begin, time[row]!));
    const b = at(Math.min(end, time[row + 1]!));
    if (Math.max(a, b) >= low && Math.min(a, b) <= high) return true;
  }
  return false;
}

/** The first row of a flight at or after a time, or the row after its last one. Rows are sorted by flight and time. */
function firstRow(meta: Uint32Array, time: Float32Array, flight: number, moment: number): number {
  let low = 0;
  let high = meta.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    const other = meta[middle]! >>> 2;
    if (other < flight || (other === flight && time[middle]! < moment)) low = middle + 1;
    else high = middle;
  }
  return low;
}
