import type {
  AnalysisScope,
  ExportedLabels,
  ExportPreview,
  ExportRequest,
  OpenDataset,
  ViewerApi,
} from '@visualizair/sdk';
import { chosenScope, labelsName } from '@visualizair/sdk';
import { chips } from '../filters/filterState';
import { count, plural } from '../format';
import { sizeText } from '../imports/request';

/** What the user chooses in the dialog. The flights are those that pass the filters. */
export type Choice = Pick<ExportRequest, 'format' | 'level' | 'points' | 'wholeFlights'> & {
  labels: ExportedLabels | null;
};

export const FIRST_CHOICE: Choice = {
  ...{ format: 'parquet', level: 'raw', points: true, wholeFlights: false, labels: null },
};

export const FORMATS: { value: Choice['format']; label: string; hint: string }[] = [
  { value: 'parquet', label: 'Parquet', hint: 'small and exact, for Python, R and DuckDB' },
  { value: 'csv', label: 'CSV', hint: 'text, for Excel, R and pandas; large' },
  { value: 'geojson', label: 'GeoJSON', hint: 'one line per flight, for QGIS and web maps' },
  {
    value: 'traffic',
    label: 'traffic',
    hint: 'Parquet with the columns and units of the Python library traffic',
  },
];

/** These two are nothing without positions. */
export const needsPoints = (format: Choice['format']): boolean =>
  format === 'geojson' || format === 'traffic';

/** The flights that pass, and why, as they were when the dialog was opened. */
export interface Chosen {
  dataset: string;
  version: string;
  scope: AnalysisScope;
  /** The filters in words, except time and altitude: the scope has those. */
  filters: string[];
}

/** Null while it is not known which flights pass, see `OpenDataset.areaProblem` and `searching`. */
export function chosen(current: OpenDataset, viewer: ViewerApi): Chosen | null {
  const state = viewer.store.get();
  const scope = chosenScope(current, state);
  if (!scope) return null;
  const others = { filter: state.filter, altitude: [null, null] as [null, null], recurring: null };
  return {
    ...{ dataset: current.detail.id, version: current.detail.version, scope },
    // One that hides nothing is no reason. While one is calculated again, there is no scope.
    filters: chips(others, current, viewer.attributes)
      .filter(({ idle }) => !idle)
      .map(({ text }) => text),
  };
}

export function exportRequest(
  { labels, ...choice }: Choice,
  { version, scope, filters }: Chosen,
): ExportRequest {
  const points = choice.points || needsPoints(choice.format);
  return { ...choice, points, version, scope, filters, ...(labels && { labels }) };
}

/** Whoever has seen the files has seen what others said about these flights. */
export function noteLabels({ flightLabels }: ViewerApi, { labels }: Choice): void {
  for (const column of labels?.columns ?? []) flightLabels.saw(labelsName({ set: labels!.set, column }));
}

/** Of the flights that pass the filters, those that their labels leave out. */
export const withoutText = (flights: number): string =>
  `${plural(flights, 'more flight')} ${flights === 1 ? 'passes the filters, but is' : 'pass the filters, but are'} left out:`;

/** The name of the choice in the dialog, for sentences that send somebody there. */
export const CARRIED = 'Also labels that were given for a longer or shorter flight';

const REASONS: [reason: string, one: string, many: string][] = [
  ['none', 'has no label', 'have no label'],
  [
    'carried',
    'has only a label for a longer or shorter flight',
    'have only a label for a longer or shorter flight',
  ],
  ['one', 'is not checked by a second person', 'are not checked by a second person'],
  [
    'together',
    'has labels that agree, but at most one of them is about exactly this flight',
    'have labels that agree, but at most one of them is about exactly this flight',
  ],
  ['differ', 'has labels that say different things', 'have labels that say different things'],
  ['unclear', 'is unclear', 'are unclear'],
  ['rule', 'has a label only from a rule', 'have a label only from a rule'],
  ['other', 'has a label here, but not in another column', 'have a label here, but not in another column'],
];

type LabelColumn = NonNullable<ExportPreview['labelColumns']>[number];

/** Why flights have no value in one column: "5,879 have only a label for a longer or shorter flight". */
export const reasonTexts = ({ withoutValue }: LabelColumn): string[] =>
  REASONS.flatMap(([reason, one, many]) => {
    const flights = withoutValue[reason] ?? 0;
    return flights > 0 ? [`${count(flights)} ${flights === 1 ? one : many}`] : [];
  });

/** Why there is nothing to export, and what would help. `titleOf` gives the name of a label column. */
export function emptyText(
  { withoutLabels, labelColumns }: ExportPreview,
  labels: ExportedLabels | null,
  titleOf: (column: string) => string,
): string {
  if (!withoutLabels) return 'No flight is left by the filters, so there is nothing to export.';
  const columns = labelColumns ?? [];
  const bare = columns.filter(({ withoutValue }) => withoutValue['none'] === withoutLabels);
  if (bare.length > 0) {
    const names = bare.map(({ column }) => `“${titleOf(column)}”`).join(' or ');
    return `No flight has a label in ${names}.${bare.length < columns.length ? ' Without that column there may be some.' : ''}`;
  }
  const isReason = (reason: string) => columns.some(({ withoutValue }) => (withoutValue[reason] ?? 0) > 0);
  if (!labels?.carried && isReason('carried'))
    return `The labels are about longer or shorter flights. Tick “${CARRIED}” to export them.`;
  if (labels?.checked && isReason('together'))
    return 'People agree, but on longer or shorter flights. At least two of them have to label exactly the same one.';
  if (labels?.checked && isReason('one')) return 'No flight has a label that a second person has checked.';
  return columns.length > 1
    ? 'No flight has a label that counts in each of these columns.'
    : 'No flight has a label that counts.';
}

/** Whether positions are left out by time or altitude, so that whole flights would be more. */
export const limitsPositions = (scope: AnalysisScope): boolean =>
  [scope.start, scope.end, scope.altitudeMin, scope.altitudeMax, scope.recurring].some(
    (limit) => limit !== null,
  );

/** Lines of a sheet in the usual spreadsheets. */
const SHEET_ROWS = 1_048_576;

/** "1,204 flights with about 380,000 positions. The file has about 12 MB, 90 MB unpacked." */
export function contentText(
  preview: ExportPreview,
  { format, points }: Pick<Choice, 'format' | 'points'>,
): string {
  const { flights, rows, bytes, unpacked } = preview;
  const content = points ? ` with about ${count(roughly(rows))} positions` : '';
  const more = unpacked > 1.5 * bytes ? `, ${sizeText(unpacked)} unpacked` : '';
  const cut =
    format === 'csv' && points && rows >= SHEET_ROWS ? ' Excel shows only the first million positions.' : '';
  return `${plural(flights, 'flight')}${content}. The file has about ${sizeText(bytes)}${more}.${cut}`;
}

/** Two digits are enough to decide by. */
export function roughly(value: number): number {
  if (value < 100) return value;
  const step = 10 ** (Math.floor(Math.log10(value)) - 1);
  return Math.round(value / step) * step;
}
