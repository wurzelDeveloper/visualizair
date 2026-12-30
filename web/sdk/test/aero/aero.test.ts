import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Api } from '../../src/api.ts';
import { ApiError } from '../../src/api.ts';
import { Aero } from '../../src/aero/aero.ts';
import type { AeroScene } from '../../src/aero/parts.ts';
import type { AeroAnswer, AeroSetInfo, AeroView } from '../../src/aero/types.ts';
import { initialState } from '../../src/state.ts';
import { createStore } from '../../src/store.ts';
import type { ViewerState } from '../../src/types.ts';
import { builtIn } from '../style/table.ts';
import { airspaceBytes, setInfo, square, tableBytes, type VolumeRow } from './sets.ts';

const OLD = 'test/XX/2026-01-01';
const NEW = 'test/XX/2026-02-01';
const OTHER = 'test/YY/2026-01-01';

const zone: VolumeRow = { uid: 'zone', name: 'ZONE', polygons: [[square(8, 50)]] };
const tower: VolumeRow = {
  ...{ uid: 'tower', name: 'TOWER', kind: 'tma', lower_m: 762, upper_m: 3000, lower_text: '2500 ft MSL' },
  polygons: [[square(8, 50, 2)]],
};
const route: VolumeRow = { uid: 'route', name: 'ROUTE', kind: 'airway', polygons: [[square(8, 50)]] };

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

function setup(tables: Record<string, VolumeRow[]>, view: Partial<AeroView> = {}) {
  let sets = Object.keys(tables).map((id) => setInfo(id));
  const asked: string[] = [];
  const signals = new Map<string, AbortSignal>();
  let answer: (() => void) | null = null;
  const api = {
    aero: vi.fn(async () => ({ online: true, sources: [], sets, damaged: [], countries: [] }) as AeroAnswer),
    aeroTable: async (set: string, kind: string, version: string, signal: AbortSignal) => {
      asked.push(`${set} ${kind} ${version}`);
      signals.set(set, signal);
      if (answer) await new Promise<void>((resolve) => (answer = resolve));
      if (!tables[set]) throw new ApiError('gone', 404);
      return airspaceBytes(tables[set]);
    },
    aeroPlaces: async (kind: string) => {
      asked.push(kind);
      const place = { longitude: 8, latitude: 50 };
      return tableBytes([
        { airport: 'XXAA', iata: null, kind: 'large', name: 'Test', municipality: 'Town', ...place },
      ]);
    },
    aeroRemove: async (id: string) => void (sets = sets.filter((set) => set.id !== id)),
  };
  const initial = initialState();
  const camera = { longitude: 8.5, latitude: 50.5, zoom: 8, pitch: 0, bearing: 0 };
  const store = createStore<ViewerState>({ ...initial, camera, aero: { ...initial.aero, ...view } });
  const errors: string[] = [];
  const parts = {
    ...{ api: api as unknown as Api, store, style: () => builtIn.dark },
    ...{ flyTo: vi.fn(), reveal: vi.fn(), arrived: vi.fn(), redraw: vi.fn(), onChange: vi.fn() },
    onError: (error: unknown, summary?: string) => void errors.push(`${summary}: ${String(error)}`),
  };
  const aero = new Aero(parts);
  store.subscribe(['aero', 'altitude', 'filter'], (_, changed) => aero.stateChanged(changed));
  const show = (more: Partial<AeroView>) => store.set({ aero: { ...store.get().aero, ...more } });
  const settled = () => vi.advanceTimersByTimeAsync(20);
  const scene: AeroScene = {
    ...{ style: builtIn.dark, zoom: 8, size: [1600, 900], altitudeScale: 0, beforeId: undefined },
  };
  return {
    ...{ aero, api, store, parts, errors, asked, signals, show, settled, scene, tables },
    replaceSets: (now: AeroSetInfo[]) => void (sets = now),
    hold: () => void (answer = () => undefined),
    release: () => {
      const go = answer;
      answer = null;
      go?.();
    },
    start: async () => {
      await aero.reload();
      await settled();
    },
  };
}
const names = (found: { name: string }[]) => found.map(({ name }) => name);

