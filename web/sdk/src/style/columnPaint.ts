import type { FlightTable, ResolvedScale, ResolvedStyle } from '../types.ts';
import { valueCounts } from './categories.ts';
import { categoryColors, findColor, paletteColor } from './color.ts';
import { defaultScale, isNumeric, toSi } from './columns.ts';
import { columnDomain, type Domain } from './domain.ts';

type ColumnColor = { by: string; scale?: string; values?: Record<string, string>; other?: string };

/** How the values of a column become colours. Used for the flights and for the legend. */
export type ColumnPaint =
  | { kind: 'scale'; scale: ResolvedScale; domain: Domain; toSi: number }
  | { kind: 'values'; colors: Map<string, string>; other: string }
  /** The dataset has no such column. */
  | { kind: 'absent'; color: string };

export function columnPaint(style: ResolvedStyle, color: ColumnColor, flights: FlightTable): ColumnPaint {
  const { by, values } = color;
  const other = findColor(style, color.other ?? 'grey') ?? paletteColor(style, 'grey');
  const column = flights.column(by);
  if (!column) return { kind: 'absent', color: paletteColor(style, 'grey') };
  if (values) {
    const colors = Object.entries(values).map(
      ([value, text]) => [value, findColor(style, text) ?? other] as const,
    );
    return { kind: 'values', colors: new Map(colors), other };
  }
  if (isNumeric(column)) {
    const scale = style.scales[color.scale ?? defaultScale(by, flights)]!;
    return { kind: 'scale', scale, domain: columnDomain(by, scale, flights), toSi: toSi(by, scale) };
  }
  const palette = categoryColors(style);
  const frequent = valueCounts(flights, by).slice(0, palette.length);
  const colors = new Map(frequent.map(([value], i) => [value, palette[i]!]));
  return { kind: 'values', colors, other };
}

/** Where a value lies on a scale, 0 to 1; values outside the domain are moved to the nearest end. */
export function scaleShare(value: number, [low, high]: Domain, log: boolean): number {
  if (log && value <= 0) return 0;
  const share = log ? Math.log(value / low) / Math.log(high / low) : (value - low) / (high - low);
  return Math.min(1, Math.max(0, share));
}

/** Which of the 256 colours a value has. */
export function scaleIndex(value: number, domain: Domain, log: boolean): number {
  return Math.floor(scaleShare(value, domain, log) * 255 + 0.5);
}
