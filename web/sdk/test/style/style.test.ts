import { flightAlpha } from '@visualizair/tracks';
import { describe, expect, test } from 'vitest';
import {
  cssVariables,
  flightColors,
  legend,
  relevantProblems,
  trackLook,
  trackRamp,
} from '../../src/style/index.ts';
import { lessSaturated, neighbour } from '../../src/style/color.ts';
import type { StyleProblem } from '../../src/types.ts';
import { flightsOf } from '../table.ts';
import { builtIn, columnTable, styleWith, tableOf } from './table.ts';
import { atMost } from '../speed';

const FT = 0.3048;
const { dark, light } = builtIn;

/** Flights with the given highest altitudes in feet, all from the ground, one per minute from 2026-09-18. */
function climbs(...feet: (number | null)[]) {
  return tableOf(
    feet.map((altitude, i) => ({
      callsign: `DLH${i}`,
      start: 1789689600 + 60 * i,
      end: 1789689600 + 60 * i + 3600,
      altitude_min_m: altitude === null ? null : 25 * FT,
      altitude_max_m: altitude === null ? null : altitude * FT,
    })),
  );
}

describe('flightColors', () => {
  const flights = tableOf([{ kind: 'flight' }, { kind: 'flight' }, { kind: 'ground' }]);
  const alphas = (colors: Uint8Array) => [colors[3], colors[7], colors[11]];
  const all = new Uint8Array(3).fill(1);

  test('fills whole rows of the texture', () => {
    expect(flightColors(dark, {}, flights, all, []).length).toBe(4096);
    expect(flightColors(dark, {}, columnTable(0, {}), new Uint8Array(0), []).length).toBe(4096);
    expect(flightColors(dark, {}, columnTable(1025, {}), new Uint8Array(1025), []).length).toBe(8192);
  });

  test('the filter hides, the selection dims all others', () => {
    const style = styleWith({ dimmed: { opacity: 0.5 } });
    const [full, half] = [flightAlpha(1, false), flightAlpha(0.5, false)];
    expect(alphas(flightColors(style, {}, flights, Uint8Array.of(1, 0, 1), []))).toEqual([full, 0, full]);
    expect(alphas(flightColors(style, {}, flights, all, [1]))).toEqual([half, full, half]);
  });

  test('the selection dims flights with a rule too', () => {
    const rules = [{ when: { kind: 'ground' }, opacity: 0.4 }];
    const colors = flightColors(styleWith({ rules, dimmed: { opacity: 0.5 } }), {}, flights, all, [1]);
    expect(alphas(colors)[2]).toBe(flightAlpha(0.2, false, true));
  });

  test('another opacity of all tracks needs no other texture, except that zero hides them', () => {
    expect(flightColors(dark, { opacity: 0.3 }, flights, all, [])).toEqual(
      flightColors(dark, { opacity: 'auto' }, flights, all, []),
    );
    expect(alphas(flightColors(dark, { opacity: 0 }, flights, all, []))).toEqual([0, 0, 0]);
  });

  test('a control of the page beats plain values but not the rules', () => {
    const style = styleWith({ rules: [{ when: { kind: 'ground' }, color: '#ff0000', opacity: 1 }] });
    const colors = flightColors(style, { color: '#0000ff', opacity: 0.5 }, flights, all, []);
    expect([...colors.subarray(0, 4)]).toEqual([0, 0, 255, flightAlpha(1, true)]);
    expect([...colors.subarray(8, 12)]).toEqual([255, 0, 0, flightAlpha(1, true, true)]);
    expect(trackLook(style, { opacity: 0.5 }).opacity).toBe(0.5);
    expect(trackLook(styleWith({ opacity: 0.2 }), { opacity: 'auto' }).opacity).toBe('auto');
  });

  test('palette names in overrides follow the mode', () => {
    const overrides = { color: { by: 'kind', values: { ground: 'orange' }, other: 'grey' } };
    const orange = (style: typeof dark) => [
      ...flightColors(style, overrides, flights, all, []).subarray(8, 11),
    ];
    expect(orange(dark)).toEqual([0xef, 0x8a, 0x4c]);
    expect(orange(light)).toEqual([0xa0, 0x43, 0x00]);
  });
});

