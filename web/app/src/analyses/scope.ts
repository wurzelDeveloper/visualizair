import type { AnalysisScope, PageScope } from '@visualizair/sdk';
import { recurringText } from '../filters/recurring';
import { count, feet, plural } from '../format';
import { clock, DAY, dayName, isoDate, startOfDay } from '../time';

type Limits = Pick<AnalysisScope, 'start' | 'end' | 'altitudeMin' | 'altitudeMax'> & {
  /** Results from before there was such a choice do not have it. */
  recurring?: AnalysisScope['recurring'];
  /** SQL that a notebook has added. */
  where?: string | null;
};
interface Period {
  start: number;
  end: number;
}

/**
 * "1,204 flights, 06:00 to 09:00, up to 10,000 ft". `flights` are those inside time window and altitude band, as the
 * page counts them above the tabs; null: not known. `period` is that of the recording. `filters` are the others in words,
 * as above the tabs: "; Runway use: landing, 23".
 */
export function scopeText(
  limits: Limits,
  flights: number | null,
  period: Period,
  filters: readonly string[] = [],
): string {
  const text = [
    flights === null ? '' : plural(flights, 'flight'),
    timeText(limits, period),
    limits.recurring && recurringText(limits.recurring),
    altitudeText(limits),
    limits.where && `only ${limits.where.trim()}`,
  ]
    .filter(Boolean)
    .join(', ');
  return [text, ...filters].join('; ');
}

/** Away from the page, a text that names no limits would leave open whether there were any. */
export function wholeScopeText(
  limits: Limits,
  flights: number,
  period: Period,
  filters: readonly string[] = [],
): string {
  const text = scopeText(limits, flights, period);
  const isWhole = limits.start === null && limits.end === null && !limits.recurring;
  return [isWhole ? `${text}, the whole recording` : text, ...filters].join('; ');
}

/** For the form, before anything is calculated. */
export function pageScopeText(scope: PageScope, flights: number | null, period: Period): string {
  if (scope.everything) return `Uses the whole recording: ${plural(scope.flights, 'flight')}.`;
  return `Uses the current filters: ${scopeText(scope, flights, period)}.`;
}

function timeText({ start, end }: Limits, period: Period): string {
  if (start === null && end === null) return '';
  const from = start ?? period.start;
  const to = end ?? period.end;
  // In a recording of one day the date says nothing.
  const oneDay = startOfDay(period.start) === startOfDay(period.end - 0.001);
  const precise = from % 60 !== 0 || to % 60 !== 0;
  const text = (time: number) => (oneDay ? '' : `${dayName(time)} `) + clock(time, precise);
  if (startOfDay(from) === startOfDay(to) || oneDay) return `${text(from)} to ${clock(to, precise)}`;
  // Whole days need no time of day.
  if (from % DAY === 0 && to % DAY === 0)
    return to - from === DAY ? isoDate(from) : `${isoDate(from)} to ${isoDate(to - 1)}`;
  return `${text(from)} to ${text(to)}`;
}

function altitudeText({ altitudeMin, altitudeMax }: Limits): string {
  if (altitudeMin === null) return altitudeMax === null ? '' : `up to ${feet(altitudeMax)} ft`;
  if (altitudeMax === null) return `from ${feet(altitudeMin)} ft`;
  return `${feet(altitudeMin)} to ${feet(altitudeMax)} ft`;
}

/** Facts of a result: numbers as in the rest of the page, but never rounded to 0. */
export function factText(value: number | string): string {
  if (typeof value === 'string') return value;
  if (!Number.isFinite(value)) return 'not known';
  if (value !== 0 && Math.abs(value) < 1) return Number(value.toPrecision(3)).toString();
  return Number.isInteger(value) ? count(value) : value.toLocaleString('en-US', { maximumFractionDigits: 2 });
}