describe('what is loaded', () => {
  it('is nothing as long as nothing is shown', async () => {
    const { aero, start, asked, scene } = setup({ [OLD]: [zone] });
    await start();
    expect(asked).toEqual([]);
    expect(aero.isShown).toBe(false);
    expect(aero.layers(scene)).toEqual({ fills: [], lines: [], labels: [] });
  });

  it('is what the state wants, once, in the version that the server has', async () => {
    const { aero, start, show, settled, asked } = setup({ [OLD]: [zone, tower, route] }, { sets: [OLD] });
    await start();
    expect(asked).toEqual([`${OLD} airspaces v-2026-01-01`]);
    expect(aero.shownCount).toBe(2);
    show({ kinds: ['airway'] });
    await settled();
    expect(asked).toHaveLength(1);
    expect(aero.shownCount).toBe(1);
  });

  it('is not mixed up if two sets have the same title and version', async () => {
    const { aero, start, replaceSets } = setup({ [OLD]: [zone], [OTHER]: [tower] }, { sets: [OLD, OTHER] });
    const same = { title: 'Own file', version: '1' };
    replaceSets([setInfo(OLD, same), setInfo(OTHER, same)]);
    await start();
    expect(names(aero.at(8.5, 50.5)).toSorted()).toEqual(['TOWER', 'ZONE']);
  });

  it('is given up when it is not wanted any more', async () => {
    const { aero, start, show, settled, signals, hold, release, errors } = setup({ [OLD]: [zone] });
    await start();
    hold();
    show({ sets: [OLD] });
    await settled();
    expect(aero.loading).toBe(true);
    show({ sets: [] });
    expect(signals.get(OLD)!.aborted).toBe(true);
    expect(aero.loading).toBe(false);
    release();
    await settled();
    expect(aero.shownCount).toBe(0);
    expect(errors).toEqual([]);
  });

  it('is asked for again after an error, when the server has news', async () => {
    const { aero, start, errors, tables } = setup({ [OLD]: [zone] }, { sets: [OLD] });
    const good = tables[OLD]!;
    delete tables[OLD];
    await start();
    expect(errors).toHaveLength(1);
    // For people: no address and no version.
    expect(errors[0]).toMatch(/^[^\n]*test XX, airspaces: /);
    expect(errors[0]).not.toContain(OLD);
    tables[OLD] = good;
    await start();
    expect(aero.shownCount).toBe(1);
  });
});

