import type { FlightDetail } from '@visualizair/sdk';
import { FT, FT_MIN, KT } from '../format';
import { isoDate } from '../time';

/** The points of one flight in the units of the page, ready to be drawn over time. */
export interface TrackSeries {
  times: Float64Array;
  /** NaN where unknown or implausible. */
  altitude: Float32Array;
  speed: Float32Array;
  verticalRate: Float32Array;
  /** 1: reception was interrupted before this point, so no line leads to it. */
  breaks: Uint8Array;
  /** Points with an implausible position or altitude. `altitude` is what the source said. */
  odd: { time: number; altitude: number }[];
  /** Seconds. A value that is missing for longer leaves a hole in the line, as a hole in the reception does. */
  lineGap: number;
}

export function trackSeries(detail: FlightDetail, lineGap = 120): TrackSeries {
  const { length, columns } = detail;
  const read = (name: string, factor: number) =>
    Float32Array.from({ length }, (_, i) => {
      const value = columns[name]?.[i];
      return typeof value === 'number' ? value * factor : NaN;
    });
  const series: TrackSeries = {
    times: Float64Array.from({ length }, (_, i) => Number(columns['timestamp']?.[i])),
    altitude: read('altitude_m', 1 / FT),
    speed: read('groundspeed_ms', 1 / KT),
    verticalRate: read('vertical_rate_ms', 1 / FT_MIN),
    breaks: Uint8Array.from({ length }, (_, i) => (columns['gap_before']?.[i] === true ? 1 : 0)),
    odd: [],
    lineGap,
  };
  for (let i = 0; i < length; i++) {
    const wrongPosition = columns['plausible']?.[i] === false;
    if (!wrongPosition && columns['altitude_plausible']?.[i] !== false) continue;
    series.odd.push({ time: series.times[i]!, altitude: series.altitude[i]! });
    series.altitude[i] = NaN;
    // The position decides whether the row can be trusted; a wrong altitude says nothing about the speed. Rows with a
    // wrong position are also marked as breaks, although the next right one may follow without any.
    if (wrongPosition) {
      series.speed[i] = NaN;
      series.breaks[i] = 0;
    }
  }
  return series;
}

/** The indices of the known values, one list for each line without a hole. */
export function lines({ times, breaks, lineGap }: TrackSeries, values: Float32Array): number[][] {
  const found: number[][] = [];
  let line: number[] = [];
  let broken = true;
  for (let i = 0; i < values.length; i++) {
    // The point after a break may be without value. The break still separates its neighbours.
    if (breaks[i] === 1) broken = true;
    if (values[i] !== values[i]) continue;
    if (broken || times[i]! - times[line.at(-1)!]! > lineGap) found.push((line = []));
    line.push(i);
    broken = false;
  }
  return found;
}

/** Whether the first and the last known altitude are below a height in feet. */
export function lowEnds({ altitude }: TrackSeries, below: number): { start: boolean; end: boolean } {
  const known = (value: number) => value === value;
  const first = altitude.find(known) ?? NaN;
  const last = altitude.findLast(known) ?? NaN;
  return { start: first < below, end: last < below };
}

/** The point nearest in time, -1 without points. `times` is sorted. */
export function nearest(times: Float64Array, time: number): number {
  let low = 0;
  let high = times.length - 1;
  if (high < 0) return -1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (times[middle]! < time) low = middle + 1;
    else high = middle;
  }
  return low > 0 && time - times[low - 1]! <= times[low]! - time ? low - 1 : low;
}

/** All columns of a flight as CSV, moments as ISO 8601. */
export function toCsv(detail: FlightDetail): string {
  const names = Object.keys(detail.columns);
  const lines = [names.map(quote).join(',')];
  for (let i = 0; i < detail.length; i++) {
    lines.push(
      names
        .map((name) => {
          const value = detail.columns[name]![i];
          if (value === null || value === undefined || Number.isNaN(value)) return '';
          const kind = detail.kinds[name];
          if (kind === 'date') return isoDate(Number(value));
          if (kind) return new Date(Number(value) * 1000).toISOString();
          if (typeof value === 'number') return shortest(value);
          return quote(String(value));
        })
        .join(','),
    );
  }
  return `${lines.join('\n')}\n`;
}

/** 1234.56 instead of 1234.56005859375: most values are 32-bit numbers, and further digits say nothing. */
function shortest(value: number): string {
  if (Math.fround(value) === value)
    for (let digits = 6; digits < 9; digits++) {
      const text = Number(value.toPrecision(digits));
      if (Math.fround(text) === value) return String(text);
    }
  return String(value);
}

const quote = (text: string) => (/[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text);
