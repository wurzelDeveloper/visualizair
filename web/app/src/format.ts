import type { FlightTable } from '@visualizair/sdk';
import { clock, dateTime, hoursMinutes, isoDate, shortDate } from './time';

export const FT = 0.3048;
export const KT = 1852 / 3600;
export const FT_MIN = FT / 60;

const whole = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const precise = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

/** "19,895" */
export const count = (value: number) => whole.format(value === 0 ? 0 : value);
/** At most two decimals, as in "0.25" or "1,234". */
export const number = (value: number) => precise.format(value);

/** "850", "42k", "6.0M" */
export function short(value: number): string {
  if (value >= 999_500) return `${(value / 1e6).toFixed(1)}M`;
  return value >= 10_000 ? `${Math.round(value / 1000)}k` : whole.format(value);
}

export const plural = (value: number, one: string, many = `${one}s`) =>
  `${count(value)} ${value === 1 ? one : many}`;

/** What a flight is called where there is room for only one thing. */
export function flightName(flights: Pick<FlightTable, 'indexOf' | 'value'>, id: number): string {
  const value = (column: string) => flights.value(column, flights.indexOf(id));
  return String(value('callsign') ?? value('registration') ?? value('icao24') ?? `Flight ${id}`);
}

export const feet = (metres: number) => count(Math.round(metres / FT));

const LABELS: Record<string, string> = {
  flight_id: 'Number',
  track_key: 'Track key',
  icao24: 'Address',
  callsign: 'Callsign',
  callsigns: 'Callsigns used',
  registration: 'Registration',
  typecode: 'Type',
  start: 'Start',
  end: 'End',
  duration_s: 'Duration',
  n_points_raw: 'Points',
  n_points_5s: 'Points, 5 s',
  n_points_30s: 'Points, 30 s',
  west: 'West',
  south: 'South',
  east: 'East',
  north: 'North',
  altitude_min_m: 'Lowest',
  altitude_max_m: 'Highest',
  distance_km: 'Distance',
  kind: 'Kind',
  start_reason: 'How it starts',
  end_reason: 'How it ends',
  origin: 'Origin',
  destination: 'Destination',
  source_flight: 'Flight key of the source',
  split_by: 'Separated from the previous one by',
};

/** Columns that a source added keep the name they have in the file. */
export const columnLabel = (column: string) => (Object.hasOwn(LABELS, column) && LABELS[column]) || column;

const WORDS: Record<string, Record<string, string>> = {
  kind: { flight: 'Airborne', ground: 'Never airborne', vehicle: 'Ground vehicle' },
  start_reason: {
    ground: 'First received on the ground',
    air: 'First received in the air',
    area_edge: 'Edge of the area',
    altitude_limit: 'Altitude limit of the data',
    time_edge: 'Recording begins or resumes',
  },
  end_reason: {
    ground: 'Last received on the ground',
    air: 'Last received in the air',
    area_edge: 'Edge of the area',
    altitude_limit: 'Altitude limit of the data',
    time_edge: 'Recording ends or is interrupted',
  },
  split_by: {
    start: 'nothing, it is the first one',
    gap: 'a gap in which it was slow',
    max_gap: 'a very long gap',
    stop: 'a stop on the ground',
    source_flight: 'the flight key of the source',
    source_break: 'a boundary in the source',
  },
};

/** Whether its values are shown in words of the page, and not as they are. */
export const hasWords = (column: string): boolean => Object.hasOwn(WORDS, column);

export type Value = string | number | boolean | null;

/** For numbers that are moments: "date" if only the day is known. */
export type Kind = 'time' | 'date' | null;

/** A moment from a column of the source: "2026-09-18 06:12:33" or "2026-09-18". */
export const moment = (time: number, kind: Kind) => (kind === 'date' ? isoDate(time) : dateTime(time));

/** A category in words, for lists of values. */
export function categoryLabel(column: string, value: Value, kind: Kind = null): string {
  if (value === null || value === '') return 'No value';
  if (kind && typeof value === 'number') return moment(value, kind);
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return WORDS[column]?.[String(value)] ?? String(value);
}

/** Factor and unit in which a numeric column is shown and typed: shown = stored × factor. */
export function columnUnit(column: string): { factor: number; unit: string } {
  if (column === 'duration_s') return { factor: 1 / 60, unit: 'min' };
  if (column === 'distance_km') return { factor: 1, unit: 'km' };
  if (column === 'altitude_min_m' || column === 'altitude_max_m') return { factor: 1 / FT, unit: 'ft' };
  return { factor: 1, unit: '' };
}

/** One value as text for a table. `days`: the dataset is longer than a day, so times need a date. */
export function formatValue(column: string, value: Value, days = true, kind: Kind = null): string {
  if (value === null || value === '' || Number.isNaN(value)) return '';
  if (typeof value !== 'number') return categoryLabel(column, value);
  switch (column) {
    case 'start':
    case 'end':
      return days ? `${shortDate(value)} ${clock(value, false)}` : clock(value);
    case 'duration_s':
      return hoursMinutes(value);
    case 'altitude_min_m':
    case 'altitude_max_m':
      return feet(value);
    case 'distance_km':
      return count(value);
    case 'west':
    case 'south':
    case 'east':
    case 'north':
      return value.toFixed(3);
    case 'timestamp':
      return dateTime(value);
    case 'flight_id':
      return String(value);
  }
  return kind ? moment(value, kind) : number(value);
}

/** Below this, a flight that appears or disappears in the air has probably just taken off or is about to land. */
export const LOW_FT = 5000;

/** How a flight begins and ends, as a sentence for the details. `low`: at less than 5,000 ft. */
export function reasonSentence(side: 'start' | 'end', reason: Value, low = false): string {
  const start = side === 'start';
  switch (reason) {
    case 'ground':
      return start ? 'First received on the ground' : 'Last received on the ground';
    case 'air':
      if (start) return `Reception begins in the air${low ? ', probably just after take-off' : ''}`;
      return `Reception ends in the air${low ? ', probably just before landing' : ''}`;
    case 'area_edge':
      return start ? 'Flies into the recorded area' : 'Flies out of the recorded area';
    case 'altitude_limit':
      return start ? 'Descends into the recorded altitudes' : 'Climbs out of the recorded altitudes';
    case 'time_edge':
      return start
        ? 'Already there when the recording begins or resumes'
        : 'Still there when the recording ends or is interrupted';
  }
  return reason === null ? 'Not known' : String(reason);
}
