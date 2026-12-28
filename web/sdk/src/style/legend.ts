import type {
  FlightTable,
  ResolvedScale,
  ResolvedStyle,
  RuleCondition,
  StyleOverrides,
  TrackRule,
} from '../types.ts';
import { countValues, isMissing } from './categories.ts';
import { columnPaint, scaleShare } from './columnPaint.ts';
import { alongTrack } from './columns.ts';
import { type Domain, roundStep, trackDomain } from './domain.ts';
import { trackLook } from './look.ts';
import { trackScale } from './ramp.ts';
import { matchRule } from './rules.ts';

/** What the legend has to show. All texts are plain text; never insert them as HTML. */
export interface LegendModel {
  /** The variable or column that gives the colour; null if all tracks have one colour. */
  by: string | null;
  title: string;
  /** Unit of the tick labels; empty if there is none. */
  unit: string;
  /** A bar of 256 colours, for numbers. */
  ramp: { colors: string[]; ticks: LegendTick[] } | null;
  /** One line per colour, for values of a column or a single colour. */
  entries: LegendEntry[];
  /** For flights or points without a value. */
  missing: LegendEntry | null;
  /** The rules that apply to at least one flight of the recording, in the order of the file. */
  rules: LegendEntry[];
}

export interface LegendEntry {
  label: string;
  /** Null if a rule changes only the opacity or hides flights. */
  color: string | null;
  /** Of the flights that were passed to `legend` as visible; null if not counted. */
  count: number | null;
  hidden: boolean;
}

export interface LegendTick {
  /** 0 is the first colour, 1 the last. */
  at: number;
  label: string;
}

const TITLES = {
  altitude: 'Altitude',
  speed: 'Ground speed',
  vertical_rate: 'Vertical rate',
  time: 'Time',
};
/** What the legend adds to columns of the engine whose scale has no unit of its own: stored value × factor. */
const COLUMN_UNITS: Record<string, { unit: string; factor: number }> = {
  duration_s: { unit: 'min', factor: 1 / 60 },
  distance_km: { unit: 'km', factor: 1 },
  west: { unit: '°', factor: 1 },
  south: { unit: '°', factor: 1 },
  east: { unit: '°', factor: 1 },
  north: { unit: '°', factor: 1 },
};
const DAY = 86400;
/** Between two ticks at least this share of the scale stays free. */
const TICK_DISTANCE = 1 / 5;

export function legend(
  style: ResolvedStyle,
  overrides: StyleOverrides,
  flights: FlightTable,
  /** 1 = counts, by flight index, for example `ViewerApi.shown`; null counts all. */
  visible: Uint8Array | null = null,
): LegendModel {
  return { ...colorPart(style, overrides, flights, visible), rules: ruleEntries(style, flights, visible) };
}

function colorPart(
  style: ResolvedStyle,
  overrides: StyleOverrides,
  flights: FlightTable,
  visible: Uint8Array | null,
): Omit<LegendModel, 'rules'> {
  const { color } = trackLook(style, overrides);
  const none = { unit: '', ramp: null, entries: [], missing: null };
  if (typeof color === 'string')
    return { ...none, by: null, title: 'Tracks', entries: [entry('All flights', color)] };

  const by = color.by;
  const variable = alongTrack(color);
  if (variable) {
    const scale = trackScale(style, variable, color);
    const domain = trackDomain(variable, scale, flights);
    return { by, title: TITLES[variable], ...scalePart(scale, domain) };
  }
  const paint = columnPaint(style, color, flights);
  if (paint.kind === 'absent') {
    return { ...none, by, title: by, missing: entry('Not in this recording', paint.color) };
  }
  const column = flights.column(by)!;
  const without = visibleSum(visible, flights.length, (i) => isMissing(column[i]));
  if (paint.kind === 'scale') {
    const unit = paint.scale.unit === '' && Object.hasOwn(COLUMN_UNITS, by) ? COLUMN_UNITS[by] : undefined;
    const part = scalePart({ ...paint.scale, ...unit }, paint.domain, flights.kind(by) === 'date');
    return {
      by,
      title: by,
      ...part,
      missing: without.any ? { ...part.missing, count: without.count } : null,
    };
  }

  const isTruth = !ArrayBuffer.isView(column) && column.some((value) => typeof value === 'boolean');
  const label = (value: string) => (isTruth ? (value === 'true' ? 'Yes' : 'No') : value);
  const counts = new Map(countValues(column, visible));
  const entries = [...paint.colors].map(([value, hex]) => entry(label(value), hex, counts.get(value) ?? 0));
  const others = [...counts].filter(([value]) => !paint.colors.has(value));
  if (others.length > 0) {
    const rest = others.reduce((sum, [, count]) => sum + count, 0);
    entries.push(
      entry(others.length === 1 ? label(others[0]![0]) : `${others.length} other values`, paint.other, rest),
    );
  }
  const missing = without.any ? entry(NO_VALUE, paint.other, without.count) : null;
  return { ...none, by, title: by, entries, missing };
}

/** As in the filters. */
const NO_VALUE = 'No value';

