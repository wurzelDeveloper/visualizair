import type { FlightTable, ResolvedScale, TrackVariable } from '../types.ts';
import { type NumberColumn, toSi } from './columns.ts';

export type Domain = [low: number, high: number];

/** For a variable whose range cannot be read from the flight table (SI units). */
const TYPICAL: Record<TrackVariable, Domain> = {
  altitude: [0, 13716],
  speed: [0, 283],
  vertical_rate: [-15.24, 15.24],
  time: [0, 1],
};
/** 40 steps at least between the ends of a rounded range. */
const STEPS = 40;

/** The tables never change, so each range is computed once. */
const known = new WeakMap<FlightTable, Map<string, Domain | null>>();

/** The range of a scale for a variable along the track. All flights count, so that a filter changes no colours. */
export function trackDomain(by: TrackVariable, scale: ResolvedScale, flights: FlightTable | null): Domain {
  if (scale.domain) return scale.domain;
  const range =
    flights && remember(flights, `${by} ${scale.type} ${scale.unit}`, () => dataRange(by, scale, flights));
  if (range) return range;
  const [low, high] = TYPICAL[by];
  return [scale.type === 'log' ? Math.max(1, low) : low, high];
}

/** The range of a scale for a column of numbers. */
export function columnDomain(name: string, scale: ResolvedScale, flights: FlightTable): Domain {
  if (scale.domain) return scale.domain;
  const range = remember(flights, `column ${name} ${scale.type} ${scale.unit}`, () => {
    const values = flights.column(name) as NumberColumn;
    return robustDomain(values, values, scale, toSi(name, scale));
  });
  return range ?? [0, 1];
}

/** The same for numbers that are in no table of flights. */
export function valuesDomain(values: Float64Array, scale: ResolvedScale): Domain {
  return scale.domain ?? robustDomain(values, values, scale, 1) ?? [0, 1];
}

function dataRange(by: TrackVariable, scale: ResolvedScale, flights: FlightTable): Domain | null {
  const [low, high] =
    by === 'time' ? ['start', 'end'] : by === 'altitude' ? ['altitude_min_m', 'altitude_max_m'] : [];
  const lows = low && flights.column(low);
  const highs = high && flights.column(high);
  if (!lows || !highs || !ArrayBuffer.isView(lows) || !ArrayBuffer.isView(highs)) return null;
  return by === 'time' ? fullRange(lows, highs) : robustDomain(lows, highs, scale, 1);
}

function remember(flights: FlightTable, key: string, compute: () => Domain | null): Domain | null {
  let ranges = known.get(flights);
  if (!ranges) known.set(flights, (ranges = new Map()));
  if (!ranges.has(key)) ranges.set(key, compute());
  return ranges.get(key)!;
}

function fullRange(starts: NumberColumn, ends: NumberColumn): Domain | null {
  let low = Infinity;
  let high = -Infinity;
  for (const value of starts) if (value < low) low = value;
  for (const value of ends) if (value > high) high = value;
  return low < high ? [low, high] : null;
}

/**
 * 1st percentile of `lows` to 99th of `highs`, rounded in the unit of the legend. A few wrong altitudes, such as
 * 99,000 ft, then do not use up the scale. Same steps in Python (style/domain.py).
 */
function robustDomain(
  lows: NumberColumn,
  highs: NumberColumn,
  scale: Pick<ResolvedScale, 'type' | 'factor'>,
  toSiFactor: number,
): Domain | null {
  const log = scale.type === 'log';
  const factor = toSiFactor * scale.factor;
  let low = percentile(lows, 0.01, log) * factor;
  let high = percentile(highs, 0.99, log) * factor;
  if (!(low <= high)) return null; // also when there is no value at all
  if (low === high) high = log ? low * 10 : low + 1;
  if (!log) {
    if (Math.abs(low) <= 0.1 * high) low = 0;
    const step = roundStep((high - low) / STEPS);
    low = Math.round(low / step) * step;
    high = Math.round(high / step) * step;
  }
  return [low / scale.factor, high / scale.factor];
}

/** Linear between the two nearest values. NaN counts as missing; a log scale has no place for 0 and less. */
function percentile(values: NumberColumn, share: number, positive: boolean): number {
  const sorted = Float64Array.from(values)
    .filter((value) => Number.isFinite(value) && (!positive || value > 0))
    .sort();
  const position = share * (sorted.length - 1);
  const below = Math.floor(position);
  const from = sorted[below];
  if (from === undefined) return NaN;
  const to = sorted[Math.min(below + 1, sorted.length - 1)]!;
  return from + (to - from) * (position - below);
}

/** The largest of 1, 2, 5, 10, 20, 50 ... that is not above `size`. */
export function roundStep(size: number): number {
  const power = 10 ** Math.floor(Math.log10(size));
  const digit = size / power;
  return (digit >= 10 ? 10 : digit >= 5 ? 5 : digit >= 2 ? 2 : 1) * power;
}
