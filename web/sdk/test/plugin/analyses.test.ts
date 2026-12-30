import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { visibleFlights } from '../../src/filter.ts';
import { Analyses } from '../../src/plugin/analyses.ts';
import { Jobs } from '../../src/plugin/jobs.ts';
import type { AnalysisRequest, Job, LayerSpec, PluginInfo, ResultInfo } from '../../src/plugin/types.ts';
import { initialState } from '../../src/state.ts';
import { createStore } from '../../src/store.ts';
import type { OpenDataset, ViewerState } from '../../src/types.ts';
import { arrowBytes, flightsOf } from '../table.ts';
import { job, resultInfo, style, tableInfo } from './results.ts';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const rows = {
  airport: ['EDDF', 'EDDM'],
  latitude: [50, 48],
  longitude: [8, 11],
  flights: [2, 1],
};
const movements = { airport: ['EDDF', 'EDDF', 'EDDM', null], flight_id: [30, 10, 20, 40] };
const points: LayerSpec = {
  ...{ kind: 'points', id: 'airports', title: 'Airports', table: 'airports', tooltip: ['airport'] },
  ...{ opacity: null, visible: true, longitude: 'longitude', latitude: 'latitude', radius: 6 },
  ...{ fill: { color: 'blue' }, label: null },
};
const infoOf = (id: string, more: Partial<ResultInfo> = {}): ResultInfo => ({
  ...resultInfo(
    id,
    [
      tableInfo('airports', rows, {
        title: 'Airports',
        flights: { table: 'movements', on: 'airport', flight: 'flight_id' },
      }),
      tableInfo('movements', movements, { title: 'Arrivals' }),
    ],
    [points],
  ),
  ...more,
});

/** The controller with a server that does what the test says. */
function setup({
  results = {} as Record<string, Partial<ResultInfo>>,
  parameters = {},
  readsLabels = false,
} = {}) {
  const flights = flightsOf({ flight_id: [10, 20, 30, 40], callsign: ['A', 'B', 'C', 'D'] });
  const store = createStore<ViewerState>({
    ...initialState(),
    ...{ dataset: 'day', timeWindow: [1000, 2000] },
  });
  let plugins: PluginInfo[] = [
    {
      ...{ id: 'test', title: 'Test', description: '', version: 'p1', bundled: false, web: null },
      analyses: [{ id: 'cells', title: 'Cells', description: '', parameters, labels: readsLabels }],
      attributes: [],
    },
  ];
  let open: OpenDataset | null = null;
  const start = (id: string) => {
    const detail = { id, version: 'v1', start: 1000, end: 2000 };
    open = {
      detail,
      flights,
      searching: false,
      ...{ areaIds: null, areaProblem: null },
      loadingAttributes: [],
    } as unknown as OpenDataset;
    filter();
  };
  const filter = () => {
    const visible = visibleFlights(flights, store.get().filter, null);
    open = { ...open!, visible, visibleCount: visible.reduce((a, b) => a + b, 0) };
  };
  start('day');
  const started: { analysis: string; request: AnalysisRequest; id: string }[] = [];
  const api = {
    startAnalysis: vi.fn((analysis: string, request: AnalysisRequest): Promise<Job> => {
      const id = `job${started.length + 1}`;
      started.push({ analysis, request, id });
      return Promise.resolve(job(id, 'waiting'));
    }),
    cancelJob: vi.fn(() => Promise.resolve()),
    result: vi.fn((id: string) => Promise.resolve(infoOf(id, results[id]))),
    table: vi.fn((_: string, name: string) =>
      Promise.resolve(arrowBytes(name === 'airports' ? rows : movements)),
    ),
    job: () => new Promise<Job>(() => undefined),
  };
  const jobs = new Jobs(api);
  const errors: unknown[] = [];
  let labels: string | null = null;
  const ended: string[] = [];
  const reveal = vi.fn();
  const analyses = new Analyses({
    ...{ api, jobs, store, plugins: () => plugins, current: () => open, style: () => style },
    attributes: () => null,
    moments: () => null,
    labels: () => labels,
    custom: { draw: () => [], end: ({ id }) => ended.push(id) },
    layerError: () => null,
    openDataset: async (id) => {
      analyses.clear();
      store.set({ dataset: id, analyses: [], showTracks: true });
      start(id);
    },
    ...{ redraw: vi.fn(), reveal },
    onError: (error) => errors.push(error),
  });
  // As the viewer does it.
  store.subscribe(['filter', 'timeWindow'], () => {
    filter();
    analyses.scopeChanged();
  });
  store.subscribe(['analyses'], () => analyses.sync());
  const settle = () => vi.advanceTimersByTimeAsync(0);
  return {
    ...{ analyses, api, jobs, store, started, errors, ended, settle, reveal },
    shown: () => analyses.list[0]!,
    search: (text: string) => store.set({ filter: { ...store.get().filter, text } }),
    finish: async (id: string, more: Partial<Job> = { state: 'done', result: `result of ${id}` }) => {
      jobs.receive({ ...job(id, 'done'), ...more });
      await settle();
    },
    /** The airspace of the filter is gone, or there again. */
    setAreaProblem: (areaProblem: string | null) => {
      open = { ...open!, areaProblem };
      analyses.scopeChanged();
    },
    changeLabels: (version: string) => {
      labels = version;
      analyses.scopeChanged();
    },
    changePlugin: (version: string) => {
      plugins = plugins.map((plugin) => ({ ...plugin, version }));
      analyses.scopeChanged();
    },
  };
}

