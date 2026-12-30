import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { visibleFlights } from '../../src/filter.ts';
import { Attributes } from '../../src/plugin/attributes.ts';
import { LoadedAttributes } from '../../src/plugin/attributeTable.ts';
import type { ArrowResultTable } from '../../src/plugin/resultTable.ts';
import { Jobs } from '../../src/plugin/jobs.ts';
import type { Job, ListedAttributes, PluginInfo, ResultInfo } from '../../src/plugin/types.ts';
import { initialState } from '../../src/state.ts';
import type { ColumnCondition, FlightFilter, FlightTable, Moments, OpenDataset } from '../../src/types.ts';
import { arrowBytes, flightsOf } from '../table.ts';
import { aboutRows, job, resultInfo, resultTable, tableInfo } from './results.ts';
import { atMost } from '../speed';

type Columns = Record<string, (string | number | boolean | null)[]>;

const flights = flightsOf({ flight_id: [10, 20, 30, 40, 50] });
const rows: Columns = {
  flight_id: [10, 10, 20, 30, 30, 30],
  movement: ['take-off', 'landing', 'landing', 'landing', 'landing', 'take-off'],
  runway: ['23', '05', '23', '23', '23', null],
  time: [100, 900, 500, 200, 800, null],
  heavy: [true, true, false, null, false, false],
};
const loaded = (columns: Columns, of: FlightTable = flights, event?: string) =>
  loadedFrom(resultTable(columns, { times: ['time'], event }), of);
const loadedFrom = (source: ArrowResultTable, of: FlightTable) =>
  new LoadedAttributes(aboutRows(source), source, of);
const table = loaded(rows);

const passing = (
  wanted: FlightFilter['attributes'][string],
  attributes = table,
  moments: Moments | null = null,
): number[] => {
  const filter = { ...initialState().filter, attributes: { 'airports.runways': wanted } };
  const visible = visibleFlights(flights, filter, null, undefined, () => attributes, moments);
  return [...visible].flatMap((flag, i) => (flag ? [flights.idOf(i)] : []));
};
const where = (columns: Record<string, ColumnCondition>) => passing({ columns });

describe('a filter by attributes', () => {
  it('wants all conditions of the same row', () => {
    expect(where({ movement: { in: ['landing'] } })).toEqual([10, 20, 30]);
    expect(where({ runway: { in: ['23'] } })).toEqual([10, 20, 30]);
    // Flight 10 took off from 23 and landed on 05.
    expect(where({ movement: { in: ['landing'] }, runway: { in: ['23'] } })).toEqual([20, 30]);
    expect(where({ movement: { in: ['landing'] }, runway: { in: ['23'] }, time: { min: 600 } })).toEqual([
      30,
    ]);
  });

  it('knows ranges, truth values and missing values', () => {
    expect(where({ time: { min: 200, max: 500 } })).toEqual([20, 30]);
    expect(where({ time: { in: [null] } })).toEqual([30]);
    expect(where({ heavy: { in: [true] } })).toEqual([10]);
    expect(where({ heavy: { in: [null, true] } })).toEqual([10, 30]);
    expect(where({ runway: { in: [null] } })).toEqual([30]);
    expect(where({ runway: { in: [] } })).toEqual([]);
    expect(where({ runway: { in: ['99'] } })).toEqual([]);
  });

  it('matches texts, together with conditions of other forms in the same row', () => {
    expect(where({ movement: { match: 'LAND' } })).toEqual([10, 20, 30]);
    expect(where({ runway: { match: '*3' }, movement: { in: ['landing'] } })).toEqual([20, 30]);
    expect(where({ runway: { match: '2*' }, time: { max: 100 } })).toEqual([10]);
    expect(where({ heavy: { match: 'true' } })).toEqual([]);
    expect(where({ time: { match: '1' } })).toEqual([]);
  });

  it('tells flights with any row from those without', () => {
    expect(where({})).toEqual([10, 20, 30]);
    expect(passing({ none: true })).toEqual([40, 50]);
  });

  it('hides nothing by a column that a new version of the plugin does not have', () => {
    expect(where({ gone: { in: ['a'] } })).toEqual([10, 20, 30, 40, 50]);
    expect(where({ gone: { min: 1 } })).toEqual([10, 20, 30, 40, 50]);
    expect(where({ gone: { in: [null] }, movement: { in: ['landing'] } })).toEqual([10, 20, 30]);
  });

  it('works together with the other filters and hides nothing without its table', () => {
    const filter: FlightFilter = {
      ...initialState().filter,
      flights: { ids: [20, 40], label: '', version: 'v1' },
      attributes: { 'a.b': { columns: { runway: { in: ['23'] } } } },
    };
    expect([...visibleFlights(flights, filter, null, undefined, () => table)]).toEqual([0, 1, 0, 0, 0]);
    expect([...visibleFlights(flights, filter, null, undefined, () => null)]).toEqual([0, 1, 0, 1, 0]);
    expect([...visibleFlights(flights, filter, null)]).toEqual([0, 1, 0, 1, 0]);
  });

  it('takes rows in any order and leaves out flights that nobody knows', () => {
    const mixed = loaded({
      flight_id: [30, 99, 10, 30],
      runway: ['23', '23', '05', '33'],
      time: [1, 2, 3, 4],
    });
    expect(mixed.rows).toBe(3);
    expect([...mixed.flight]).toEqual([0, 2, 2]);
    expect(passing({ columns: { runway: { in: ['23'] } } }, mixed)).toEqual([30]);
    expect(passing({ columns: { runway: { in: ['05'] }, time: { max: 3 } } }, mixed)).toEqual([10]);
    expect(mixed.column('time')).toEqual({ numbers: Float64Array.of(3, 1, 4) });
  });
});