/** Whether a flight of the recording has a property, and how many of the visible ones do. */
function visibleSum(
  visible: Uint8Array | null,
  length: number,
  has: (index: number) => boolean,
): { any: boolean; count: number } {
  let any = false;
  let count = 0;
  for (let i = 0; i < length; i++) {
    if (!has(i)) continue;
    any = true;
    if (!visible || visible[i] === 1) count += 1;
  }
  return { any, count };
}

function entry(label: string, color: string | null, count: number | null = null): LegendEntry {
  return { label, color, count, hidden: false };
}

function scalePart(scale: ResolvedScale, domain: Domain, onlyDates = false) {
  return {
    unit: scale.unit,
    ramp: { colors: scale.colors, ticks: scaleTicks(scale, domain, onlyDates) },
    entries: [],
    missing: entry(NO_VALUE, scale.missing),
  };
}

function scaleTicks(scale: ResolvedScale, domain: Domain, onlyDates: boolean): LegendTick[] {
  const log = scale.type === 'log';
  const tick = (value: number, label: string) => ({ at: scaleShare(value, domain, log), label });
  if (scale.unit === 'UTC') {
    const [start, end] = domain;
    const span = onlyDates ? Infinity : end - start;
    return [start, (start + end) / 2, end].map((time) => tick(time, timeLabel(time, span)));
  }
  const low = domain[0] * scale.factor;
  const high = domain[1] * scale.factor;
  if (log) return logTicks(low, high).map((value) => tick(value / scale.factor, shortLabel(value)));
  const { values, step } = multiples(low, high);
  // As many decimals as tell one tick from the next.
  const maximumFractionDigits = Math.min(20, Math.max(0, -Math.floor(Math.log10(step) + 1e-9)));
  return values.map((value) =>
    tick(value / scale.factor, value.toLocaleString('en-US', { maximumFractionDigits })),
  );
}

function multiples(low: number, high: number): { values: number[]; step: number } {
  const wanted = (high - low) * TICK_DISTANCE;
  const below = roundStep(wanted);
  const step = below >= wanted ? below : roundStep(below * 2.5);
  const values: number[] = [];
  // The tolerance keeps a tick at the very end in spite of rounding errors.
  for (let k = Math.ceil(low / step - 1e-6); k * step <= high + step * 1e-6; k++) {
    values.push(k * step + 0); // + 0 turns -0 into 0
  }
  return { values, step };
}

/** As many of 1, 2, 5, 10, 20 ... as have room; over many powers of ten only every second or third of these. */
function logTicks(low: number, high: number): number[] {
  const wanted = Math.log10(high / low) * TICK_DISTANCE;
  const digits = [[1, 2, 5], [1, 3], [1]].find((_, i) => [0.3, 0.47, Infinity][i]! >= wanted)!;
  const step = Math.max(1, Math.ceil(wanted));
  const values: number[] = [];
  for (let k = Math.ceil(Math.log10(low) / step - 1 / step) * step; 10 ** k <= high * (1 + 1e-6); k += step)
    for (const digit of digits) {
      const value = Number((digit * 10 ** k).toPrecision(1));
      if (value >= low * (1 - 1e-6) && value <= high * (1 + 1e-6)) values.push(value);
    }
  return values.length > 1 ? values : [low, high].map((value) => Number(value.toPrecision(3)));
}

function numberLabel(value: number): string {
  return value.toLocaleString('en-US', { maximumSignificantDigits: 5 });
}

/** For a scale: the first digits of a number, and "1e-9" instead of a long row of zeros. */
export function shortLabel(value: number): string {
  const size = Math.abs(value);
  if (size !== 0 && (size < 1e-4 || size >= 1e7))
    return Number(value.toPrecision(3)).toExponential().replace('+', '');
  return (value + 0).toLocaleString('en-US', { maximumSignificantDigits: 3 });
}

/** UTC; the date only where the time of day says little. */
function timeLabel(seconds: number, span: number): string {
  const text = new Date(seconds * 1000).toISOString();
  if (span < 600) return text.slice(11, 19);
  if (span > 7 * DAY) return text.slice(0, 10);
  return span > DAY ? `${text.slice(5, 10)} ${text.slice(11, 16)}` : text.slice(11, 16);
}

function ruleEntries(style: ResolvedStyle, flights: FlightTable, visible: Uint8Array | null): LegendEntry[] {
  return style.tracks.rules.flatMap((rule) => {
    const matches = matchRule(rule, flights);
    if (!matches) return [];
    const { any, count } = visibleSum(visible, flights.length, (i) => matches[i] === 1);
    if (!any) return [];
    return [{ ...entry(ruleLabel(rule), rule.color ?? null, count), hidden: rule.show === false }];
  });
}

function ruleLabel(rule: TrackRule): string {
  const conditions = Object.entries(rule.when).map(
    ([name, condition]) => `${name} ${conditionLabel(condition)}`,
  );
  return conditions.join(', ') || 'all flights';
}

function conditionLabel(condition: RuleCondition): string {
  if (Array.isArray(condition)) return condition.join(' or ');
  if (typeof condition !== 'object') return String(condition);
  const { min, max } = condition;
  if (min === undefined) return `up to ${numberLabel(max!)}`;
  return max === undefined ? `from ${numberLabel(min)}` : `${numberLabel(min)} to ${numberLabel(max)}`;
}
