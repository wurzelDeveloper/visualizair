import { describe, expect, it } from 'vitest';
import type {
  AttributesApi,
  LayerLegend,
  LayerSpec,
  OpenDataset,
  PluginInfo,
  ResultLayer,
  ShownResult,
} from '@visualizair/sdk';
import { resultLegends, trackColours } from '../src/analyses/legends';
import { outdated, resultCaptions } from '../src/picture/resultCaptions';

const midnight = Date.UTC(2026, 8, 18) / 1000;
const day = { start: midnight, end: midnight + 86_399 };

const legend: LayerLegend = {
  ...{ by: 'hours', title: 'Time', unit: 'h', ramp: null, entries: [], missing: null, rules: [] },
  ...{ isLog: false, size: null },
};
const layer = (kind: LayerSpec['kind'], title: string, more: object = {}, own: Partial<LayerLegend> = {}) =>
  ({
    ...{ spec: { kind, id: title, title, table: 't' }, visible: true, opacity: 1, error: null },
    ...{ legend: { ...legend, ...own }, ...more },
  }) as ResultLayer;
const shown = (layers: ResultLayer[], more: Partial<ShownResult> = {}): ShownResult => ({
  ...{
    analysis: 'density.map',
    title: 'Traffic density',
    params: {},
    follow: false,
    job: null,
    result: null,
  },
  ...{ stale: false, isFromElsewhere: false, chosen: null, error: null, filter: null, layers },
  ...more,
});
const titles = (...layers: ResultLayer[]) =>
  resultLegends([shown(layers)]).map(({ legend: { title, unit } }) => [title, unit]);

describe('legends of results', () => {
  it('say what colours and sizes mean', () => {
    const plain = {
      by: null,
      size: 'Movements',
      entries: [{ label: 'x', color: '#000', count: null, hidden: false }],
    };
    const airports = layer('points', 'Airports', {}, { ...plain, unit: '' });
    expect(titles(airports, layer('hexagons', 'Cells', {}, { isLog: true }))).toEqual([
      ['Airports, size: movements', ''],
      ['Cells: Time', 'h, logarithmic'],
    ]);
    expect(resultLegends([shown([airports])])[0]!.legend.entries[0]!.label).toBe('Airports, size: movements');
    expect(titles(layer('points', 'Time', {}, { size: 'NOx' }))).toEqual([['Time, size: NOx', 'h']]);
    expect(
      titles(layer('points', 'Hidden', { visible: false }), layer('points', 'Broken', { error: 'x' })),
    ).toEqual([]);
  });

  it('know which result colours the tracks', () => {
    expect(trackColours([shown([layer('points', 'Airports')])])).toBeNull();
    expect(trackColours([shown([layer('flights', 'Delay', { visible: false })])])).toBeNull();
    expect(trackColours([shown([layer('points', 'Airports'), layer('flights', 'Delay')])])).toBe('Delay');
  });
});

describe('the caption of a picture', () => {
  const plugins = [
    {
      ...{ id: 'density', title: '', description: '', version: '1', bundled: true, web: null },
      attributes: [],
      analyses: [
        {
          ...{ id: 'map', title: '', description: '', labels: false },
          parameters: {
            properties: {
              width_km: { type: 'number', title: 'Cell width [km]', default: 5 },
              later: { type: 'number', title: 'Later', default: 1 },
            },
          },
        },
      ],
    },
  ] as PluginInfo[];
  const all = {
    ...{ start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null },
    ...{ flights: 9, where: null },
  };
  const resultOf = (scope: object) =>
    ({
      info: { params: { width_km: 10 }, scope: { ...all, ...scope }, flights: 1204 },
    }) as unknown as ShownResult['result'];
  const current = {
    detail: day as OpenDataset['detail'],
    flights: { kind: () => null, column: () => [] } as unknown as OpenDataset['flights'],
    areaProblem: null,
  };
  const attributes = {
    list: [{ name: 'airports.runways', title: 'Runway use' }],
    state: () => ({ status: 'ready', table: { columns: [{ name: 'runway', kind: 'text' }] } }),
  } as unknown as AttributesApi;
  const notes = (more: Partial<ShownResult>, layers = [layer('hexagons', 'Cells')]) =>
    resultCaptions([shown(layers, more)], plugins, current, attributes).map(({ note }) => note);

  it('has the filters of the result and not those of the map', () => {
    const result = resultOf({ start: midnight + 6 * 3600, end: midnight + 9 * 3600, altitudeMax: 3048 });
    const text = 'Cell width: 10 km · Calculated from 1,204 flights, 06:00 to 09:00, up to 10,000 ft';
    expect(notes({ result })).toEqual([text]);
    expect(notes({ result, stale: true })).toEqual([`${text} · Filters or plugin have changed since`]);
    // Once for all layers of a result.
    expect(notes({ result }, [layer('hexagons', 'A'), layer('points', 'B')])).toEqual([text, '']);
  });

  it('has also the other filters that were set then, in words', () => {
    const filter = {
      ...{ text: 'dlh', columns: { typecode: { in: ['A320'] } }, area: null, flights: null },
      attributes: { 'airports.runways': { columns: { runway: { in: ['23'] } } } },
    };
    expect(notes({ result: resultOf({}), filter })[0]).toMatch(
      /1,204 flights, the whole recording; “dlh”; Runway use: 23; Type: A320$/,
    );
  });

  it('says so if the whole recording or SQL of a notebook was used', () => {
    expect(notes({ result: resultOf({}) })[0]).toContain('1,204 flights, the whole recording');
    const own = { result: resultOf({ where: "typecode = 'A320'" }), stale: true, isFromElsewhere: true };
    expect(notes(own)[0]).toMatch(
      /only typecode = 'A320', the whole recording · In a notebook, with its own/,
    );
  });

  it('warns only about what is visible', () => {
    const visible = shown([layer('hexagons', 'Cells')], { stale: true });
    const hidden = shown([layer('hexagons', 'Cells', { visible: false })], { stale: true });
    expect(outdated([visible, hidden, shown([layer('points', 'x')])])).toEqual([visible]);
  });
});
