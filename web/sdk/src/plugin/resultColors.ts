import type { FlightTable, ResolvedScale, ResolvedStyle } from '../types.ts';
import { isMissing } from '../style/categories.ts';
import { categoryColors, packedColor, paletteColor } from '../style/color.ts';
import { type ColumnPaint, scaleIndex } from '../style/columnPaint.ts';
import { legend } from '../style/index.ts';
import { shortLabel } from '../style/legend.ts';
import type { ColorSpec, LayerLegend, LayerLegendEntry } from './types.ts';
import type { ArrowResultTable } from './resultTable.ts';

type ByColumn = Extract<ColorSpec, { by: string }>;

/** For a scale that this style does not have; every style has it. */
const ANY_SCALE = 'number';
/** The part of its largest value that a logarithmic scale without an own beginning still shows. */
const LOG_RANGE = 1e-4;

/** One colour per row, 0xrrggbb. */
export function rowColors(style: ResolvedStyle, spec: ColorSpec, table: ArrowResultTable): Uint32Array {
  const colors = new Uint32Array(table.numRows);
  if ('color' in spec) return colors.fill(packedColor(paletteColor(style, spec.color)));
  const paint = paintOf(style, spec, table);
  if (paint.kind === 'values') {
    const byText = new Map([...paint.colors].map(([text, hex]) => [text, packedColor(hex)]));
    const other = packedColor(paint.other);
    const values = table.asFlights().column(spec.by)!;
    for (let row = 0; row < colors.length; row++) {
      const value = values[row];
      colors[row] = isMissing(value) ? other : (byText.get(String(value)) ?? other);
    }
    return colors;
  }
  const { scale, domain } = paint;
  const ramp = scale.colors.map(packedColor);
  const missing = packedColor(scale.missing);
  const values = table.numbers(spec.by);
  const isLog = scale.type === 'log';
  for (let row = 0; row < colors.length; row++) {
    const value = values[row]!;
    // A logarithm has no place for less than nothing. Zero is where the scale begins.
    const has = value === value && !(isLog && value < 0);
    colors[row] = has ? ramp[scaleIndex(value, domain, isLog)]! : missing;
  }
  return colors;
}

/** RGBA for the layers of deck.gl. */
export function colorBytes(colors: Uint32Array): Uint8Array {
  const bytes = new Uint8Array(4 * colors.length);
  for (let i = 0; i < colors.length; i++) {
    const color = colors[i]!;
    bytes[4 * i] = color >> 16;
    bytes[4 * i + 1] = color >> 8;
    bytes[4 * i + 2] = color;
    bytes[4 * i + 3] = 255;
  }
  return bytes;
}

/** The same legend as that of the tracks, with the title and the unit of the column. */
export function layerLegend(
  style: ResolvedStyle,
  spec: ColorSpec,
  table: ArrowResultTable,
  title: string,
  /** Column that gives the area of the circles. */
  sizeBy: string | null = null,
): LayerLegend {
  const titleOf = (name: string) => table.info.columns.find((entry) => entry.name === name)?.title ?? name;
  const size = sizeBy === null ? null : titleOf(sizeBy);
  const none = { unit: '', ramp: null, entries: [], missing: null, rules: [], isLog: false, size };
  if ('color' in spec)
    return { ...none, by: null, title, entries: [entry(title, paletteColor(style, spec.color))] };
  const paint = paintOf(style, spec, table);
  const column = table.info.columns.find(({ name }) => name === spec.by);
  const { tracks, scales } = style;
  const color =
    paint.kind === 'values'
      ? { by: spec.by, values: Object.fromEntries(paint.colors), other: paint.other }
      : { by: COLUMN, scale: COLUMN };
  const model = legend(
    {
      ...style,
      scales:
        paint.kind === 'scale' ? { ...scales, [COLUMN]: { ...paint.scale, domain: paint.domain } } : scales,
      tracks: { ...tracks, color, rules: [] },
    },
    {},
    paint.kind === 'scale' ? renamed(table.asFlights(), spec.by) : table.asFlights(),
  );
  // The unit of a moment is the time zone.
  const named = { by: spec.by, title: titleOf(spec.by), unit: column?.unit || model.unit };
  if (paint.kind === 'values')
    return { ...none, ...model, ...named, entries: inOrder(model.entries, [...paint.colors.keys()]) };
  const { scale, domain } = paint;
  const values = table.numbers(spec.by);
  const [low, high] = range(values);
  // Colours for numbers that nothing has would say something wrong.
  if (low > high) return { ...none, ...named, entries: [entry('No values', scale.missing, values.length)] };
  const isLog = scale.type === 'log';
  const below = isLog ? values.reduce((sum, value) => sum + (value < 0 ? 1 : 0), 0) : 0;
  const ramp = {
    ...model.ramp!,
    ticks: withEnds(model.ramp!.ticks, domain, low < domain[0], high > domain[1]),
  };
  const entries = below > 0 ? [entry('Below 0', scale.missing, below)] : [];
  return { ...none, ...model, ...named, ramp, entries, isLog };
}

