/** Times are seconds since 1970, always shown in UTC. */

export const MINUTE = 60;
export const HOUR = 3600;
export const DAY = 86400;

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const two = (value: number) => String(value).padStart(2, '0');

export const startOfDay = (time: number) => Math.floor(time / DAY) * DAY;

/** "2026-09-18" */
export const isoDate = (time: number) => new Date(time * 1000).toISOString().slice(0, 10);

/** "06:12" or "06:12:33" */
export function clock(time: number, seconds = true): string {
  const inDay = Math.floor(time) - startOfDay(time);
  const text = `${two(Math.floor(inDay / HOUR))}:${two(Math.floor(inDay / MINUTE) % 60)}`;
  return seconds ? `${text}:${two(inDay % 60)}` : text;
}

/** "2026-09-18 06:12:33" */
export const dateTime = (time: number) => `${isoDate(time)} ${clock(time)}`;

/** "18 Sep" or "18 Sep 2026" */
export function shortDate(time: number, year = false): string {
  const date = new Date(time * 1000);
  const text = `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]}`;
  return year ? `${text} ${date.getUTCFullYear()}` : text;
}

/** "Fri" */
export const weekday = (time: number) => WEEKDAYS[new Date(time * 1000).getUTCDay()]!;

/** "Fri 18 Sep" or "Fri 18 Sep 2026" */
export const dayName = (time: number, year = false) => `${weekday(time)} ${shortDate(time, year)}`;

/** "Fri 18 Sep 2026" or "18 Sep to 3 Oct 2026" */
export function period(start: number, end: number): string {
  // An end at midnight belongs to the day before.
  const last = end > start ? end - 0.001 : end;
  if (startOfDay(start) === startOfDay(last)) return dayName(start, true);
  const sameYear = isoDate(start).slice(0, 4) === isoDate(last).slice(0, 4);
  return `${shortDate(start, !sameYear)} to ${shortDate(last, true)}`;
}

/** "42 s", "1 h 05 min", "3 d 4 h" */
export function duration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total < MINUTE) return `${total} s`;
  if (total < HOUR) return `${Math.floor(total / MINUTE)} min${total % 60 ? ` ${two(total % 60)} s` : ''}`;
  if (total <= DAY) {
    const minutes = Math.floor((total % HOUR) / MINUTE);
    return `${Math.floor(total / HOUR)} h${minutes ? ` ${two(minutes)} min` : ''}`;
  }
  const hours = Math.floor((total % DAY) / HOUR);
  return `${Math.floor(total / DAY)} d${hours ? ` ${hours} h` : ''}`;
}

/** "1:05:20", for columns */
export function hoursMinutes(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  return `${Math.floor(total / HOUR)}:${two(Math.floor(total / MINUTE) % 60)}:${two(total % 60)}`;
}

const DATE_AND_TIME =
  /^(\d{4})-(\d{1,2})-(\d{1,2})(?:(?:T|\s+)(\d{1,2})(?::(\d{2})(?::(\d{2})(?:\.\d+)?)?)?)?$/i;
const NAMED_DATE =
  /^(\d{1,2})\s+([a-z]{3})[a-z]*(?:\s+(\d{4}))?(?:\s+(\d{1,2})(?::(\d{2})(?::(\d{2}))?)?)?$/i;
const TIME_ONLY = /^(\d{1,2})(?::(\d{2})(?::(\d{2}))?)?$/;

/**
 * Reads what a user types: "2026-09-18 06:00", "Fri 18 Sep 6:00", "06:00:30", "6". What is missing comes from `reference`,
 * the value that was there before. A date alone means its first moment, or its last one with `asEnd`.
 */
export function parseTime(text: string, reference: number, asEnd = false): number | null {
  const clean = text
    .trim()
    .replace(/^(sun|mon|tue|wed|thu|fri|sat)[a-z]*,?\s+/i, '')
    .replace(/\s*(utc|z)$/i, '')
    .replace(/\s+/g, ' ');
  const before = new Date(reference * 1000);
  let parts: (string | undefined)[];
  let year = before.getUTCFullYear();
  let month = before.getUTCMonth();
  let day = before.getUTCDate();
  let match = DATE_AND_TIME.exec(clean);
  if (match) {
    year = Number(match[1]);
    month = Number(match[2]) - 1;
    day = Number(match[3]);
    parts = match.slice(4);
  } else if ((match = NAMED_DATE.exec(clean))) {
    const name = match[2]!.toLowerCase();
    day = Number(match[1]);
    month = MONTHS.findIndex((entry) => entry.toLowerCase() === name);
    if (match[3]) year = Number(match[3]);
    parts = match.slice(4);
  } else if ((match = TIME_ONLY.exec(clean))) {
    parts = match.slice(1);
  } else return null;
  const [hour = 0, minute = 0, second = 0] = parts.map((part) => Number(part ?? 0));
  if (month < 0 || month > 11 || hour > 24 || minute > 59 || second > 59) return null;
  const midnight = Date.UTC(year, month, day) / 1000;
  // Date.UTC turns 31 February into March.
  if (new Date(midnight * 1000).getUTCDate() !== day) return null;
  if (parts[0] === undefined && asEnd) return midnight + DAY;
  return midnight + hour * HOUR + minute * MINUTE + second;
}