describe('running an analysis', () => {
  it('shows it at once, then its progress, then its result', async () => {
    const { analyses, jobs, shown, started, finish, settle, store } = setup();
    analyses.run('test.cells', { width: 5 });
    expect(shown()).toMatchObject({ title: 'Cells', job: { state: 'waiting' }, result: null, stale: false });
    await settle();
    expect(started).toHaveLength(1);
    expect(started[0]!.request).toEqual({
      dataset: 'day',
      params: { width: 5 },
      scope: {
        ...{ start: null, end: null, altitudeMin: null, altitudeMax: null },
        recurring: null,
        flightBits: null,
      },
    });
    jobs.receive(job('job1', 'running', { progress: 0.4, text: 'Counting' }));
    expect(shown().job).toMatchObject({ progress: 0.4, text: 'Counting' });
    await finish('job1');
    expect(shown()).toMatchObject({ job: null, stale: false, error: null });
    expect(shown().result!.info.id).toBe('result of job1');
    expect(shown().layers[0]).toMatchObject({ visible: true, opacity: 0.85, error: null });
    expect(shown().layers[0]!.legend!.entries[0]!.label).toBe('Airports');
    expect(store.get().analyses).toEqual([
      { analysis: 'test.cells', params: { width: 5 }, follow: false, layers: {} },
    ]);
  });

  it('calculates again with the same parameters if somebody asks for it', async () => {
    const { analyses, started, finish, settle } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    analyses.run('test.cells');
    await settle();
    expect(started).toHaveLength(2);
  });

  it('replaces a run with older parameters, whose result does not come later', async () => {
    const { analyses, api, shown, finish, settle } = setup();
    analyses.run('test.cells', { width: 1 });
    await settle();
    analyses.run('test.cells', { width: 2 });
    await settle();
    expect(api.cancelJob).toHaveBeenCalledWith('job1');
    await finish('job2');
    await finish('job1');
    expect(shown().result!.info.id).toBe('result of job2');
    expect(analyses.list).toHaveLength(1);
  });

  it('cancels on the server even if its answer comes only after the abort', async () => {
    const { analyses, api, settle } = setup();
    analyses.run('test.cells');
    analyses.close('test.cells');
    await settle();
    expect(api.cancelJob).toHaveBeenCalledWith('job1');
    expect(analyses.list).toEqual([]);
  });

  it('starts once more if the calculation was ended elsewhere', async () => {
    const { analyses, shown, finish, started } = setup();
    analyses.run('test.cells');
    await vi.advanceTimersByTimeAsync(0);
    await finish('job1', { state: 'cancelled' });
    expect(started).toHaveLength(2);
    expect(shown().job).toMatchObject({ state: 'waiting' });
    await finish('job2');
    expect(shown().result!.info.id).toBe('result of job2');
    analyses.again('test.cells');
    await vi.advanceTimersByTimeAsync(0);
    await finish('job3', { state: 'cancelled' });
    await finish('job4', { state: 'cancelled' });
    expect(started).toHaveLength(4);
    expect(shown().error!.message).toBe('The analysis was cancelled');
  });

  it('keeps the old result after an error and says what is wrong', async () => {
    const { analyses, shown, finish, settle } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    analyses.again('test.cells');
    await settle();
    await finish('job2', {
      state: 'failed',
      error: { message: 'No column "x"', detail: 'plugin.py line 3' },
    });
    expect(shown()).toMatchObject({
      job: null,
      error: { message: 'No column "x"', detail: 'plugin.py line 3' },
    });
    expect(shown().result!.info.id).toBe('result of job1');
  });

  it('keeps the old result after a cancel; without one the analysis goes away', async () => {
    const { analyses, shown, finish, settle, store } = setup();
    analyses.run('test.cells');
    await settle();
    analyses.cancel('test.cells');
    expect(store.get().analyses).toEqual([]);
    analyses.run('test.cells', {}, { follow: true });
    await settle();
    await finish('job2');
    analyses.again('test.cells');
    analyses.cancel('test.cells');
    expect(shown()).toMatchObject({ job: null, follow: false, error: null });
    expect(shown().result!.info.id).toBe('result of job2');
  });
});

