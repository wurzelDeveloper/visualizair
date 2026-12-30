import { describe, expect, it } from 'vitest';
import { tableColumns } from '../../src/flightLabels/columns.ts';
import { labelColors, labelPaint, waitingPaint } from '../../src/flightLabels/paint.ts';
import { LabelRows } from '../../src/flightLabels/rows.ts';
import type { LabelColumnInfo, LabelRow } from '../../src/flightLabels/types.ts';
import { LoadedAttributes } from '../../src/plugin/attributeTable.ts';
import { flightColors, legend, packedColor } from '../../src/style/index.ts';
import type { ResolvedStyle } from '../../src/types.ts';
import { style } from '../plugin/results.ts';
import { arrowBytes, flightsOf } from '../table.ts';
import { columnInfo, row } from './server.ts';

const flights = flightsOf({ flight_id: [10, 20, 30, 40, 50] });
const NONE = { flight_id: [0], place: [0], people: [0], blind: [0], labelled_at: [0], carried: [false] };
const EMPTY = LabelRows.read(arrowBytes({ ...NONE, value: ['x'], agreement: ['x'], how: ['x'] })).with(
  [0],
  [],
);
const BY = 'labels.eddh.rules';

const paintOf = (column: LabelColumnInfo, rows: LabelRow[]) => {
  const source = EMPTY.with(
    rows.map(({ flightId }) => flightId),
    rows,
  );
  const about = { title: column.title, notes: [], columns: tableColumns(column), info: null };
  return labelPaint(style, BY, column, new LoadedAttributes(about, source, flights), flights);
};
const hexOf = (colors: Int32Array) => [...colors].map((color) => `#${color.toString(16).padStart(6, '0')}`);
const { palette } = style as ResolvedStyle & { palette: Record<string, string> };

describe('the colours of values', () => {
  it('are the chosen ones, and otherwise different ones that nobody has chosen', () => {
    const titles = Array.from({ length: 12 }, (_, i) => `V${i}`);
    const column = columnInfo('rules', 'choice', titles);
    column.values[1]!.color = 'blue';
    column.values[2]!.color = '#123456';
    column.values[3]!.color = 'no such colour';
    const colors = labelColors(style, column);
    expect(colors.get('v1')).toBe(palette.blue);
    expect(colors.get('v2')).toBe('#123456');
    const others = [...colors].filter(([id]) => id !== 'v1' && id !== 'v2').map(([, color]) => color);
    expect(others).not.toContain(palette.blue);
    expect(new Set(others.slice(0, 9)).size).toBe(9);
    // More than there are colours: grey, and not a colour that already means something.
    expect(others.at(-1)).toBe(palette.grey);
  });
});

describe('the tracks', () => {
  const column = columnInfo('rules', 'choice', ['VFR', 'IFR', 'Old', 'Older']);
  column.values[2]!.retired = true;
  column.values[3]!.retired = true;
  const rows = [row(10, 'vfr'), row(20, null), row(30, 'old'), row(50, 'vfr')];

  it('have the colour of the label, and the legend counts them with their names', () => {
    const paint = paintOf(column, rows);
    const colors = labelColors(style, column);
    expect(hexOf(paint.colors)).toEqual([
      ...[colors.get('vfr'), palette.ink, colors.get('old'), palette.grey, colors.get('vfr')],
    ]);
    const model = paint.legend(Uint8Array.from([1, 1, 1, 1, 0]));
    expect(model.title).toBe('Rules');
    expect(model.entries.map(({ label, count }) => [label, count])).toEqual([
      ['VFR', 1],
      ['IFR', 0],
      ['Old', 1],
      ['People differ or unclear', 1],
    ]);
    expect(model.missing).toMatchObject({ label: 'No label', count: 1 });
  });

  it('follow a rule of the style file all the same', () => {
    const rules = [{ when: {}, opacity: 0.5 }];
    const ruled = { ...style, tracks: { ...style.tracks, rules } } as ResolvedStyle;
    const paint = paintOf(column, rows);
    const visible = new Uint8Array(5).fill(1);
    const bytes = flightColors(ruled, { color: { by: BY } }, flights, visible, [], paint);
    const [red, green, blue] = bytes;
    expect((red! << 16) | (green! << 8) | blue!).toBe(packedColor(labelColors(style, column).get('vfr')!));
    expect(legend(ruled, { color: { by: BY } }, flights, null, paint).rules).toHaveLength(1);
  });

  it('are coloured by yes and no, and by numbers with the unit of the column', () => {
    const yesno = paintOf(columnInfo('heavy', 'yesno'), [row(10, true), row(20, false)]);
    expect(yesno.legend(null).entries.map(({ label, count }) => [label, count])).toEqual([
      ['Yes', 1],
      ['No', 1],
    ]);
    const wind = columnInfo('wind', 'number', [], { unit: 'kt' });
    const numbers = paintOf(wind, [row(10, 0), row(20, 50), row(30, 100), row(40, null)]);
    const model = numbers.legend(null);
    expect(model.unit).toBe('kt');
    expect(model.ramp!.ticks[0]!.label).toBe('0');
    expect(model.entries.map(({ label }) => label)).toEqual(['People differ or unclear']);
    expect(numbers.colors[0]).toBe(packedColor(style.scales.number!.colors[0]!));
    expect(hexOf(numbers.colors)[4]).toBe(palette.grey);
  });

  it('are grey as long as the labels are not there, and the legend says why', () => {
    const paint = waitingPaint(style, BY, 'Rules', 'The labels are loading', 5);
    expect(new Set(hexOf(paint.colors))).toEqual(new Set([palette.grey]));
    expect(paint.legend().missing.label).toBe('The labels are loading');
  });
});
