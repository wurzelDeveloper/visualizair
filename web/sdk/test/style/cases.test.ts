/** The same cases as in packages/visualizair/tests/test_style_cases.py. */
import { expect, test } from 'vitest';
import { flightAlpha } from '@visualizair/tracks';
import { scaleIndex } from '../../src/style/columnPaint.ts';
import { autoOpacity, flightColors, packedColor } from '../../src/style/index.ts';
import type { ResolvedScale, ResolvedStyle } from '../../src/types.ts';
import { builtIn, readShared, styleWith, tableOf } from './table.ts';

interface Case {
  name: string;
  tracks: Partial<ResolvedStyle['tracks']>;
  scales?: Record<string, Partial<ResolvedScale>>;
  flights: Record<string, string | number | boolean | null>[];
  expected: [color: string | null, opacity: number][];
}
interface Shared {
  cases: Case[];
  auto_opacity: [number, number][];
  scale_index: { value: number; domain: [number, number]; log: boolean; index: number }[];
}
const { cases, auto_opacity: autoCases, scale_index: indexCases } = readShared<Shared>('style_cases.json');
/** Of all tracks, unless a case has another one. */
const OPACITY = 0.15;

/** The texture holds the opacity only where a rule names one; everywhere else that of the layer counts. */
function bytesOf([color, opacity]: [string | null, number], ofLayer: number): number[] {
  if (opacity === 0) return [0, 0, 0, 0];
  const hasRule = opacity !== ofLayer;
  const alpha = flightAlpha(hasRule ? opacity : 1, color !== null, hasRule);
  if (color === null) return [0, 0, 0, alpha];
  const [scale, number] = color.split(' ');
  const hex = color.startsWith('#') ? color : builtIn.dark.scales[scale!]!.colors[Number(number)]!;
  const packed = packedColor(hex);
  return [packed >> 16, (packed >> 8) & 255, packed & 255, alpha];
}

test.each(cases)('$name', ({ tracks, scales = {}, flights, expected }) => {
  const merged = Object.fromEntries(
    Object.entries(scales).map(([name, changes]) => [
      name,
      { ...(builtIn.dark.scales[name] ?? builtIn.dark.scales.number), ...changes },
    ]),
  );
  const visible = new Uint8Array(flights.length).fill(1);
  const colors = flightColors(styleWith(tracks, merged), {}, tableOf(flights), visible, []);
  const seen = expected.map((_, i) => [...colors.subarray(4 * i, 4 * i + 4)]);
  const { opacity = OPACITY } = tracks;
  const drawn = seen.filter((bytes) => bytes[3] !== 0).length;
  const ofLayer = opacity === 'auto' ? autoOpacity(drawn) : opacity;
  expect(seen).toEqual(expected.map((entry) => bytesOf(entry, ofLayer)));
});

test.each(autoCases)('the automatic opacity of %i flights is %f', (flights, opacity) => {
  expect(autoOpacity(flights)).toBeCloseTo(opacity, 3);
});

test.each(indexCases)('$value on $domain, log: $log', ({ value, domain, log, index }) => {
  expect(scaleIndex(value, domain, log)).toBe(index);
});

test('the built-in style brings what results of analyses need', () => {
  for (const { scales, plugins } of [builtIn.dark, builtIn.light]) {
    expect(scales.density!.type).toBe('log');
    for (const name of ['viridis', 'magma', 'inferno', 'plasma'])
      expect(scales[name]!.colors).toHaveLength(256);
    expect(plugins).toEqual({});
  }
});
