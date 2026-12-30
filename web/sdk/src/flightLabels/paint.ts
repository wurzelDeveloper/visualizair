import type { AttributeTable } from '../plugin/types.ts';
import { categoryColors, findColor, neighbour, packedColor, paletteColor } from '../style/color.ts';
import { scaleIndex } from '../style/columnPaint.ts';
import { valuesDomain } from '../style/domain.ts';
import { entry, scalePart } from '../style/legend.ts';
import type { FlightPaint, FlightTable, LegendEntry, LegendModel, ResolvedStyle } from '../types.ts';
import { EMPTY } from './columns.ts';
import type { LabelColumnInfo } from './types.ts';

/** With more values than this, the legend shows only those that occur. */
const SHOWN = 12;
const NO_LABEL = 'No label';

type Part = Pick<LabelColumnInfo, 'kind' | 'values'>;

/**
 * A colour for each value of a column, the same everywhere on the page: the one that people have chosen, else the next of the
 * palette that no other value has, then neighbours of these, then grey.
 */
export function labelColors(style: ResolvedStyle, { kind, values }: Part): Map<string | boolean, string> {
  const palette = categoryColors(style);
  if (kind === 'yesno') {
    return new Map([
      [true, palette[0]!],
      [false, palette[1]!],
    ]);
  }
  const chosen = new Map(
    values.map(({ id, color }) => [id, color === null ? null : findColor(style, color)]),
  );
  const taken = new Set(chosen.values());
  const ground = findColor(style, String(style.basemap.land)) ?? '#ffffff';
  const free = [...palette, ...palette.map((color) => neighbour(color, ground))].filter(
    (color) => !taken.has(color),
  );
  const grey = paletteColor(style, 'grey');
  return new Map([...chosen].map(([id, color]) => [id, color ?? free.shift() ?? grey]));
}

/** The first row of each flight in a table of attributes, by flight index; -1 without one. */
export function firstRows(table: AttributeTable, flights: number): Int32Array {
  const { flight } = table;
  const rows = new Int32Array(flights).fill(-1);
  for (let row = flight.length - 1; row >= 0; row--) rows[flight[row]!] = row;
  return rows;
}

/** The colours of flights by what people have said about them. */
export function labelPaint(
  style: ResolvedStyle,
  by: string,
  column: LabelColumnInfo,
  table: AttributeTable,
  flights: Pick<FlightTable, 'length'>,
): FlightPaint {
  const rows = firstRows(table, flights.length);
  const grey = paletteColor(style, 'grey');
  const ink = paletteColor(style, 'ink');
  const colors = new Int32Array(flights.length).fill(packedColor(grey));
  const unsettled = packedColor(ink);
  const none = { unit: '', ramp: null, entries: [] };
  /** The number of flights for which this holds, of all and of the visible ones. */
  const count = (visible: Uint8Array | null, has: (row: number) => boolean): [all: number, seen: number] => {
    let [all, seen] = [0, 0];
    for (let i = 0; i < rows.length; i++) {
      if (!has(rows[i]!)) continue;
      all += 1;
      if (!visible || visible[i] === 1) seen += 1;
    }
    return [all, seen];
  };
  const missing = (visible: Uint8Array | null) => entry(NO_LABEL, grey, count(visible, (row) => row < 0)[1]);
  const differ = (visible: Uint8Array | null, isEmpty: (row: number) => boolean): LegendEntry[] => {
    const [all, seen] = count(visible, (row) => row >= 0 && isEmpty(row));
    return all > 0 ? [entry(EMPTY, ink, seen)] : [];
  };

  if (column.kind === 'number') {
    const { numbers } = table.column('value') as { numbers: Float64Array };
    // The unit is that of the column, not that of the style.
    const scale = { ...style.scales.number!, unit: column.unit, factor: 1 };
    const domain = valuesDomain(numbers, scale);
    const ramp = scale.colors.map(packedColor);
    rows.forEach((row, i) => {
      if (row < 0) return;
      const value = numbers[row]!;
      colors[i] = Number.isNaN(value) ? unsettled : ramp[scaleIndex(value, domain, scale.type === 'log')]!;
    });
    const isEmpty = (row: number): boolean => Number.isNaN(numbers[row]!);
    const legend = (visible: Uint8Array | null) => ({
      ...{ by, title: column.title, ...scalePart(scale, domain) },
      entries: differ(visible, isEmpty),
      missing: missing(visible),
    });
    return { by, colors, legend };
  }

  const { values, codes } = table.column('value') as {
    values: (string | boolean | null)[];
    codes: Int32Array;
  };
  const byValue = labelColors(style, column);
  const byCode = values.map((value) =>
    value === null ? unsettled : packedColor(byValue.get(value) ?? grey),
  );
  rows.forEach((row, i) => {
    if (row >= 0) colors[i] = byCode[codes[row]!]!;
  });
  const listed: { value: string | boolean; title: string; retired: boolean }[] =
    column.kind === 'yesno'
      ? [
          { value: true, title: 'Yes', retired: false },
          { value: false, title: 'No', retired: false },
        ]
      : column.values.map(({ id, title, retired }) => ({ value: id, title, retired }));
  const legend = (visible: Uint8Array | null): Omit<LegendModel, 'rules'> => {
    const all = new Uint32Array(values.length);
    const seen = new Uint32Array(values.length);
    rows.forEach((row, i) => {
      if (row < 0) return;
      const code = codes[row]!;
      all[code]!++;
      if (!visible || visible[i] === 1) seen[code]!++;
    });
    const entries = listed.flatMap(({ value, title, retired }) => {
      const code = values.indexOf(value);
      const occurs = code >= 0 && all[code]! > 0;
      if (!occurs && (retired || listed.length > SHOWN)) return [];
      return [entry(title, byValue.get(value)!, code < 0 ? 0 : seen[code]!)];
    });
    const without = differ(visible, (row) => values[codes[row]!] === null);
    return {
      ...none,
      ...{ by, title: column.title, entries: [...entries, ...without], missing: missing(visible) },
    };
  };
  return { by, colors, legend };
}

/** As long as the labels are not there: nothing that could be taken for an answer. */
export function waitingPaint(style: ResolvedStyle, by: string, title: string, text: string, flights: number) {
  const grey = paletteColor(style, 'grey');
  const colors = new Int32Array(flights).fill(packedColor(grey));
  const legend = () => ({
    ...{ by, title, unit: '', ramp: null, entries: [] },
    missing: entry(text, grey),
  });
  return { by, colors, legend } satisfies FlightPaint;
}