describe('sets that change', () => {
  it('a new date takes the place of the old one', async () => {
    const { aero, start, store, tables, replaceSets } = setup(
      { [OLD]: [zone], [OTHER]: [] },
      { sets: [OLD] },
    );
    await start();
    tables[NEW] = [zone, tower];
    replaceSets([setInfo(NEW), setInfo(OLD), setInfo(OTHER)]);
    await start();
    expect(store.get().aero.sets).toEqual([NEW]);
    expect(aero.shownCount).toBe(2);
  });

  it('a saved view whose set is gone gets the newest one of the same source and country', async () => {
    const selected = { set: OLD, uid: 'renamed', name: 'ZONE' };
    const { aero, start, store } = setup({ [NEW]: [zone, tower] }, { sets: [OLD], selected });
    await start();
    expect(store.get().aero.sets).toEqual([NEW]);
    // The airspace has a new number too, but its name is there only once.
    expect(await aero.get(selected)).toMatchObject({ ref: { set: NEW, uid: 'zone' } });
  });

  it('a saved view without any such set shows nothing, but remembers it', async () => {
    const { aero, start, store, errors, asked } = setup({ [OTHER]: [zone] }, { sets: [OLD] });
    await start();
    expect(store.get().aero.sets).toEqual([OLD]);
    expect(aero.shownCount).toBe(0);
    expect(await aero.get({ set: OLD, uid: 'zone', name: 'ZONE' })).toBeNull();
    expect([errors, asked]).toEqual([[], []]);
  });

  it('own areas are seen at once, whatever kinds and classes were chosen', async () => {
    const view = { airspaces: false, kinds: ['tma'], classes: ['C'] };
    const { aero, start, store, tables, parts, replaceSets } = setup({}, view);
    await start();
    tables[OLD] = [
      { uid: 'mine', kind: 'other', group: 'other', icao_class: null, polygons: [[square(8, 50)]] },
    ];
    const more = {
      added: true,
      box: [8, 50, 9, 51] as [number, number, number, number],
      classes: [{ icaoClass: null, airspaces: 1 }],
    };
    replaceSets([setInfo(OLD, { ...more, kinds: [{ kind: 'other', group: 'other', airspaces: 1 }] })]);
    await start();
    expect(store.get().aero).toMatchObject({ sets: [OLD], airspaces: true });
    expect(store.get().aero.kinds).toEqual(expect.arrayContaining(['tma', 'other']));
    expect(aero.shownCount).toBe(1);
    expect(parts.reveal).toHaveBeenCalledExactlyOnceWith([8, 50, 9, 51]);
  });

  it('a set that is stored already comes on the map when it is added again', async () => {
    const { aero, start, store, settled, parts } = setup(
      { [OLD]: [route], [OTHER]: [zone] },
      { sets: [OTHER] },
    );
    parts.reveal.mockClear();
    await start();
    await aero.show(OLD);
    await settled();
    expect(store.get().aero.sets).toEqual([OTHER, OLD]);
    expect(aero.shownCount).toBe(1);
    await aero.show('test/ZZ/2026-01-01');
    expect(store.get().aero.sets).toEqual([OTHER, OLD]);
  });

  it('a download leaves the chosen kinds and the map alone', async () => {
    const { aero, start, store, tables, parts, replaceSets } = setup({}, { kinds: ['ctr'] });
    await start();
    tables[OLD] = [zone, tower];
    replaceSets([setInfo(OLD, { box: [8, 50, 9, 51] })]);
    await start();
    expect(store.get().aero.kinds).toEqual(['ctr']);
    expect(aero.shownCount).toBe(1);
    expect(parts.reveal).not.toHaveBeenCalled();
    // The viewer decides whether the map has to go there.
    expect(parts.arrived.mock.calls).toEqual([[[8, 50, 9, 51]]]);
  });

  it('have a box around those that are switched on and have one', async () => {
    const { aero, start, show, replaceSets } = setup({}, { sets: [OLD, 'files/nix/2026-01-01'] });
    expect(aero.box).toBeNull();
    replaceSets([setInfo(OLD, { box: [8, 50, 9, 51] }), setInfo(OTHER, { box: [12, 40, 13, 42] })]);
    await start();
    expect(aero.box).toEqual([8, 50, 9, 51]);
    show({ sets: [OLD, OTHER] });
    expect(aero.box).toEqual([8, 40, 13, 51]);
    show({ sets: [] });
    expect(aero.box).toBeNull();
  });

  it('an old answer that comes late does not take back a newer one', async () => {
    const { aero, api, start, replaceSets } = setup({ [OLD]: [zone] });
    await start();
    let late: (answer: Awaited<ReturnType<typeof api.aero>>) => void = () => undefined;
    const before = { online: true, sources: [], sets: [], damaged: [], countries: [] };
    api.aero.mockReturnValueOnce(new Promise((resolve) => (late = resolve)));
    void aero.reload();
    replaceSets([setInfo(OLD), setInfo(OTHER)]);
    await aero.reload();
    late(before);
    await vi.advanceTimersByTimeAsync(20);
    expect(aero.answer!.sets.map(({ id }) => id)).toEqual([OLD, OTHER]);
  });

  it('a removed set is not missed if the server tells of it at the same time', async () => {
    const { aero, api, start, store } = setup({ [OLD]: [zone] }, { sets: [OLD] });
    await start();
    const { aeroRemove } = api;
    const none: AeroAnswer = { online: true, sources: [], sets: [], damaged: [], countries: [] };
    const answerAfter = (ms: number) => () =>
      new Promise<AeroAnswer>((resolve) => setTimeout(() => resolve(none), ms));
    api.aeroRemove = async (id: string) => {
      await aeroRemove(id);
      // The page asks by itself, and then once more because of the event. The second answer counts.
      api.aero.mockImplementationOnce(answerAfter(3)).mockImplementationOnce(answerAfter(6));
      setTimeout(() => void aero.reload(), 1);
    };
    const removed = aero.remove(OLD);
    await vi.advanceTimersByTimeAsync(20);
    await removed;
    expect(store.get().aero.sets).toEqual([]);
    expect(aero.missing).toEqual([]);
  });

  it('names what a saved view wants and this computer does not have', async () => {
    const { aero, start, store } = setup({ [OLD]: [zone] }, { sets: [OLD, 'files/nix/2026-01-01'] });
    expect(aero.missing).toEqual([]);
    await start();
    expect(aero.missing).toEqual(['files/nix/2026-01-01']);
    // What the user himself removes is not missed.
    await aero.remove(OLD);
    expect(aero.missing).toEqual(['files/nix/2026-01-01']);
    expect(store.get().aero.sets).toEqual(['files/nix/2026-01-01']);
  });

  it('a removed set leaves the map', async () => {
    const { aero, start, settled } = setup({ [OLD]: [zone] }, { sets: [OLD] });
    await start();
    expect(aero.shownCount).toBe(1);
    await aero.remove(OLD);
    await settled();
    expect(aero.shownCount).toBe(0);
    expect(aero.isShown).toBe(false);
  });
});

