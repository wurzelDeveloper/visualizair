import type { FlightTable, LabelKind } from '@visualizair/sdk';
import { columnLabel } from '../format';
import { DAY } from '../time';
import type { VirtualColumn } from '../ui/VirtualTable';

const WIDTHS: Record<string, number> = {
  callsign: 72,
  callsigns: 150,
  icao24: 70,
  registration: 88,
  typecode: 50,
  start: 68,
  end: 68,
  duration_s: 64,
  altitude_min_m: 60,
  altitude_max_m: 60,
  distance_km: 72,
  kind: 112,
  start_reason: 170,
  end_reason: 170,
  split_by: 190,
  origin: 66,
  destination: 88,
  west: 70,
  south: 70,
  east: 70,
  north: 70,
  flight_id: 74,
  track_key: 90,
  source_flight: 160,
};

/** Shown in the head of the table, where the full name does not fit. */
const SHORT_LABELS: Record<string, string> = {
  duration_s: 'Duration',
  altitude_min_m: 'Low ft',
  altitude_max_m: 'High ft',
  distance_km: 'Dist. km',
  split_by: 'Separated by',
  source_flight: 'Source key',
  destination: 'Dest.',
};

export function tableColumn(flights: FlightTable, key: string, days: boolean): VirtualColumn {
  const numeric = ArrayBuffer.isView(flights.column(key));
  const isTime = key === 'start' || key === 'end';
  const kind = isTime ? null : flights.kind(key);
  return {
    key,
    numeric,
    largestFirst: numeric && !isTime && kind === null,
    width:
      (WIDTHS[key] ?? (kind === 'time' ? 138 : kind === 'date' ? 84 : numeric ? 84 : 110)) +
      (isTime && days ? 22 : 0),
    label: columnLabel(key),
    head: SHORT_LABELS[key],
  };
}

/** A column of labels. It is as wide as most values need, because these come only later. */
export const labelColumn = (
  key: string,
  { title, kind }: { title: string; kind: LabelKind },
): VirtualColumn => ({
  ...{ key, label: title, numeric: kind === 'number', largestFirst: kind === 'number' },
  width: kind === 'text' || kind === 'choices' ? 160 : 100,
});

/** Labels stand right beside the name of the flight, where they are in sight without scrolling to the side. */
export function withLabels(columns: readonly string[], labels: readonly string[]): string[] {
  const at = columns.indexOf('callsign') + 1;
  return [...columns.slice(0, at), ...labels, ...columns.slice(at)];
}

const HIDDEN = ['n_points_5s', 'n_points_30s', 'track_key'];

/** Columns that can be chosen: those that hold at least one value. */
export function availableColumns(flights: FlightTable): string[] {
  return flights.columns.filter((key) => {
    if (HIDDEN.includes(key)) return false;
    const values = flights.column(key);
    if (!values) return false;
    if (ArrayBuffer.isView(values)) return (values as Float64Array).some((value) => value === value);
    return values.some((value) => value !== null && value !== '');
  });
}

const DEFAULTS = ['callsign', 'typecode', 'start', 'duration_s', 'altitude_max_m'];

export function defaultColumns(available: string[]): string[] {
  const found = DEFAULTS.filter((key) => available.includes(key));
  return found.length > 0 ? found : available.slice(0, 4);
}

export const isLong = (detail: { start: number; end: number }) => detail.end - detail.start > DAY;