describe('overrides from an old or foreign session', () => {
  test.each([
    [{ color: 'url(evil)' }],
    [{ color: 7 }],
    [{ color: null }],
    [{ color: {} }],
    [{ opacity: 5, width: -1 }],
    [{ opacity: NaN, width: '3' }],
  ])('%o changes nothing', (overrides) => {
    expect(trackLook(dark, overrides as never)).toEqual(trackLook(dark, {}));
  });

  test('an unknown scale is left out', () => {
    const look = trackLook(dark, { color: { by: 'speed', scale: '__proto__' } });
    expect(look.color).toEqual({ by: 'speed' });
    expect(trackRamp(dark, { color: { by: 'speed', scale: 'toString' } }, null)?.by).toBe('speed');
  });
});

describe('trackRamp', () => {
  test('has the colours and the range of the style', () => {
    const ramp = trackRamp(dark, { color: { by: 'speed' } }, null)!;
    expect(ramp.colors.length).toBe(1024);
    expect([...ramp.colors.subarray(1020)]).toEqual([0x38, 0x70, 0xb4, 255]);
    expect(ramp.domain[1]).toBeCloseTo((550 * 1852) / 3600);
    expect(ramp.missing).toEqual([0x76, 0x7c, 0x83]);
    expect(ramp.log).toBe(false);
  });

  test('is null if every flight has one colour', () => {
    expect(trackRamp(dark, { color: '#ff0000' }, null)).toBeNull();
    expect(trackRamp(dark, { color: { by: 'kind' } }, null)).toBeNull();
  });

  test.each([
    ['approaches cut at 10,000 ft', Array.from({ length: 300 }, (_, i) => 7000 + 10 * i), 10000],
    ['a whole country', Array.from({ length: 300 }, (_, i) => 5000 + 121 * i), 41000],
    ['three wrong altitudes in 400', [99000, 99000, 99000, ...Array<number>(400).fill(39000)], 39000],
    ['one flight', [3300], 3300],
  ])('altitude follows the data: %s', (_name, feet, top) => {
    const { domain } = trackRamp(dark, {}, climbs(...feet))!;
    expect(domain[0]).toBe(0);
    expect(domain[1] / FT).toBeCloseTo(top, 3);
  });

  test('without any altitude there is still a usable range', () => {
    const { domain } = trackRamp(dark, {}, climbs(null, null))!;
    expect(domain[1]).toBeGreaterThan(domain[0]);
  });

  test('time covers the whole dataset', () => {
    expect(trackRamp(dark, { color: { by: 'time' } }, climbs(1000, 1000))!.domain).toEqual([
      1789689600, 1789693260,
    ]);
  });
});