describe('questions of the page', () => {
  it('gives the airspaces at a place, the highest first, with the volumes that are there', async () => {
    const upper = { ...zone, icao_class: 'C', lower_m: 762, upper_m: 2000 };
    const aside = { ...zone, polygons: [[square(20, 50)]] };
    const { aero, start, store } = setup({ [OLD]: [zone, upper, aside, tower, route] }, { sets: [OLD] });
    await start();
    expect(names(aero.at(8.5, 50.5))).toEqual(['TOWER', 'ZONE']);
    expect(aero.at(8.5, 50.5)[1]!.volumes).toHaveLength(2);
    expect((await aero.get({ set: OLD, uid: 'zone', name: '' }))!.volumes).toHaveLength(3);
    expect(names(aero.at(9.5, 51.5))).toEqual(['TOWER']);
    expect(aero.at(0, 0)).toEqual([]);
    store.set({ altitude: [2500, null] });
    expect(names(aero.at(8.5, 50.5))).toEqual(['TOWER']);
  });

  it('finds airspaces by several words, also those of hidden kinds', async () => {
    const { aero, start } = setup({ [OLD]: [tower, zone, route] }, { sets: [OLD] });
    await start();
    const find = (text: string) => names(aero.find(text, 9).airspaces);
    expect(find('zone')).toEqual(['ZONE']);
    expect(find('ctr zo')).toEqual(['ZONE']);
    expect(find('route')).toEqual(['ROUTE']);
    expect(find('zone nowhere')).toEqual([]);
    expect(find('  ')).toEqual([]);
    expect(names(aero.find('o', 2).airspaces)).toHaveLength(2);
    expect(aero.find('o', 2).more).toBe(1);
  });

  it('finds a restricted area by its number, as it stands on charts and however it is typed', async () => {
    const area = (uid: string, name: string, designator: string | null): VolumeRow => ({
      ...{ uid, name, designator, kind: 'restricted', group: 'special_use' },
      polygons: [[square(8, 50)]],
    });
    const { aero, start } = setup(
      {
        [OLD]: [
          area('a', 'BERGEN EAST', 'EDR1070'),
          area('b', 'ED-R107A MUNSTERLAGER', 'EDR107A'),
          area('c', 'BERGEN', 'EDR107'),
          area('d', 'ED-R 33 OTHER', null),
        ],
      },
      { sets: [OLD] },
    );
    await start();
    const find = (text: string) => names(aero.find(text, 9).airspaces);
    for (const text of ['ED-R107', 'ed r 107', 'EDR107', 'ED-R 107'])
      // The one that is meant first, then those that begin like it.
      expect(find(text), text).toEqual(['BERGEN', 'ED-R107A MUNSTERLAGER', 'BERGEN EAST']);
    expect(find('R107')).toHaveLength(3);
    expect(find('ed-r33')).toEqual(['ED-R 33 OTHER']);
    expect(find('bergen')).toEqual(['BERGEN', 'BERGEN EAST']);
  });

  it('counts each kind as if it were chosen, with the other filters', async () => {
    const { aero, start, store } = setup({ [OLD]: [zone, tower, route] }, { sets: [OLD], classes: ['D'] });
    await start();
    expect(aero.counts().kinds.get('airway')).toBe(1);
    store.set({ altitude: [2500, null] });
    expect(Object.fromEntries(aero.counts().kinds)).toEqual({ tma: 1 });
    expect(Object.fromEntries(aero.counts().classes)).toEqual({ D: 1 });
  });

  it('flies to an airspace of a set that is not on the map', async () => {
    const { aero, start, settled, parts } = setup({ [OLD]: [zone] });
    await start();
    aero.flyTo({ set: OLD, uid: 'zone', name: 'ZONE' });
    await settled();
    expect(parts.flyTo).toHaveBeenCalledWith([8, 50, 9, 51]);
  });

  it('loads the airports with the first search, and tells when they are there', async () => {
    const { aero, start, settled, asked } = setup({});
    await start();
    const told = vi.fn();
    aero.onChange(told);
    expect(aero.findAirports('xxaa', 5)).toEqual([]);
    await settled();
    expect(told).toHaveBeenCalled();
    expect(aero.findAirports('xxaa', 5)).toMatchObject([{ code: 'XXAA', name: 'Test' }]);
    expect(asked).toEqual(['airports']);
    // Looking for one does not put them on the map.
    expect(aero.isShown).toBe(false);
  });
});