describe('events and the time limits of the page', () => {
  const events = loaded(rows, flights, 'time');
  const during = (start: number, end: number, periods: number[] | null = null): Moments => ({
    ...{ start, end, periods: periods && Float64Array.from(periods) },
  });
  const landing = { columns: { movement: { in: ['landing'] }, runway: { in: ['23'] } } };

  it('count only if they happened then, both ends of the time window included', () => {
    // Flight 20 landed at 500, flight 30 at 200 and at 800.
    expect(passing(landing, events, during(0, 1000))).toEqual([20, 30]);
    expect(passing(landing, events, during(500, 700))).toEqual([20]);
    expect(passing(landing, events, during(201, 500))).toEqual([20]);
    expect(passing(landing, events, during(501, 799))).toEqual([]);
    expect(passing(landing, events, during(-Infinity, 200))).toEqual([30]);
  });

  it('count only in the recurring times, whose end does not belong to them', () => {
    expect(passing(landing, events, during(-Infinity, Infinity, [100, 200, 500, 600]))).toEqual([20]);
    expect(passing(landing, events, during(-Infinity, Infinity, [200, 201, 700, 900]))).toEqual([30]);
    expect(passing(landing, events, during(0, 100, [200, 201, 700, 900]))).toEqual([]);
    // The same time window with other periods, and the other way round.
    expect(passing(landing, events, during(0, 100, [0, 1000]))).toEqual([]);
    expect(passing(landing, events, during(0, 600, [0, 1000]))).toEqual([20, 30]);
  });

  it('without a time count only if no time is limited', () => {
    const unknown = { columns: { runway: { in: [null] } } };
    expect(passing(unknown, events)).toEqual([30]);
    expect(passing(unknown, events, during(0, 1000))).toEqual([]);
    expect(passing(unknown, events, during(-Infinity, Infinity, [0, 1000]))).toEqual([]);
  });

  it('that do not count are none', () => {
    expect(passing({ none: true }, events, during(500, 700))).toEqual([10, 30, 40, 50]);
    expect(passing({ none: true }, events)).toEqual([40, 50]);
    expect([...events.flightsWithRow(during(500, 700))]).toEqual([0, 1, 0, 0, 0]);
    expect([...events.flightsWithRow()]).toEqual([1, 1, 1, 0, 0]);
  });

  it('are counted in the lists by the same rule', () => {
    const { values } = events.column('runway') as { values: (string | null)[] };
    const counts = events.counts('runway', {}, null, during(500, 900));
    expect(Object.fromEntries(values.map((value, i) => [String(value), counts[i]]))).toEqual({
      ...{ '23': 2, '05': 1, null: 0 },
    });
  });

  it('are the only rows that ask for the time: a table without a moment stays as it is', () => {
    expect([table.hasMoments, events.hasMoments]).toEqual([false, true]);
    expect(passing(landing, table, during(501, 799))).toEqual([20, 30]);
    expect(passing({ none: true }, table, during(501, 799))).toEqual([40, 50]);
  });
});