describe('legend', () => {
  test('a scale has round ticks in its unit and a colour for unknown', () => {
    const model = legend(dark, {}, climbs(...Array<number>(100).fill(10000)));
    expect(model).toMatchObject({ by: 'altitude', title: 'Altitude', unit: 'ft', entries: [] });
    expect(model.ramp!.ticks.map((tick) => tick.label)).toEqual([
      '0',
      '2,000',
      '4,000',
      '6,000',
      '8,000',
      '10,000',
    ]);
    expect(model.ramp!.ticks.map((tick) => tick.at)).toEqual(
      [0, 0.2, 0.4, 0.6, 0.8, 1].map((at) => expect.closeTo(at)),
    );
    expect(model.missing).toMatchObject({ label: 'No value', color: '#767c83' });
  });

  test('columns of the engine are shown in units that people use', () => {
    const long = { duration_s: 6000, distance_km: 800, points: 9 };
    const short = { duration_s: 0, distance_km: 0, points: 0 };
    const flights = tableOf([...Array<typeof long>(100).fill(short), ...Array<typeof long>(100).fill(long)]);
    const shown = (by: string) => {
      const { unit, ramp } = legend(dark, { color: { by } }, flights);
      const last = ramp!.ticks.at(-1)!;
      return [unit, last.label, last.at];
    };
    expect(shown('duration_s')).toEqual(['min', '100', expect.closeTo(1)]);
    expect(shown('distance_km')).toEqual(['km', '800', expect.closeTo(1)]);
    expect(shown('points')[0]).toBe('');
  });

  test('ticks of a scale with two directions include 0', () => {
    const { ramp } = legend(dark, { color: { by: 'vertical_rate' } }, climbs(1000));
    expect(ramp!.ticks.map((tick) => tick.label)).toEqual(['-2,000', '0', '2,000']);
    expect(ramp!.ticks[1]!.at).toBeCloseTo(0.5);
  });

  test('times are UTC', () => {
    const { ramp, unit } = legend(dark, { color: { by: 'time' } }, climbs(1000));
    expect(unit).toBe('UTC');
    expect(ramp!.ticks.map((tick) => tick.label)).toEqual(['00:00', '00:30', '01:00']);
  });

  test('a log scale has powers of ten', () => {
    const scale = { ...dark.scales.number!, type: 'log', domain: [1, 1000] };
    const style = styleWith({ color: { by: 'points', scale: 'number' } }, { number: scale });
    const { ramp } = legend(style, {}, tableOf([{ points: 5 }]));
    expect(ramp!.ticks.map((tick) => tick.label)).toEqual(['1', '10', '100', '1,000']);
  });

  test('values with their counts, and what is left', () => {
    const flights = tableOf([
      { rules: 'IFR' },
      { rules: 'IFR' },
      { rules: 'VFR' },
      { rules: 'Y' },
      { rules: null },
    ]);
    const color = { by: 'rules', values: { VFR: 'orange', IFR: 'blue', Z: 'green' }, other: 'grey' };
    const { entries, ramp, missing } = legend(dark, { color }, flights);
    expect(ramp).toBeNull();
    expect(missing).toMatchObject({ label: 'No value', color: '#8b9198', count: 1 });
    expect(entries.map((entry) => [entry.label, entry.color, entry.count])).toEqual([
      ['VFR', '#ef8a4c', 1],
      ['IFR', '#5b9ff5', 2],
      ['Z', '#74dcd0', 0],
      ['Y', '#8b9198', 1],
    ]);
  });

  test('more values than colours share a line, which does not contain those without a value', () => {
    const flights = tableOf([...'AABCDEFG', '', null].map((rules) => ({ rules })));
    const { entries, missing } = legend(dark, { color: { by: 'rules' } }, flights);
    expect(entries.map((entry) => [entry.label, entry.count])).toEqual([
      ...[['A', 2] as const, ['B', 1] as const, ['C', 1] as const, ['D', 1] as const, ['E', 1] as const],
      ['2 other values', 2],
    ]);
    expect(missing!.count).toBe(2);
  });

  test('counts only the flights that pass the filter, and keeps every line', () => {
    const flights = tableOf([{ rules: 'IFR' }, { rules: 'IFR' }, { rules: 'VFR' }, { rules: null }]);
    const style = styleWith({ rules: [{ when: { rules: 'VFR' }, opacity: 1 }] });
    const model = legend(style, { color: { by: 'rules' } }, flights, Uint8Array.of(1, 0, 0, 1));
    expect(model.entries.map((entry) => [entry.label, entry.count])).toEqual([
      ['IFR', 1],
      ['VFR', 0],
    ]);
    expect([model.missing!.count, model.rules[0]!.count]).toEqual([1, 0]);
  });

  test('yes and no as in the filters', () => {
    const flights = tableOf([{ military: true }, { military: false }, { military: false }]);
    const { entries } = legend(dark, { color: { by: 'military' } }, flights);
    expect(entries.map((entry) => entry.label)).toEqual(['No', 'Yes']);
  });

  test('ticks have as many digits as tell them apart', () => {
    const values = Array.from({ length: 200 }, (_, i) => 12_345 + (i % 2) * 0.05);
    const { ramp } = legend(dark, { color: { by: 'x' } }, tableOf(values.map((x) => ({ x }))));
    const labels = ramp!.ticks.map((tick) => tick.label);
    expect(new Set(labels).size).toBe(labels.length);
    expect(labels).toContain('12,345.02');
  });

  test.each([
    ['time', /^0[23]:\d\d$/],
    ['date', /^2026-09-18$/],
  ] as const)('a column of the source with moments of the kind "%s" is shown as such', (kind, label) => {
    const first = 1789689600;
    const seen = Float64Array.from({ length: 100 }, (_, i) => first + (i % 2) * 6 * 3600);
    const flights = columnTable(100, { seen }, { seen: kind });
    const { unit, ramp } = legend(dark, { color: { by: 'seen' } }, flights);
    expect(unit).toBe('UTC');
    expect(ramp!.ticks[1]!.label).toMatch(label);
  });

  test('a column the dataset lacks is named', () => {
    const model = legend(dark, { color: { by: 'classification' } }, tableOf([{ kind: 'flight' }]));
    expect(model.missing?.label).toBe('Not in this recording');
  });

  test('rules that apply, with what they do', () => {
    const style = styleWith({
      rules: [
        { when: { callsign: 'DLH*', altitude_max_m: { max: 1500 } }, color: '#ff0000' },
        { when: { callsign: ['DLH0', 'DLH1'] }, show: false },
        { when: { callsign: 'BAW*' }, color: '#00ff00' },
        { when: { classification: 'VFR' }, color: '#00ff00' },
      ],
    });
    expect(legend(style, {}, climbs(1000, 2000, 30000)).rules).toEqual([
      { label: 'callsign DLH*, altitude_max_m up to 1,500', color: '#ff0000', count: 2, hidden: false },
      { label: 'callsign DLH0 or DLH1', color: null, count: 2, hidden: true },
    ]);
  });
});