describe('the layers', () => {
  const ids = (aero: Aero, scene: AeroScene) => {
    const { fills, lines, labels } = aero.layers(scene);
    return { fills: fills.map(({ id }) => id), lines: lines.map(({ id }) => id), labels: labels.length > 0 };
  };

  it('are the same objects until something changes', async () => {
    const { aero, start, scene, store, settled } = setup({ [OLD]: [zone, tower] }, { sets: [OLD] });
    await start();
    const first = aero.layers(scene);
    expect(aero.layers({ ...scene })).toBe(first);
    store.set({ camera: { ...store.get().camera, longitude: 8.6 } });
    expect(aero.layers(scene)).toBe(first);
    store.set({ altitude: [0, 1000] });
    await settled();
    expect(aero.layers(scene)).not.toBe(first);
    aero.forgetLayers();
    expect(aero.layers(scene).lines[0]).not.toBe(first.lines[0]);
  });

  it('have only the corners of what is shown, and new ones only after two levels of zoom', async () => {
    const { aero, start, scene, show, settled } = setup({ [OLD]: [zone, tower] }, { sets: [OLD] });
    await start();
    const outlines = (now = scene) =>
      (aero.layers(now).lines[0]!.props as unknown as { outlines: { marks: Uint32Array } }).outlines;
    const both = outlines();
    expect(outlines({ ...scene, zoom: 7.2 })).toBe(both);
    expect(outlines({ ...scene, zoom: 9 })).not.toBe(both);
    // Back again they are still there.
    expect(outlines()).toBe(both);
    show({ kinds: ['tma'] });
    await settled();
    expect(outlines().marks).toHaveLength(both.marks.length / 2);
  });

  it('mark the chosen airspace once, also if the filter hides it', async () => {
    const ref = { set: OLD, uid: 'route', name: 'ROUTE' };
    const { aero, start, scene, show, store, settled } = setup({ [OLD]: [zone, route] }, { sets: [OLD] });
    await start();
    expect(ids(aero, scene).lines).toEqual([`airspaces:${OLD}-lines`]);
    show({ selected: ref });
    aero.highlight(ref);
    await settled();
    expect(ids(aero, scene).lines).toEqual([`airspaces:${OLD}-lines`, `airspaces:${OLD}-selected-lines`]);
    store.set({ filter: { ...store.get().filter, area: { airspace: ref } } });
    show({ selected: null });
    aero.highlight(null);
    await settled();
    expect(ids(aero, scene).lines).toEqual([`airspaces:${OLD}-lines`, `airspaces:${OLD}-filter-lines`]);
  });

  it('have walls for the chosen one and no fills on the ground in 3D', async () => {
    const selected = { set: OLD, uid: 'zone', name: 'ZONE' };
    const { aero, start, scene, settled } = setup({ [OLD]: [zone, tower] }, { sets: [OLD], selected });
    await start();
    const flat = ids(aero, scene).fills;
    expect(flat).toContain(`airspaces:${OLD}-bands`);
    await settled();
    const inSpace = ids(aero, { ...scene, altitudeScale: 5 }).fills;
    expect(inSpace.filter((id) => !id.includes('selected'))).toEqual([]);
    expect(inSpace).toContain(`airspaces:${OLD}-selected-sides`);
  });

  it('choose names anew while a tilted map turns, but not for each picture', async () => {
    const { aero, start, scene, store, parts } = setup({ [OLD]: [zone, tower] }, { sets: [OLD] });
    await start();
    const tilted = { ...scene, altitudeScale: 5 };
    const first = aero.layers(tilted);
    parts.redraw.mockClear();
    for (let bearing = 1; bearing < 5; bearing++) store.set({ camera: { ...store.get().camera, bearing } });
    expect(parts.redraw).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(200);
    expect(parts.redraw).toHaveBeenCalledTimes(1);
    expect(aero.layers(tilted)).not.toBe(first);
  });

  it('are gone after the end', async () => {
    const { aero, start, scene, signals, settled } = setup({ [OLD]: [zone] }, { sets: [OLD] });
    await start();
    aero.destroy();
    expect(signals.get(OLD)!.aborted).toBe(true);
    await settled();
    expect(aero.layers(scene)).toEqual({ fills: [], lines: [], labels: [] });
  });
});
