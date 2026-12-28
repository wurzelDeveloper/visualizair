import { spanAfter } from '@visualizair/tracks';
import type { RecurringTime } from './types.ts';

const DAY = 86400;
/** A span may begin the day before, and the clocks of the zones are up to 14 hours away from UTC. */
const MARGIN = 3 * DAY;

/** `offset`: how far the clock is ahead of UTC, in seconds. */
interface Stretch {
  first: number;
  until: number;
  offset: number;
}

/**
 * The spans of a recurring time that touch the recording, as start, end, start, end, ... in seconds since 1970. Sorted, and
 * neighbours joined; the start belongs to a span, the end does not. What the clock of the zone shows decides about each
 * moment, so an hour that is there twice counts twice. The engine calculates the same: both read `recurring_cases.json`.
 */
export function recurringPeriods(recurring: RecurringTime, start: number, end: number): Float64Array {
  const from = recurring.from ?? 0;
  const to = recurring.to ?? DAY;
  const length = to > from ? to - from : to - from + DAY;
  const stretches = stretchesOf(recurring.zone, Math.floor(start) - MARGIN, Math.ceil(end) + MARGIN);
  const found: number[] = [];
  for (let day = Math.floor((start - MARGIN) / DAY); day * DAY <= end + MARGIN; day++) {
    // 1 January 1970 was a Thursday.
    const weekday = (((day + 3) % 7) + 7) % 7;
    if (recurring.days && !recurring.days.includes(weekday)) continue;
    const begin = day * DAY + from;
    let last: [number, number] | null = null;
    for (const { first, until, offset } of stretches) {
      const part: [number, number] = [
        Math.max(begin - offset, first),
        Math.min(begin + length - offset, until),
      ];
      if (part[0] >= part[1]) continue;
      if (last?.[1] === part[0]) last[1] = part[1];
      else {
        add(found, last, start, end);
        last = part;
      }
    }
    add(found, last, start, end);
  }
  return Float64Array.from(found);
}

/** Puts a span to the others if it touches the recording. */
function add(found: number[], span: [number, number] | null, start: number, end: number): void {
  if (!span || span[0] > end || span[1] <= start) return;
  if (found.length > 0 && span[0] <= found.at(-1)!)
    found[found.length - 1] = Math.max(span[1], found.at(-1)!);
  else found.push(...span);
}

/** The stretches of time in which the clock of a zone is ahead of UTC by the same number of seconds. */
function stretchesOf(zone: string, start: number, end: number): Stretch[] {
  if (zone === 'UTC') return [{ first: -Infinity, until: Infinity, offset: 0 }];
  const offsetAt = clockOf(zone);
  const stretches: Stretch[] = [{ first: -Infinity, until: Infinity, offset: offsetAt(start) }];
  for (let day = start + DAY; day < end + DAY; day += DAY) {
    const last = stretches.at(-1)!;
    const offset = offsetAt(day);
    if (offset === last.offset) continue;
    let [before, after] = [day - DAY, day];
    while (after - before > 1) {
      const middle = Math.floor((before + after) / 2);
      if (offsetAt(middle) === last.offset) before = middle;
      else after = middle;
    }
    last.until = after;
    stretches.push({ first: after, until: Infinity, offset });
  }
  return stretches;
}

function clockOf(zone: string): (moment: number) => number {
  const format = new Intl.DateTimeFormat('en-US', {
    ...{ timeZone: zone, calendar: 'iso8601', numberingSystem: 'latn', hourCycle: 'h23' },
    ...{ year: 'numeric', month: 'numeric', day: 'numeric' },
    ...{ hour: 'numeric', minute: 'numeric', second: 'numeric' },
  });
  return (moment) => {
    const part: Record<string, number> = {};
    for (const { type, value } of format.formatToParts(moment * 1000)) part[type] = Number(value);
    return (
      Date.UTC(part.year!, part.month! - 1, part.day, part.hour, part.minute, part.second) / 1000 - moment
    );
  };
}

/** Null if it leaves nothing out: every day, and round the clock. */
export function effective(recurring: RecurringTime | null): RecurringTime | null {
  if (!recurring) return null;
  const { days, from, to } = recurring;
  const isEveryDay = days === null || new Set(days).size === 7;
  return isEveryDay && (from ?? 0) === (to ?? DAY) % DAY ? null : recurring;
}

/** The name of a zone as Python wants to have it, for example "Europe/Berlin" for "europe/berlin". Null if nobody knows it. */
export function zoneName(text: string): string | null {
  // Browsers also take "+02:00", which has no summer time and is no name.
  if (!/^[a-z]/i.test(text)) return null;
  try {
    const { timeZone } = new Intl.DateTimeFormat('en', { timeZone: text }).resolvedOptions();
    // For an old name the browser gives the new one, or the other way round. Then the one that was asked for is right.
    return timeZone.toLowerCase() === text.toLowerCase() ? timeZone : text;
  } catch {
    return null;
  }
}

/** Whether something that goes on from one moment to another, both included, touches a span. */
export function isInPeriods(periods: Float64Array | null | undefined, from: number, to: number): boolean {
  if (!periods) return true;
  const begin = periods[2 * spanAfter(periods, from)];
  return begin !== undefined && begin <= to;
}