const entry = (label: string, color: string, count: number | null = null): LayerLegendEntry => ({
  ...{ label, color, count, hidden: false },
});

/** In an object, texts such as "10" come first, whatever order they were put in. */
function inOrder(entries: LayerLegendEntry[], values: string[]): LayerLegendEntry[] {
  const given = Object.keys(Object.fromEntries(values.map((value) => [value, 0])));
  return [...values.map((value) => entries[given.indexOf(value)]!), ...entries.slice(values.length)];
}

/** Labels such as "≤ 0.0373" are longer than those of other ticks. */
const END_DISTANCE = 0.3;

/** Where the data go on beyond an end of the scale, all of the rest has the colour of the end. The legend says so. */
function withEnds(
  ticks: { at: number; label: string }[],
  domain: [number, number],
  isBelow: boolean,
  isAbove: boolean,
): { at: number; label: string }[] {
  const end = (at: 0 | 1, sign: string) => ({
    at,
    // A moment has its label already.
    label: `${sign} ${ticks.find((tick) => tick.at === at)?.label ?? shortLabel(domain[at])}`,
  });
  return [
    ...(isBelow ? [end(0, '≤')] : []),
    ...ticks.filter(({ at }) => !(isBelow && at < END_DISTANCE) && !(isAbove && at > 1 - END_DISTANCE)),
    ...(isAbove ? [end(1, '≥')] : []),
  ];
}

/** `legend` treats some names of the flight table in a special way; a column of a result may have the same name. */
const COLUMN = 'column of a result';

const renamed = (table: FlightTable, name: string): FlightTable => ({
  ...table,
  columns: [COLUMN],
  column: (wanted) => (wanted === COLUMN ? table.column(name) : null),
  kind: () => table.kind(name),
});

function paintOf(
  style: ResolvedStyle,
  spec: ByColumn,
  table: ArrowResultTable,
): Exclude<ColumnPaint, { kind: 'absent' }> {
  const { by } = spec;
  const values = table.asFlights().column(by);
  if (!values) throw new Error(`The table "${table.info.name}" has no column "${by}" for the colour`);
  if (!ArrayBuffer.isView(values)) {
    const palette = categoryColors(style);
    // More values than colours: the rest are "other", because the same colour twice would say something wrong.
    const colors = (spec.values ?? [])
      .slice(0, palette.length)
      .map((value, i) => [value, palette[i]!] as const);
    return { kind: 'values', colors: new Map(colors), other: paletteColor(style, 'grey') };
  }
  const named = spec.scale === null ? undefined : style.scales[spec.scale];
  const base = named ?? style.scales[ANY_SCALE]!;
  const scale: ResolvedScale = {
    ...base,
    colors: !named && spec.colors?.length ? stretched(spec.colors) : base.colors,
    type: spec.type ?? base.type,
    // The values are in the unit of the column, whatever the scale is made for.
    unit: table.asFlights().kind(by) === 'time' ? 'UTC' : '',
    factor: 1,
  };
  return { kind: 'scale', scale, domain: usable(spec.domain ?? range(values), scale.type), toSi: 1 };
}

function stretched(colors: string[]): string[] {
  const steps = 256;
  return Array.from(
    { length: steps },
    (_, i) => colors[Math.round((i / (steps - 1)) * (colors.length - 1))]!,
  );
}

/** From infinity to minus infinity if there are no values. */
function range(values: ArrayLike<number>): [number, number] {
  let low = Infinity;
  let high = -Infinity;
  for (let i = 0; i < values.length; i++) {
    if (values[i]! < low) low = values[i]!;
    if (values[i]! > high) high = values[i]!;
  }
  return [low, high];
}

/** A logarithm needs a beginning above zero, and every scale an end above its beginning. */
function usable([low, high]: [number, number], type: 'linear' | 'log'): [number, number] {
  if (low > high) return usable([0, 1], type);
  if (type === 'linear') return low < high ? [low, high] : [low, low + 1];
  if (!(high > 0)) return [1, 10];
  const start = low > 0 ? low : high * LOG_RANGE;
  return start < high ? [start, high] : [start, start * 10];
}
