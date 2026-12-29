import type { AnalysisScope, ExportPreview, ExportRequest, OpenDataset, ViewerApi } from '@visualizair/sdk';
import { chosenScope } from '@visualizair/sdk';
import { chips } from '../filters/filterState';
import { count, plural } from '../format';
import { sizeText } from '../imports/request';

/** What the user chooses in the dialog. The flights are those that pass the filters. */
export type Choice = Pick<ExportRequest, 'format' | 'level' | 'points' | 'wholeFlights'>;

export const FIRST_CHOICE: Choice = { format: 'parquet', level: 'raw', points: true, wholeFlights: false };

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
    // One that hides nothing is no reason.
    filters: chips(others, current, viewer.attributes)
      .filter(({ idle }) => !idle)
      .map(({ text }) => text),
  };
}

export function exportRequest(choice: Choice, { version, scope, filters }: Chosen): ExportRequest {
  return { ...choice, points: choice.points || needsPoints(choice.format), version, scope, filters };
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
