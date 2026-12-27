import type { FlightTable, ResolvedScale, TrackColor, TrackVariable } from '../types.ts';

const TRACK_VARIABLES: readonly string[] = [
  'altitude',
  'speed',
  'vertical_rate',
  'time',
] satisfies TrackVariable[];

/** Columns that are not stored in SI units: value × factor = SI. */
const TO_SI: Record<string, number> = { distance_km: 1000 };
/** The scale for a column of numbers, unless the style names one. Moments have the scale of the time. */
const DEFAULT_SCALES: Record<string, string> = { altitude_min_m: 'altitude', altitude_max_m: 'altitude' };

export type NumberColumn = Float64Array | Float32Array | Int32Array;
type Column = NonNullable<ReturnType<FlightTable['column']>>;

/** The variable if the colour changes along the track, otherwise null. */
export function alongTrack(color: TrackColor): TrackVariable | null {
  return typeof color !== 'string' && TRACK_VARIABLES.includes(color.by) ? (color.by as TrackVariable) : null;
}

export function isNumeric(column: Column): column is NumberColumn {
  return ArrayBuffer.isView(column);
}

/** A scale without a unit takes the values as they are stored. */
export function toSi(name: string, scale: ResolvedScale): number {
  return scale.unit !== '' && Object.hasOwn(TO_SI, name) ? TO_SI[name]! : 1;
}

export function defaultScale(name: string, flights: FlightTable): string {
  if (flights.kind(name)) return 'time';
  return Object.hasOwn(DEFAULT_SCALES, name) ? DEFAULT_SCALES[name]! : 'number';
}