test('works on the table that the SDK makes from Arrow', () => {
  const flights = flightsOf({
    classification: ['VFR', 'IFR', null],
    altitude_max_m: [300, null, 9000],
    military: [true, false, null],
  });
  const visible = new Uint8Array(3).fill(1);
  const style = styleWith({
    color: { by: 'classification', values: { VFR: '#ff0000' }, other: '#777777' },
    rules: [{ when: { altitude_max_m: { min: 5000 }, military: true }, show: false }],
  });
  const colors = flightColors(style, {}, flights, visible, []);
  expect([colors[0], colors[4], colors[8]]).toEqual([255, 0x77, 0x77]);
  const byNumber = flightColors(style, { color: { by: 'altitude_max_m' } }, flights, visible, []);
  expect([...byNumber.subarray(4, 7)]).toEqual([0x76, 0x7c, 0x83]); // no altitude: the colour for missing values
});

test('CSS variables: page and palette do not collide', () => {
  const variables = cssVariables(dark);
  expect(variables['--vz-text']).toBe('#e3e8ed');
  expect(variables['--vz-text-muted']).toBe('#9aa5b0');
  expect(variables['--vz-font-size']).toBe('13px');
  expect(variables['--vz-color-orange']).toBe('#ef8a4c');
  expect(Object.keys(variables)).toHaveLength(
    Object.keys({ ...dark.page }).length + Object.keys(dark.palette).length,
  );
});

test('a note about a column goes away when the dataset has it', () => {
  const note = (column?: string): StyleProblem => ({
    line: 1,
    path: '',
    message: '',
    severity: 'note',
    column,
  });
  const flights = tableOf([{ classification: 'VFR' }]);
  expect(relevantProblems([note('classification'), note('clas'), note()], flights)).toHaveLength(2);
  expect(relevantProblems([note('classification')], null)).toHaveLength(1);
});

test('a year of flights with three rules is coloured in a moment', () => {
  const n = 157_684;
  const flights = columnTable(n, {
    callsign: Array.from({ length: n }, (_, i) => (i % 20 ? `DLH${i % 997}` : null)),
    typecode: Array.from({ length: n }, (_, i) => ['A320', 'B738', 'C172', 'E190', null][i % 5]!),
    altitude_max_m: Float32Array.from({ length: n }, (_, i) => (i % 100 ? i % 12000 : NaN)),
  });
  const style = styleWith({
    color: { by: 'typecode' },
    rules: [
      { when: { callsign: 'DLH*' }, color: '#ffd400', opacity: 0.5 },
      { when: { altitude_max_m: { max: 1500 } }, opacity: 0.03 },
      { when: { typecode: ['C1*', 'DV20'] }, color: '#ff0000' },
    ],
  });
  const visible = new Uint8Array(n).fill(1);
  const run = () => {
    const start = performance.now();
    flightColors(style, {}, flights, visible, [5]);
    return performance.now() - start;
  };
  const times = Array.from({ length: 15 }, run).sort((a, b) => a - b);
  console.log(
    `157,684 flights, three rules: ${times[7]!.toFixed(1)} ms median, ${times[14]!.toFixed(1)} ms slowest`,
  );
  expect(times[7]).toBeLessThan(atMost(30));
});

