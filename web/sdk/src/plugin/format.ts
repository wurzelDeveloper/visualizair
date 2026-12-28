import type { ColumnInfo } from './types.ts';

/** Digits for a number whose column names no decimals. */
const DIGITS = 4;

/** Of a place in degrees. The table and the map would otherwise agree only to a kilometre or worse. */
const DEGREE_DECIMALS = 4;
const DEGREES = /(^|_)(lat|lon|lng|latitude|longitude)(_|$)/i;

/** As the author wants it; null: as many as the value needs. */
export function decimalsOf({ name, decimals }: Pick<ColumnInfo, 'name' | 'decimals'>): number | null {
  return decimals ?? (DEGREES.test(name) ? DEGREE_DECIMALS : null);
}

/** A value of a result as text, without the unit. Moments are in UTC. */
export function valueText(value: unknown, column: Pick<ColumnInfo, 'name' | 'kind' | 'decimals'>): string {
  if (value === null || value === undefined || value === '' || value !== value) return '–';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) return `${value.length} values`;
  if (typeof value !== 'number') return String(value);
  if (column.kind === 'time') return timeText(value);
  const decimals = decimalsOf(column);
  if (decimals !== null) {
    const digits = { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
    // Less than nothing, but rounded to nothing, needs no sign.
    return value.toLocaleString('en-US', { ...digits, signDisplay: 'negative' });
  }
  // Whole numbers are counts or years: every digit matters.
  if (Number.isInteger(value)) return value.toLocaleString('en-US');
  return value.toLocaleString('en-US', { maximumSignificantDigits: DIGITS });
}

/** With the unit, for a tooltip. */
export function valueWithUnit(
  value: unknown,
  column: Pick<ColumnInfo, 'name' | 'kind' | 'decimals' | 'unit'>,
): string {
  const text = valueText(value, column);
  return column.unit && text !== '–' ? `${text} ${column.unit}` : text;
}

function timeText(seconds: number): string {
  const date = new Date(seconds * 1000);
  return Number.isNaN(date.getTime()) ? '–' : date.toISOString().slice(0, 19).replace('T', ' ');
}
