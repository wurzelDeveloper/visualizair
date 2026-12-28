import type { RecurringTime } from '@visualizair/sdk';
import { DAY, HOUR, MINUTE, startOfDay } from '../time';

export const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
export const WEEKDAYS = [0, 1, 2, 3, 4];
export const WEEKEND = [5, 6];

/** "06:00", or "06:00:30" if the seconds matter. The end of a day is "24:00". */
export function hoursText(seconds: number): string {
  const parts = [Math.floor(seconds / HOUR), Math.floor(seconds / MINUTE) % 60];
  if (seconds % MINUTE !== 0) parts.push(seconds % MINUTE);
  return parts.map((part) => String(part).padStart(2, '0')).join(':');
}

/** What somebody typed as a time of day: "6", "6:30", "0630". Null if it is none. */
export function readHours(text: string): number | null {
  const clean = text.trim().replace(/^(\d{2})(\d{2})$/, '$1:$2');
  const match = /^(\d{1,2})(?:[:.](\d{2})(?::(\d{2}))?)?$/.exec(clean);
  if (!match) return null;
  const [hour, minute, second] = match.slice(1).map((part) => Number(part ?? 0)) as [number, number, number];
  const seconds = hour * HOUR + minute * MINUTE + second;
  return minute > 59 || second > 59 || seconds > DAY ? null : seconds;
}

/** "Mon to Fri", "Sat, Sun", "Fri to Mon" */
export function daysText(days: readonly number[]): string {
  // Begins after a day that is left out, so that Friday to Monday is one stretch.
  const first = days.find((day) => !days.includes((day + 6) % 7)) ?? 0;
  const sorted = [...days].sort((a, b) => ((a - first + 7) % 7) - ((b - first + 7) % 7));
  const runs: number[][] = [];
  for (const day of sorted) {
    if (runs.at(-1)?.at(-1) === (day + 6) % 7) runs.at(-1)!.push(day);
    else runs.push([day]);
  }
  return runs
    .flatMap((run) =>
      run.length > 2 ? [`${DAYS[run[0]!]} to ${DAYS[run.at(-1)!]}`] : run.map((day) => DAYS[day]!),
    )
    .join(', ');
}

/** "Mon to Fri, 06:00 to 09:00 Europe/Berlin". The same words as in the engine. */
export function recurringText({ days, from, to, zone }: RecurringTime): string {
  const hours =
    from === null && to === null ? 'all day' : `${hoursText(from ?? 0)} to ${hoursText(to ?? DAY)}`;
  return `${days ? daysText(days) : 'Every day'}, ${hours} ${zone}`;
}

/** Null if nothing is left out. */
export function simplified(recurring: RecurringTime): RecurringTime | null {
  // No day pressed means every day, as with the values of a filter.
  const days = recurring.days?.length === 7 || recurring.days?.length === 0 ? null : recurring.days;
  const from =
    recurring.from === 0 && (recurring.to === null || recurring.to === DAY) ? null : recurring.from;
  const to = recurring.to === DAY ? null : recurring.to;
  return days === null && from === null && to === null ? null : { ...recurring, days, from, to };
}

/** In a recording of one day there is no weekday to choose. */
export const hasOneDay = ({ start, end }: { start: number; end: number }): boolean =>
  startOfDay(start) === startOfDay(end - 0.001);
