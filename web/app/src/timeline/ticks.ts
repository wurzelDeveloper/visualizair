import { clock, DAY, dayName, HOUR, MINUTE, MONTHS, startOfDay } from '../time';

/** Interval lengths of the histogram. They divide a day, so that every day looks the same. */
const INTERVALS = [
  ...[1, 2, 5, 10, 15, 30],
  ...[1, 2, 5, 10, 15, 30].map((n) => n * MINUTE),
  ...[1, 2].map((n) => n * HOUR),
  ...[1, 7].map((n) => n * DAY),
];

/**
 * The shortest interval that is at least `minimum` seconds. Nothing between two hours and a day: such intervals
 * would show the change of day and night as a jagged pattern that is not in the data.
 */
export const histogramInterval = (minimum: number) => INTERVALS.find((n) => n >= minimum) ?? 7 * DAY;

export interface Tick {
  time: number;
  label: string;
  /** The beginning of a longer unit: a day among hours, a year among months. */
  major: boolean;
}

const STEPS = [
  ...[1, 5, 10, 15, 30],
  ...[1, 2, 5, 10, 15, 30].map((n) => n * MINUTE),
  ...[1, 2, 3, 6, 12].map((n) => n * HOUR),
];

/** Round moments between `from` and `to`, at most about `most` of them. */
export function timeTicks(from: number, to: number, most: number): Tick[] {
  const wanted = (to - from) / Math.max(1, most);
  const step = STEPS.find((n) => n >= wanted);
  if (step !== undefined) return clockTicks(from, to, step);
  if (wanted <= 10 * DAY) return dayTicks(from, to, wanted);
  return monthTicks(from, to, wanted);
}

function clockTicks(from: number, to: number, step: number): Tick[] {
  const ticks: Tick[] = [];
  // A recording that begins a second after midnight still gets the name of its day.
  const tolerance = (to - from) * 0.002;
  for (let time = Math.ceil((from - tolerance) / step) * step; time <= to; time += step) {
    const major = time === startOfDay(time);
    ticks.push({ time, major, label: major ? dayName(time) : clock(time, step < MINUTE) });
  }
  return ticks;
}

function dayTicks(from: number, to: number, wanted: number): Tick[] {
  const every = wanted <= DAY ? 1 : wanted <= 2 * DAY ? 2 : wanted <= 5 * DAY ? 5 : 10;
  const ticks: Tick[] = [];
  for (let time = Math.ceil(from / DAY) * DAY; time <= to; time += DAY) {
    const day = new Date(time * 1000).getUTCDate();
    // Counted from the first of the month; the last days would crowd the next first.
    if ((day - 1) % every !== 0 || (every > 1 && day > 31 - every / 2)) continue;
    ticks.push({ time, major: day === 1, label: dayName(time) });
  }
  return ticks;
}

function monthTicks(from: number, to: number, wanted: number): Tick[] {
  const every = [1, 3, 6, 12].find((n) => n * 30.4 * DAY >= wanted) ?? 12;
  const first = new Date(from * 1000);
  const ticks: Tick[] = [];
  for (let month = Math.ceil(first.getUTCMonth() / every) * every; ; month += every) {
    const time = Date.UTC(first.getUTCFullYear(), month) / 1000;
    if (time > to) return ticks;
    if (time < from) continue;
    const date = new Date(time * 1000);
    const january = date.getUTCMonth() === 0;
    ticks.push({
      time,
      major: january,
      label: january ? String(date.getUTCFullYear()) : MONTHS[date.getUTCMonth()]!,
    });
  }
}

/** Tops whose half is a round number too. */
const TOPS = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10];

/** The end of an axis from 0 for values up to `value`: round, and not much higher. */
export function axisTop(value: number): number {
  if (!(value > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  // Rounding removes what the multiplication adds, as in 1.2 × 1000 = 1200.0000000000002.
  return Number(((TOPS.find((n) => n * power >= value) ?? 10) * power).toPrecision(6));
}
