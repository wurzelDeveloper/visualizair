import type { AeroAnswer, AeroSetInfo, AeroView } from '@visualizair/sdk';
import { DAY, period, shortDate } from '../time';

/** Airspaces change every four weeks. After two months it is worth a look whether they fit the recording. */
const FAR_APART = 61 * DAY;

const seconds = (date: string) => Date.parse(date) / 1000;

/** "28 Dec 2026" */
export const dateText = (date: string): string =>
  Number.isNaN(seconds(date)) ? date : shortDate(seconds(date), true);

/** The day of which the data is. A download is that of the current day; a file of the user has to say it itself. */
export const dateOf = ({ effectiveFrom, retrieved, added }: AeroSetInfo): string | null =>
  effectiveFrom ?? (added ? null : retrieved);

/** Who made it: the source it was downloaded from, or the publisher that a file names. */
export function sourceName(set: AeroSetInfo, answer: AeroAnswer): string {
  if (!set.added) return answer.sources.find(({ id }) => id === set.source)?.title ?? set.source;
  return set.publisher ?? 'Own file';
}

/** "Charts of the office, DFS", but "openAIP Germany" says already from whom it is. */
export function titleWithSource(set: AeroSetInfo, answer: AeroAnswer): string {
  const source = sourceName(set, answer);
  return set.title.includes(source) ? set.title : `${set.title}, ${source}`;
}

export const hasAirspaces = ({ counts }: AeroSetInfo): boolean => counts.airspaces > 0;
export const withProcedures = ({ counts }: AeroSetInfo): boolean => counts.procedures > 0;

/** What a set is mostly about, for the beginning of a sentence. */
export function contentWord(set: AeroSetInfo): string {
  const isAreas = hasAirspaces(set);
  if (withProcedures(set)) return isAreas ? 'Airspaces and procedures' : 'Procedures';
  return isAreas || set.counts.navaids + set.counts.points === 0 ? 'Airspaces' : 'Navaids and points';
}

/** Null if the set may well fit this recording. */
export function dateWarning(set: AeroSetInfo, recording: { start: number; end: number }): string | null {
  const date = dateOf(set);
  const of = period(recording.start, recording.end);
  if (date === null) return `No date is known for this file. The recording is of ${of}.`;
  const from = seconds(date);
  const until = set.effectiveTo === null ? from : Math.max(from, seconds(set.effectiveTo));
  const apart = Math.max(from - recording.end, recording.start - until);
  return apart > FAR_APART ? `${contentWord(set)} of ${dateText(date)}, recording of ${of}.` : null;
}

/** Null if the licence is known. */
export function licenceWarning({ licence, terms }: Pick<AeroSetInfo, 'licence' | 'terms'>): string | null {
  if (licence !== null) return null;
  return terms === null
    ? 'The licence is not known. Ask before you pass anything on.'
    : 'The file names terms of use. Read them before you pass anything on.';
}

/** "openaip/DE/2026-12-28" and "openaip/DE/2026-11-30" are the same data of two dates. */
export const isSameData = (a: string, b: string): boolean =>
  a.slice(0, a.lastIndexOf('/')) === b.slice(0, b.lastIndexOf('/'));

type Box = AeroSetInfo['box'];

/** Whether two areas have nothing in common. Somebody who adds such a set sees nothing new on the map. */
export function isElsewhere(set: Box, recording: Box): boolean {
  if (!set || !recording) return false;
  const [west, south, east, north] = set;
  const [left, bottom, right, top] = recording;
  // On both sides of 180 degrees, west is the larger number.
  const besides = west > east ? right < west && left > east : right < west || left > east;
  return besides || top < south || bottom > north;
}

export const shownSets = (answer: AeroAnswer | null, view: AeroView): AeroSetInfo[] =>
  answer?.sets.filter(({ id }) => view.sets.includes(id)) ?? [];

/** "Airspaces: openAIP (CC BY-NC 4.0). Procedures: DFS (licence not stated)", or empty if nothing is on the map. */
export function aeroSourceText(answer: AeroAnswer | null, view: AeroView, withDates = false): string {
  const names = new Map<string, Set<string>>();
  for (const set of shownSets(answer, view)) {
    const licence =
      set.licence !== null
        ? shortLicence(set.licence)
        : set.terms === null
          ? 'licence not stated'
          : 'see the terms in the file';
    const date = dateOf(set);
    const of = withDates ? `, ${set.title}, ${date === null ? 'no date' : dateText(date)}` : '';
    const word = contentWord(set);
    names.set(word, (names.get(word) ?? new Set()).add(`${sourceName(set, answer!)} (${licence})${of}`));
  }
  const parts = [...names].map(([word, list]) => `${word}: ${[...list].join('; ')}`);
  if (view.airports || view.runways) parts.push('Airports: OurAirports');
  return parts.join('. ');
}

/** "CC BY-NC 4.0: not for commercial use" → "CC BY-NC 4.0". The whole sentence is where there is room. */
export const shortLicence = (licence: string): string => licence.split(':')[0]!;

/** Countries of which two sources are shown. Their airspaces lie on each other twice. */
export function doubled(sets: AeroSetInfo[]): string[] {
  const seen = new Map<string, string[]>();
  for (const { country, title } of sets.filter(hasAirspaces))
    if (country) seen.set(country, [...(seen.get(country) ?? []), title]);
  return [...seen.values()].filter((titles) => titles.length > 1).map((titles) => titles[0]!);
}