describe('filters', () => {
  it('make a result stale, and fresh again when they return', async () => {
    const { analyses, shown, finish, settle, search, started } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    search('a');
    expect(shown().stale).toBe(true);
    search('');
    expect(shown().stale).toBe(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(started).toHaveLength(1);
  });

  it('start a following analysis once, after they have rested; the old result stays until then', async () => {
    const { analyses, shown, finish, settle, search, started } = setup();
    analyses.run('test.cells', {}, { follow: true });
    await settle();
    await finish('job1');
    for (const text of ['a', 'b', 'c']) {
      search(text);
      await vi.advanceTimersByTimeAsync(300);
    }
    expect(started).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(150);
    expect(started).toHaveLength(2);
    expect(started[1]!.request.scope.flightBits).toBe('BA==');
    expect(shown().result!.info.id).toBe('result of job1');
    await finish('job2');
    expect(shown()).toMatchObject({ stale: false, result: { info: { id: 'result of job2' } } });
    await vi.advanceTimersByTimeAsync(5000);
    expect(started).toHaveLength(2);
  });

  it('that change during a calculation start the next one, and only the newest counts', async () => {
    const { analyses, api, shown, finish, settle, search, started } = setup();
    analyses.run('test.cells', {}, { follow: true });
    await settle();
    search('a');
    await vi.advanceTimersByTimeAsync(500);
    expect(started).toHaveLength(2);
    expect(api.cancelJob).toHaveBeenCalledWith('job1');
    await finish('job1');
    expect(shown().result).toBeNull();
    await finish('job2');
    expect(shown().result!.info.id).toBe('result of job2');
  });

  it('do not start an analysis that failed again and again', async () => {
    const { analyses, finish, settle, started } = setup();
    analyses.run('test.cells', {}, { follow: true });
    await settle();
    await finish('job1', { state: 'failed', error: { message: 'No', detail: null } });
    await vi.advanceTimersByTimeAsync(5000);
    expect(started).toHaveLength(1);
  });

  it('switched to follow later, it catches up', async () => {
    const { analyses, finish, settle, search, started } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    search('a');
    analyses.setFollow('test.cells', true);
    await vi.advanceTimersByTimeAsync(500);
    expect(started).toHaveLength(2);
  });

  it('stay with their result, so that the page can name them after they have changed', async () => {
    const { analyses, shown, search, finish, settle } = setup();
    search('a');
    analyses.run('test.cells', {});
    await settle();
    await finish('job1');
    search('b');
    expect(shown()).toMatchObject({ stale: true, filter: { text: 'a' } });
  });

  it('by an area that nobody knows start nothing, say why, and make an old result stale', async () => {
    const { analyses, shown, started, setAreaProblem, finish, settle } = setup();
    analyses.run('test.cells', {});
    await settle();
    await finish('job1');
    setAreaProblem('The airspace is not on this computer');
    expect(shown().stale).toBe(true);
    analyses.again('test.cells');
    await settle();
    expect(started).toHaveLength(1);
    expect(shown().error?.message).toContain('the flights in the area of the filter are not known');
    expect(shown().result).not.toBeNull();
    setAreaProblem(null);
    analyses.again('test.cells');
    await settle();
    expect(started).toHaveLength(2);
    expect(shown().error).toBeNull();
  });

  it('of a saved view that the plugin does not know any more are left out', async () => {
    const { analyses, settle, started } = setup({ parameters: { properties: { width: {} } } });
    analyses.run('test.cells', { width: 5, wdith: 7 });
    await settle();
    expect(started[0]!.request.params).toEqual({ width: 5 });
  });

  it('new code of the plugin makes a result stale too', async () => {
    const { analyses, shown, finish, settle, changePlugin } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    changePlugin('p2');
    expect(shown().stale).toBe(true);
  });
});

describe('what the user sets', () => {
  it('opacity and visibility stay when the analysis runs again', async () => {
    const { analyses, shown, finish, settle, started } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    analyses.setLayer('test.cells', 'airports', { opacity: 0.2 });
    analyses.setLayer('test.cells', 'airports', { visible: false });
    expect(shown().layers[0]).toMatchObject({ visible: false, opacity: 0.2 });
    expect(started).toHaveLength(1);
    analyses.run('test.cells', { width: 9 });
    await settle();
    await finish('job2');
    expect(shown().layers[0]).toMatchObject({ visible: false, opacity: 0.2 });
    expect([...analyses.views()][0]).toMatchObject({ visible: false, opacity: 0.2 });
  });

  it('hides the tracks if the first result wants it, not again later, and shows them when it closes', async () => {
    const hideTracks = { hideTracks: true };
    const { analyses, finish, settle, store } = setup({
      results: { 'result of job1': hideTracks, 'result of job2': hideTracks },
    });
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    expect(store.get().showTracks).toBe(false);
    store.set({ showTracks: true });
    analyses.again('test.cells');
    await settle();
    await finish('job2');
    expect(store.get().showTracks).toBe(true);
    store.set({ showTracks: false });
    analyses.close('test.cells');
    expect(store.get()).toMatchObject({ showTracks: true, analyses: [] });
  });

  it('choosing a row shows its flights, and choosing it again shows all', async () => {
    const { analyses, finish, settle, store, shown } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    await analyses.chooseRow('test.cells', 'airports', 0);
    expect(store.get().filter.flights).toEqual({
      ...{ ids: [10, 30], label: 'EDDF: Arrivals', version: 'v1', from: 'test.cells' },
    });
    // Its own table goes on counting all flights.
    expect(shown().stale).toBe(false);
    await analyses.chooseRow('test.cells', 'airports', 1);
    expect(store.get().filter.flights!.ids).toEqual([20]);
    await analyses.chooseRow('test.cells', 'airports', 1);
    expect(store.get().filter.flights).toBeNull();
    await analyses.chooseRow('test.cells', 'movements', 1);
    expect(store.get().filter.flights).toBeNull();
  });

  it('choosing a row shows the tracks if the result has hidden them', async () => {
    const { analyses, finish, settle, store } = setup({
      results: { 'result of job1': { hideTracks: true } },
    });
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    expect(store.get().showTracks).toBe(false);
    await analyses.chooseRow('test.cells', 'airports', 0);
    expect(store.get().showTracks).toBe(true);
  });

  it('choosing a row without flights shows its place, and choosing it again takes the mark away', async () => {
    const { tables } = infoOf('x');
    const { analyses, finish, settle, store, shown, reveal } = setup({
      results: { 'result of job1': { tables: [{ ...tables[0]!, flights: null }, tables[1]!] } },
    });
    const marked = () => [...analyses.views()][0]!.chosen;
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    analyses.setLayer('test.cells', 'airports', { visible: false });
    await analyses.chooseRow('test.cells', 'airports', 1);
    expect(reveal.mock.calls).toEqual([[[11, 48, 11, 48]]]);
    expect(marked()).toBe(1);
    expect(shown().chosen).toEqual({ table: 'airports', row: 1 });
    expect(shown().layers[0]!.visible).toBe(true);
    await analyses.chooseRow('test.cells', 'airports', 1);
    expect(marked()).toBeNull();
    expect(reveal).toHaveBeenCalledTimes(1);
    // No layer draws this table.
    await analyses.chooseRow('test.cells', 'movements', 1);
    expect([shown().chosen, store.get().filter.flights]).toEqual([null, null]);
    // In the next result, the row is another one.
    await analyses.chooseRow('test.cells', 'airports', 0);
    analyses.again('test.cells');
    await settle();
    await finish('job2');
    expect(marked()).toBeNull();
  });
});

describe('results and datasets', () => {
  it('a restored view runs its analyses once and leaves the tracks as they were', async () => {
    const { analyses, finish, settle, store, started, search } = setup({
      results: { 'result of job1': { hideTracks: true } },
    });
    analyses.restore(() =>
      store.set({ analyses: [{ analysis: 'test.cells', params: {}, follow: false, layers: {} }] }),
    );
    await settle();
    expect(started).toHaveLength(1);
    await finish('job1');
    expect(store.get().showTracks).toBe(true);
    // The same view with other filters.
    analyses.restore(() => search('a'));
    await settle();
    expect(started).toHaveLength(2);
  });

  it('a result is gone with its dataset, also one that comes too late', async () => {
    const { analyses, finish, settle, store, ended } = setup();
    analyses.run('test.cells');
    await settle();
    await finish('job1');
    analyses.again('test.cells');
    await settle();
    analyses.clear();
    store.set({ analyses: [] });
    await finish('job2');
    expect(analyses.list).toEqual([]);
    expect([...analyses.views()]).toEqual([]);
    expect(ended).toEqual(['result:test.cells:airports']);
  });

  it('a result from a notebook opens its dataset', async () => {
    const { analyses, store, shown, started, errors, settle } = setup({
      results: { mine: { dataset: 'other', scope: { ...infoOf('x').scope, flights: 1 } } },
    });
    await analyses.showStored('mine');
    expect(errors).toEqual([]);
    expect(store.get().dataset).toBe('other');
    expect(shown()).toMatchObject({ job: null, stale: true, result: { info: { id: 'mine' } } });
    expect(shown().isFromElsewhere).toBe(true);
    await settle();
    expect(started).toHaveLength(0);
  });

  it('a result from a notebook with the filters of the page is not stale', async () => {
    const { analyses, shown } = setup();
    await analyses.showStored('mine');
    expect(shown()).toMatchObject({ stale: false, isFromElsewhere: false });
  });

  it('a result with SQL of its own has other filters than the page, also with as many flights as it shows', async () => {
    const { analyses, shown, finish, settle, store } = setup({
      results: { mine: { scope: { ...infoOf('x').scope, flights: 2, where: "callsign LIKE 'DLH%'" } } },
    });
    const flights = { ids: [10, 20], label: 'Two', version: 'v1' };
    store.set({ filter: { ...store.get().filter, flights } });
    await analyses.showStored('mine');
    expect(shown()).toMatchObject({ stale: true, isFromElsewhere: true });
    analyses.again('test.cells');
    await settle();
    await finish('job1');
    expect(shown()).toMatchObject({ stale: false, isFromElsewhere: false });
  });

  it('says that a result from a notebook cannot be read', async () => {
    const { analyses, api, errors } = setup();
    api.result.mockRejectedValueOnce(new Error('gone'));
    await analyses.showStored('mine');
    expect(errors).toHaveLength(1);
    expect(analyses.list).toEqual([]);
  });
});

describe('labels of flights', () => {
  const made = async (readsLabels: boolean) => {
    const page = setup({ readsLabels });
    page.analyses.run('test.cells');
    await page.settle();
    await page.finish('job1');
    // Until the sets are known, nobody can say that they have changed.
    page.changeLabels('one');
    expect(page.shown().stale).toBe(false);
    page.analyses.again('test.cells');
    await page.settle();
    await page.finish('job2');
    page.changeLabels('two');
    return page.shown().stale;
  };

  it('put a result out of date if the analysis can read them, and only then', async () => {
    expect(await made(true)).toBe(true);
    expect(await made(false)).toBe(false);
  });
});