describe('a colour with less saturation', () => {
  const channels = (hex: string) => [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16));

  test('keeps its hue: the strongest channel stays the strongest, and nothing else changes at the ends', () => {
    expect(lessSaturated('#808080', 0.6)).toBe('#808080');
    for (const color of [...Object.values(dark.procedures.kinds), ...Object.values(light.procedures.kinds)]) {
      expect(lessSaturated(color, 1)).toBe(color);
      const [before, after] = [channels(color), channels(lessSaturated(color, 0.6))];
      const order = (values: number[]) => [0, 1, 2].sort((a, b) => values[a]! - values[b]!);
      const range = (values: number[]) => Math.max(...values) - Math.min(...values);
      expect(order(after)).toEqual(order(before));
      expect(range(after)).toBeLessThan(0.8 * range(before));
      expect(range(after)).toBeGreaterThan(0.3 * range(before));
      const grey = new Set(channels(lessSaturated(color, 0)));
      expect(Math.max(...grey) - Math.min(...grey)).toBeLessThanOrEqual(1);
    }
  });
});

describe('the colour of what belongs to a line without being it', () => {
  /** As in packages/visualizair/tests/test_style_colors.py: nobody, or people without red or green receptors. */
  const VISION = [
    [1, 0, 0, 0, 1, 0, 0, 0, 1],
    [0.152286, 1.052583, -0.204868, 0.114503, 0.786281, 0.099216, -0.003882, -0.048116, 1.051998],
    [0.367322, 0.860646, -0.227968, 0.280085, 0.672501, 0.047413, -0.01182, 0.04294, 0.968881],
  ];
  const seen = (hex: string, eyes: number[]): number[] => {
    const light = [1, 3, 5].map((at) => {
      const value = Number.parseInt(hex.slice(at, at + 2), 16) / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    });
    const [r, g, b] = [0, 3, 6].map((row) =>
      Math.min(
        1,
        Math.max(
          0,
          light.reduce((sum, value, i) => sum + eyes[row + i]! * value, 0),
        ),
      ),
    ) as [number, number, number];
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [
      0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
      1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
    ].map((value) => 100 * value);
  };
  /** 2 is the least that one sees side by side. */
  const difference = (a: string, b: string): number =>
    Math.min(
      ...VISION.map((eyes) => {
        const [one, other] = [seen(a, eyes), seen(b, eyes)];
        return Math.hypot(...one.map((value, i) => value - other[i]!));
      }),
    );

  /** As defined by the WCAG. */
  const contrast = (a: string, b: string): number => {
    const [one, other] = [a, b].map((hex) =>
      [0.2126, 0.7152, 0.0722].reduce((sum, share, i) => {
        const value = Number.parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16) / 255;
        return sum + share * (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
      }, 0.05),
    ) as [number, number];
    return Math.max(one, other) / Math.min(one, other);
  };

  test.each([
    ['dark', dark],
    ['light', light],
  ] as const)(
    'can be told from the lines and shows on the map, also with colour blindness: %s',
    (_, style) => {
      const land = String(style.basemap.land);
      const { kinds } = style.procedures;
      // Only these have holding patterns.
      for (const kind of ['sid', 'star', 'approach']) {
        const color = neighbour(kinds[kind]!, land);
        expect(difference(color, kinds[kind]!), kind).toBeGreaterThan(6);
        expect(difference(color, lessSaturated(kinds[kind]!, 0.7)), kind).toBeGreaterThan(6);
        for (const other of Object.keys(kinds))
          if (other !== kind)
            expect(difference(color, kinds[other]!), `${kind}, ${other}`).toBeGreaterThan(6);
        expect(contrast(color, land), kind).toBeGreaterThan(3);
      }
    },
  );

  test('is another one for any colour, on any ground', () => {
    for (const ground of ['#000000', '#181c22', '#808080', '#f5f4f0', '#ffffff'])
      for (const color of [
        '#000000',
        '#444444',
        '#808080',
        '#cccccc',
        '#ffffff',
        '#ff0000',
        '#00ff00',
        '#0000ff',
      ]) {
        const found = neighbour(color, ground);
        expect(difference(found, color), `${color} on ${ground}`).toBeGreaterThan(4);
        // Very dark colours differ in numbers and look the same. Another hue is seen without that.
        const isSeen = contrast(found, color) >= 1.3 || difference(found, color) > 10;
        expect(isSeen, `${found} beside ${color} on ${ground}`).toBe(true);
      }
  });
});