describe('the table of attributes', () => {
  const countsOf = (column: string, ...rest: [Record<string, ColumnCondition>, Uint8Array | null]) => {
    const { values } = table.column(column) as { values: (string | null)[] };
    const counts = table.counts(column, ...rest);
    return Object.fromEntries(values.map((value, i) => [String(value), counts[i]]));
  };

  it('has no column for the flight', () => {
    expect(table.columns.map(({ name }) => name)).toEqual(['movement', 'runway', 'time', 'heavy']);
    expect(() => table.column('flight_id')).toThrow('no column "flight_id"');
  });

  it('counts each flight once for each value', () => {
    expect(countsOf('movement', {}, null)).toEqual({ 'take-off': 2, landing: 3 });
    // Two landings of flight 30 on 23.
    expect(countsOf('runway', {}, null)).toEqual({ '23': 3, '05': 1, null: 1 });
  });

  it('counts only rows that meet the conditions, and only passing flights', () => {
    const landing = { movement: { in: ['landing'] } };
    expect(countsOf('runway', landing, null)).toEqual({ '23': 2, '05': 1, null: 0 });
    expect(countsOf('runway', landing, Uint8Array.of(1, 1, 0, 1, 1))).toEqual({ '23': 1, '05': 1, null: 0 });
  });

  it('counts numbers and times as well, for columns that have only a few', () => {
    const numbers = loaded({ flight_id: [10, 10, 20, 30], sector: [7, 8, 7, null] });
    expect(numbers.coded('sector').values).toEqual([7, 8, null]);
    expect([...numbers.counts('sector', {}, null)]).toEqual([2, 1, 1]);
    expect(numbers.coded('sector')).toBe(numbers.coded('sector'));
    expect(numbers.flights).toBe(3);
  });

  it('filters and counts 160,000 flights with two rows each at once', () => {
    const length = 320_000;
    const make = (value: (i: number) => string | number) => Array.from({ length }, (_, i) => value(i));
    const many = flightsOf({ flight_id: Array.from({ length: length / 2 }, (_, i) => i + 1) });
    const big = loaded(
      {
        flight_id: make((i) => (i >> 1) + 1),
        movement: make((i) => (i % 2 ? 'landing' : 'take-off')),
        airport: make((i) => `ED${i % 120}`),
        runway: make((i) => `${(i * 7) % 36}`),
        time: make((i) => i),
      },
      many,
      'time',
    );
    const columns = {
      movement: { in: ['landing'] },
      airport: { in: ['ED1', 'ED7', 'ED33'] },
      runway: { in: ['7', '9', '11', '13'] },
      time: { min: 1000, max: 300_000 },
    };
    const filter = { ...initialState().filter, attributes: { 'airports.runways': { columns } } };
    const everybody = new Uint8Array(many.length).fill(1);
    const measure = (work: () => unknown) => {
      const times = Array.from({ length: 15 }, () => {
        const begin = performance.now();
        work();
        return performance.now() - begin;
      });
      return Math.min(...times);
    };
    const { movement, airport } = columns;
    const filtering = measure(() => visibleFlights(many, filter, null, undefined, () => big));
    const counting = measure(() => big.counts('runway', { movement, airport }, everybody));
    // Somebody drags the time window while only weekday mornings count.
    const periods = Float64Array.from({ length: 520 }, (_, i) => (i >> 1) * 1230 + (i % 2) * 150);
    let start = 0;
    const dragging = measure(() =>
      visibleFlights(many, filter, null, undefined, () => big, { start: start++, end: 200_000, periods }),
    );
    if (process.env.MEASURE)
      process.stdout.write(`filtering ${filtering} ms, counting ${counting} ms, dragging ${dragging} ms\n`);
    // The goal, reached on an idle computer several times over.
    expect(filtering).toBeLessThan(atMost(5));
    expect(counting).toBeLessThan(atMost(5));
    expect(dragging).toBeLessThan(atMost(8));
  });
});

describe('loading', () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  const NAME = 'airports.runways';

  function setup({ info = {} as Partial<ResultInfo>, listed = true, manifest = {}, reads = false } = {}) {
    const pluginOf = (version: string): PluginInfo[] => [
      {
        ...{ id: 'airports', title: 'Airports', description: '', version, bundled: true, web: null },
        ...{
          analyses: [],
          attributes: [{ id: 'runways', title: 'Runway use', description: '', labels: reads }],
        },
      },
    ];
    let plugins = listed ? pluginOf('p1') : [];
    let open: Pick<OpenDataset, 'detail' | 'flights'> | null = null;
    const openDataset = (id: string, version = 'v1') => {
      attributes.clear();
      open = { detail: { id, version, manifest } as OpenDataset['detail'], flights };
    };
    let count = 0;
    let labels: string | null = null;
    const api = {
      startAttributes: vi.fn((): Promise<Job> => Promise.resolve(job(`job${++count}`, 'waiting'))),
      cancelJob: vi.fn(() => Promise.resolve()),
      result: vi.fn((id: string) =>
        Promise.resolve({ ...resultInfo(id, [tableInfo('uses', rows)]), analysis: NAME, ...info }),
      ),
      table: vi.fn(() => Promise.resolve(arrowBytes(rows))),
      job: () => new Promise<Job>(() => undefined),
    };
    const jobs = new Jobs(api);
    const onSettled = vi.fn();
    const onError = vi.fn();
    const attributes = new Attributes({
      ...{ api, jobs, onSettled, onError },
      current: () => open,
      ...{ plugins: () => plugins, labels: () => labels },
    });
    openDataset('day');
    const settle = () => vi.advanceTimersByTimeAsync(0);
    return {
      ...{ attributes, api, jobs, onSettled, onError, openDataset, settle },
      state: () => attributes.state(NAME),
      update: (version: string | null) => {
        plugins = version === null ? [] : pluginOf(version);
        attributes.pluginsChanged();
      },
      label: (version: string) => {
        labels = version;
        attributes.labelsChanged();
      },
      finish: async (id: string, more: Partial<Job> = { state: 'done', result: 'r' }) => {
        jobs.receive({ ...job(id, 'done'), ...more });
        await settle();
      },
    };
  }

  it('lists what the plugins offer', () => {
    const { attributes } = setup();
    expect(attributes.list[0]).toMatchObject({ name: NAME, plugin: 'airports', title: 'Runway use' });
    expect(attributes.list).toBe(attributes.list);
  });

  it('lists the columns of the positions, with those of the source but without lists', async () => {
    const points = {
      sector: 'BIGINT',
      'my. note': 'VARCHAR',
      receivers: 'BIGINT[]',
      parts: 'STRUCT(a INTEGER)',
    };
    const extra_columns = { points, flights: { rules: 'VARCHAR' } };
    const { attributes, api, finish, settle, openDataset } = setup({ manifest: { extra_columns } });
    const names = ['points.squawk', 'points.callsign', 'points.sector', 'points.my. note'];
    expect(attributes.list.slice(1).map(({ name }) => name)).toEqual(names);
    expect(attributes.list.at(-1)).toMatchObject({ id: 'my. note', plugin: 'points', title: 'my. note' });
    const loading = attributes.load('points.my. note');
    await settle();
    await finish('job1');
    expect((await loading).rows).toBe(6);
    expect(api.startAttributes).toHaveBeenCalledExactlyOnceWith('points.my. note', 'day');
    // Another plugin changes nothing for them.
    attributes.pluginsChanged();
    expect(attributes.state('points.my. note').status).toBe('ready');
    const before = attributes.list;
    openDataset('other');
    expect(attributes.list).not.toBe(before);
  });

  it('takes tables of another source, and a changed one in one step', async () => {
    const { attributes, api, onSettled, onError, settle, openDataset } = setup();
    const LABELS = 'labels.set.rules';
    let entries: ListedAttributes[] = [];
    const first = loaded({ flight_id: [10], value: ['vfr'] });
    const load = vi.fn(() =>
      entries.length > 0 ? Promise.resolve(first) : Promise.reject(new Error('There is no such label')),
    );
    attributes.addSource({ owner: 'labels', list: () => entries, load });
    // A saved view asks before the list is there.
    attributes.need([LABELS]);
    await settle();
    expect(attributes.state(LABELS)).toMatchObject({ status: 'failed', table: null });
    expect(onError).toHaveBeenCalledOnce();
    attributes.sourceChanged('labels');
    await settle();
    expect(load).toHaveBeenCalledOnce();
    entries = [
      { name: LABELS, id: 'rules', plugin: 'labels', title: 'Rules', description: '', labels: false },
    ];
    attributes.sourceChanged('labels');
    expect(attributes.list.at(-1)!.name).toBe(LABELS);
    await settle();
    expect(attributes.table(LABELS)).toBe(first);
    expect(onSettled).toHaveBeenCalledTimes(2);
    const seen: (string | null)[] = [];
    attributes.onChange(() => seen.push(attributes.state(LABELS).status));
    const second = loaded({ flight_id: [10, 20], value: ['vfr', 'ifr'] });
    attributes.replace(LABELS, second);
    expect(attributes.table(LABELS)).toBe(second);
    expect(seen).toEqual(['ready']);
    expect(onSettled).toHaveBeenCalledTimes(3);
    expect(api.startAttributes).not.toHaveBeenCalled();
    openDataset('other');
    expect(attributes.state(LABELS).status).toBe('off');
  });

  it('calculates a table once, tells the progress, and gives everybody the same', async () => {
    const { attributes, api, jobs, state, finish, settle } = setup();
    expect(state()).toMatchObject({ status: 'off', table: null });
    const first = attributes.load(NAME);
    expect(state()).toMatchObject({ status: 'loading', progress: 0 });
    await settle();
    jobs.receive(job('job1', 'running', { progress: 0.4, text: 'Finding landings' }));
    expect(state()).toMatchObject({ status: 'loading', progress: 0.4, text: 'Finding landings' });
    const second = attributes.load(NAME);
    await finish('job1');
    expect(await first).toBe(await second);
    expect(await attributes.load(NAME)).toBe(state().table);
    expect(state()).toMatchObject({ status: 'ready', error: null });
    expect(state()).toBe(state());
    expect(api.startAttributes).toHaveBeenCalledExactlyOnceWith(NAME, 'day');
  });

  it('comes by itself for the filter of a saved view, and says until when to wait', async () => {
    const { attributes, onSettled, finish, settle } = setup({ listed: false });
    attributes.need([NAME]);
    expect(attributes.waiting()).toEqual([NAME]);
    await settle();
    expect(onSettled).not.toHaveBeenCalled();
    await finish('job1');
    expect(onSettled).toHaveBeenCalledOnce();
    expect(attributes.waiting()).toEqual([]);
    expect(attributes.table(NAME)).not.toBeNull();
  });

  it('that fails is told once and not tried again until somebody asks', async () => {
    const { attributes, api, state, onSettled, onError, finish, settle } = setup();
    attributes.need([NAME]);
    await settle();
    const error = { message: 'No runways', detail: 'Traceback' };
    await finish('job1', { state: 'failed', error });
    expect(state()).toMatchObject({ status: 'failed', error, table: null });
    expect(onError).toHaveBeenCalledOnce();
    expect(onError.mock.calls[0]![1]).toContain('Runway use');
    expect(onSettled).toHaveBeenCalledOnce();
    expect(attributes.waiting()).toEqual([]);
    attributes.need([NAME]);
    expect(api.startAttributes).toHaveBeenCalledOnce();
    void attributes.load(NAME);
    await settle();
    await finish('job2');
    expect(state().status).toBe('ready');
    expect(onSettled).toHaveBeenCalledTimes(2);
  });

  it('of a plugin that has disappeared leaves the filter without effect', async () => {
    const { attributes, api, state, onError, settle } = setup({ listed: false });
    api.startAttributes.mockRejectedValue(new Error('There is no plugin "airports"'));
    attributes.need([NAME]);
    await settle();
    expect(state()).toMatchObject({ status: 'failed', error: { message: 'There is no plugin "airports"' } });
    expect(attributes.waiting()).toEqual([]);
    expect(onError).toHaveBeenCalledOnce();
  });

  it('that is there stays when its plugin disappears', async () => {
    const { attributes, state, finish, settle, update } = setup();
    attributes.need([NAME]);
    await settle();
    await finish('job1');
    update(null);
    expect(state().status).toBe('ready');
  });

  it('ends with its dataset, and the answer does not reach the next one', async () => {
    const { attributes, api, jobs, state, onSettled, onError, openDataset, settle } = setup();
    attributes.need([NAME]);
    const promise = attributes.load(NAME);
    const ended = expect(promise).rejects.toThrow();
    await settle();
    openDataset('other');
    expect(state().status).toBe('off');
    attributes.need([NAME]);
    jobs.receive(job('job1', 'done', { result: 'old' }));
    await settle();
    await ended;
    expect(api.cancelJob).toHaveBeenCalledExactlyOnceWith('job1');
    expect(state()).toMatchObject({ status: 'loading', table: null });
    expect(api.startAttributes).toHaveBeenLastCalledWith(NAME, 'other');
    expect(onSettled).not.toHaveBeenCalled();
    expect(onError).not.toHaveBeenCalled();
  });

  it('while the table itself is on its way also ends with its dataset', async () => {
    const { attributes, api, state, onSettled, openDataset, finish, settle } = setup();
    let answer: (bytes: Uint8Array) => void = () => undefined;
    api.table.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    attributes.need([NAME]);
    await settle();
    await finish('job1');
    openDataset('other');
    answer(arrowBytes(rows));
    await settle();
    expect(state()).toMatchObject({ status: 'off', table: null });
    expect(onSettled).not.toHaveBeenCalled();
  });

  it('refuses a table that belongs to other files, or that is not complete', async () => {
    const uses = tableInfo('uses', rows, { truncated: true });
    const wrong: [Partial<ResultInfo>, string][] = [
      [{ datasetVersion: 'v0' }, 'The recording has changed'],
      [{ tables: [uses] }, 'too many rows'],
      [{ tables: [] }, 'no table'],
    ];
    for (const [info, message] of wrong) {
      const { attributes, state, finish, settle } = setup({ info });
      const failed = expect(attributes.load(NAME)).rejects.toThrow(message);
      await settle();
      await finish('job1');
      await failed;
      expect(state().status).toBe('failed');
    }
  });

  it('is calculated anew by a new version of the plugin, and the old values stay until then', async () => {
    const { attributes, api, state, onSettled, finish, settle, update } = setup();
    attributes.need([NAME]);
    await settle();
    await finish('job1');
    const old = state().table;
    update('p1');
    expect(state().status).toBe('ready');
    update('p2');
    expect(state()).toMatchObject({ status: 'loading' });
    expect(state().table).toBe(old);
    // An export or an analysis must not take the old values for new ones.
    expect(attributes.waiting()).toEqual([NAME]);
    expect(onSettled).toHaveBeenCalledTimes(2);
    await settle();
    await finish('job2');
    expect(state().status).toBe('ready');
    expect(state().table).not.toBe(old);
    expect(attributes.waiting()).toEqual([]);
    expect(onSettled).toHaveBeenCalledTimes(3);
    // Without a filter nobody waits for it.
    attributes.need([]);
    update('p3');
    expect(state()).toMatchObject({ status: 'off', table: null });
    expect(api.startAttributes).toHaveBeenCalledTimes(2);
  });

  it('is calculated anew after somebody has labelled, if it reads labels, and once for many labels', async () => {
    for (const reads of [true, false]) {
      const { attributes, api, state, onSettled, finish, settle, label } = setup({ reads });
      label('v1');
      attributes.need([NAME]);
      await settle();
      await finish('job1');
      const old = state().table;
      label('v1'); // the same, only read again
      expect(state().status).toBe('ready');
      onSettled.mockClear();
      label('v2');
      expect(attributes.waiting()).toEqual(reads ? [NAME] : []);
      expect(onSettled).toHaveBeenCalledTimes(reads ? 1 : 0);
      expect(state().table).toBe(old);
      await vi.advanceTimersByTimeAsync(1000);
      label('v3');
      await vi.advanceTimersByTimeAsync(1000);
      expect(api.startAttributes).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(1000);
      expect(api.startAttributes).toHaveBeenCalledTimes(reads ? 2 : 1);
      if (!reads) continue;
      await finish('job2');
      expect(state()).toMatchObject({ status: 'ready' });
      expect(state().table).not.toBe(old);
      // Nobody needs it now, so it is calculated when somebody asks.
      attributes.need([]);
      label('v4');
      expect(state()).toMatchObject({ status: 'off', table: null });
      await vi.advanceTimersByTimeAsync(5000);
      expect(api.startAttributes).toHaveBeenCalledTimes(2);
    }
  });

  it('can be cancelled, and is not started again by the next filter', async () => {
    const { attributes, api, state, onSettled, onError, settle } = setup();
    attributes.need([NAME]);
    await settle();
    attributes.cancel(NAME);
    await settle();
    expect(state().status).toBe('off');
    expect(api.cancelJob).toHaveBeenCalledWith('job1');
    expect(onSettled).toHaveBeenCalledOnce();
    expect(attributes.waiting()).toEqual([]);
    attributes.need([NAME]);
    expect(api.startAttributes).toHaveBeenCalledOnce();
    expect(onError).not.toHaveBeenCalled();
    // Taken away and set again.
    attributes.need([]);
    attributes.need([NAME]);
    expect(api.startAttributes).toHaveBeenCalledTimes(2);
  });
});
