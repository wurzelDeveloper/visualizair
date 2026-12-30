// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  DEFAULT_AERO,
  readState,
  sessionOf,
  splitSession,
  type DatasetSummary,
  type LastOpened,
  type LastView,
  type ViewerState,
} from '@visualizair/sdk';
import { datasetDefaults, fitState, initialState } from '../../sdk/src/state';
import { ServicesContext } from '../src/hooks';
import {
  bytesOf,
  changesOf,
  firstGoal,
  hadLongList,
  hasOtherTimes,
  noteOnKept,
  toKeep,
} from '../src/remember/kept';
import { Memory } from '../src/remember/Memory';
import { usePlaces, type Places } from '../src/remember/usePlaces';
import { NoticeList, useNotices } from '../src/status/Notices';
import { DAY, standInViewer } from './viewer';

const RUN = 'run 1';
const NOTHING: LastOpened = { run: RUN, place: null, dataset: null, general: null };
const FILTER: ViewerState['filter'] = { ...initialState().filter, text: 'DLH' };
const chosen = (amount: number): ViewerState['filter'] => ({
  ...FILTER,
  flights: { ids: Array.from({ length: amount }, (_, i) => 10_000_000 + i), label: 'Many', version: 'v1' },
});
const recording = (id: string) => ({ id, title: id, ...DAY, flights: 3 }) as DatasetSummary;

/** Keeps in memory what the page sends. */
function standInLast(opened: LastOpened = NOTHING, states: Record<string, unknown> = {}) {
  return {
    opened: vi.fn(async (_signal: AbortSignal) => opened),
    state: vi.fn(
      async (dataset: string | null, _signal: AbortSignal) =>
        (states[dataset ?? ''] ?? null) as LastView['state'],
    ),
    save: vi.fn(async (last: LastView, _keepalive?: boolean) => {
      if (last.state) states[last.dataset ?? ''] = last.state;
    }),
  };
}

const ended: (() => void)[] = [];
beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  history.replaceState(null, '', '/');
});
afterEach(() => {
  ended.splice(0).forEach((end) => end());
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('what is kept', () => {
  it('is the whole state, unless a list of flights is too long for the server', () => {
    const view = { ...initialState(), dataset: 'day', filter: chosen(100) };
    expect(toKeep(view, null).state).toMatchObject({ version: 1, filter: view.filter });
    // Too many to try, and too many bytes.
    for (const amount of [130_000, 300_000]) {
      const kept = toKeep({ ...view, filter: chosen(amount) }, DAY);
      expect(kept.state.filter).toEqual({ ...FILTER, flights: null });
      expect(hadLongList(kept.state)).toBe(true);
      expect(bytesOf(kept)).toBeLessThan(10_000);
    }
    expect(hadLongList(toKeep(view, null).state)).toBe(false);
    expect(hadLongList(null)).toBe(false);
  });

  it('does not write down the times of a whole recording, which may grow', () => {
    const all: [number, number] = [DAY.start, DAY.end];
    const view = { ...initialState(), dataset: 'day', timeWindow: all };
    const read = (change: Partial<ViewerState>) =>
      readState(toKeep({ ...view, ...change }, DAY).state, view.playback);
    expect(read({})).not.toHaveProperty('timeWindow');
    expect(read({ timeWindow: [1000, 1500] }).timeWindow).toEqual([1000, 1500]);
    const playing = { cursor: 1500, playback: { ...view.playback, window: all } };
    expect(read({ ...playing, timeWindow: [1400, 1500] })).toMatchObject({
      ...{ cursor: 1500, timeWindow: [1400, 1500], playback: { window: null } },
    });
    const longer = { start: 1000, end: 9000, version: 'v2' };
    const { state } = fitState(read({}), longer, { indexOf: () => 0 });
    expect({ ...datasetDefaults(longer, view.camera), ...state }.timeWindow).toEqual([1000, 9000]);
    expect(hasOtherTimes(toKeep(view, DAY).state, longer)).toBe(true);
    expect(hasOtherTimes(toKeep(view, DAY).state, DAY)).toBe(false);
    expect(hasOtherTimes(null, DAY)).toBe(false);
  });

  it('knows which part has changed', () => {
    const view = initialState();
    const playback = { ...view.playback, speed: 600 };
    expect(changesOf(view, { ...view })).toEqual({ general: false, state: false });
    expect(changesOf(view, { ...view, theme: 'dark', playback })).toEqual({ general: true, state: false });
    expect(changesOf(view, { ...view, filter: FILTER })).toEqual({ general: false, state: true });
  });

  it('is told if it hides something', () => {
    const open = { detail: DAY } as never;
    const all = { ...initialState(), timeWindow: [1000, 2000] as [number, number] };
    const note = (change: Partial<ViewerState>, isLong = false) =>
      noteOnKept({ ...all, ...change }, open, { state: change, hadLongList: isLong });
    const camera = { ...all.camera, zoom: 9 };
    expect(note({ selection: [1], camera })).toBeNull();
    const text = 'Continued with the filters of last time.';
    for (const change of [
      { filter: FILTER },
      { timeWindow: [1000, 1500] },
      { altitude: [null, 1000] },
    ] satisfies Partial<ViewerState>[])
      expect(note(change)).toEqual({ text, leavesOut: true });
    const long = 'The list of chosen flights was too long to keep.';
    expect(note({ filter: FILTER }, true)).toEqual({ text: `${text} ${long}`, leavesOut: true });
    expect(note({}, true)).toEqual({ text: long, leavesOut: false });
    // `fitState` has taken away a list that belongs to other files.
    const old = noteOnKept(all, open, { state: { filter: chosen(2) }, hadLongList: false });
    expect(old).toMatchObject({ leavesOut: false, text: expect.stringContaining('imported again') });
    const alone = { ...initialState(), altitude: [1000, null] as [number, null] };
    expect(noteOnKept(alone, null, { state: {}, hadLongList: false })?.text).toBe(
      'Continued with the altitude band of last time.',
    );
  });

  it('is not called a filter if it is none', () => {
    const open = { detail: DAY } as never;
    const all = { ...initialState(), timeWindow: [1000, 2000] as [number, number] };
    const text = (change: Partial<ViewerState>) =>
      noteOnKept({ ...all, ...change }, open, { state: change, hadLongList: false })?.text;
    expect(text({ showTracks: false })).toBe('The tracks are hidden, as you left them.');
    // The result has hidden them, and says so itself.
    const density = { analysis: 'density.map', params: {}, follow: false, layers: {} };
    expect(text({ showTracks: false, analyses: [density] })).toBeUndefined();
    const cursor = Date.parse('2026-05-01T00:03:16Z') / 1000;
    const playback = { ...all.playback, window: all.timeWindow };
    expect(text({ cursor, playback, timeWindow: [cursor - 60, cursor] })).toBe(
      'The playback stands where you left it, on 1 May at 00:03 UTC.',
    );
  });
});

it('begins with the address, then with what was open last, then with the first recording', () => {
  const list = [recording('a'), recording('b')];
  const last = { place: 'recording' as const, dataset: 'b' };
  expect(firstGoal('#a', list, last)).toEqual({ dataset: 'a' });
  expect(firstGoal('#~airspace', list, last)).toEqual({ dataset: null });
  expect(firstGoal('#gone', list, last)).toEqual({ dataset: 'b' });
  expect(firstGoal('', list, { ...last, dataset: null })).toEqual({ dataset: 'a' });
  expect(firstGoal('', list, NOTHING)).toEqual({ dataset: 'a' });
  expect(firstGoal('', list, null)).toEqual({ dataset: 'a' });
  expect(firstGoal('', [], NOTHING)).toBeNull();
  expect(firstGoal('', [], { ...last, place: 'airspace', dataset: null })).toEqual({ dataset: null });
});

describe('the memory', () => {
  function remember(opened?: LastOpened, states?: Record<string, unknown>) {
    vi.useFakeTimers();
    const stand = standInViewer();
    const last = standInLast(opened, states);
    const complain = vi.fn();
    const memory = new Memory(stand.viewer, last, complain);
    ended.push(memory.follow());
    memory.run = RUN;
    const saved = () => last.save.mock.calls.map(([{ dataset, state }]) => ({ dataset, ...state }));
    /** Two seconds without a change, in which only the place is written. */
    const look = async (dataset: string) => {
      await stand.viewer.openDataset(dataset);
      await vi.advanceTimersByTimeAsync(2000);
      expect(last.save.mock.lastCall![0]).toEqual({ dataset, general: null, state: null, version: 'v1' });
      last.save.mockClear();
    };
    return {
      ...stand,
      last,
      memory,
      complain,
      saved,
      look,
      wait: (ms: number) => vi.advanceTimersByTimeAsync(ms),
    };
  }

  it('writes nothing before something is open', async () => {
    const { store, last, wait } = remember();
    store.set({ theme: 'dark', altitude: [0, 1000] });
    await wait(10_000);
    dispatchEvent(new Event('pagehide'));
    expect(last.save).not.toHaveBeenCalled();
  });

  it('writes once for many changes, at most every two seconds', async () => {
    const { store, look, last, saved, wait } = remember();
    await look('day');
    for (let i = 1; i <= 30; i++) {
      store.set({ altitude: [i, null] });
      await wait(100);
    }
    expect(last.save).toHaveBeenCalledTimes(1);
    await wait(2000);
    expect(last.save).toHaveBeenCalledTimes(2);
    expect(saved()[1]).toMatchObject({ dataset: 'day', altitude: [30, null] });
    expect(last.save.mock.calls[1]![0].general).toBeNull();
    store.set({ theme: 'dark' });
    await wait(10_000);
    expect(last.save).toHaveBeenCalledTimes(3);
    expect(last.save.mock.lastCall![0]).toMatchObject({
      general: { version: 1, theme: 'dark' },
      state: null,
    });
  });

  it('writes only what is open if somebody looks at it, also if the map fits itself', async () => {
    const { store, viewer, look, last, wait } = remember();
    await look('day');
    const camera = { ...store.get().camera, zoom: 5.9 };
    store.set({ camera });
    await wait(10_000);
    dispatchEvent(new Event('pagehide'));
    expect(last.save).not.toHaveBeenCalled();
    dispatchEvent(new Event('pointerdown'));
    store.set({ camera: { ...camera, zoom: 8 } });
    await wait(2000);
    expect(last.save.mock.calls).toMatchObject([[{ general: null, state: { camera: { zoom: 8 } } }]]);
    last.save.mockClear();
    viewer.exploreAirspace();
    await wait(2000);
    expect(last.save.mock.calls).toEqual([[{ dataset: null, general: null, state: null, version: null }]]);
  });

  it('keeps what was set before the first recording was open', async () => {
    const { store, viewer, last, memory, wait } = remember({
      ...NOTHING,
      general: splitSession({ ...initialState(), theme: 'light' }).general,
    });
    memory.adopt((await memory.opened())!);
    store.set({ theme: 'dark' });
    await viewer.openDataset('a');
    await wait(2000);
    expect(last.save.mock.calls).toMatchObject([[{ dataset: 'a', general: { theme: 'dark' }, state: null }]]);
  });

  it('does not take what a reload brings back for a change', async () => {
    const { viewer, store, last, memory, look, wait } = remember();
    const view = { ...initialState(), dataset: 'a', theme: 'dark' as const, filter: FILTER };
    const rest = memory.adoptView(view);
    expect(store.get().theme).toBe('dark');
    expect(rest).toMatchObject({ filter: FILTER });
    expect(rest).not.toHaveProperty('theme');
    await look('a');
    await viewer.openDataset('a', rest);
    await wait(2000);
    expect(last.save.mock.calls.every(([{ general, state }]) => !general && !state)).toBe(true);
  });

  it('keeps the first change after the files of the open recording were replaced', async () => {
    const { store, viewer, files, look, last, wait } = remember();
    await look('a');
    files.version = 'v2';
    await viewer.openDataset('a', store.get());
    await wait(0);
    store.set({ theme: 'dark', filter: FILTER });
    await wait(2000);
    expect(last.save.mock.lastCall![0]).toMatchObject({
      ...{ dataset: 'a', general: { theme: 'dark' }, state: { filter: FILTER } },
    });
  });

  it('knows which recording was chosen, also if it could not read the last one', async () => {
    const { viewer, last, memory, wait } = remember();
    memory.run = null;
    await viewer.openDataset('a');
    await wait(10_000);
    expect(last.save).not.toHaveBeenCalled();
    await viewer.openDataset('b');
    await wait(2000);
    expect(last.save.mock.calls).toEqual([[{ dataset: 'b', general: null, state: null, version: 'v1' }]]);
  });

  it('waits for the end of the playback', async () => {
    const { store, look, last, saved, play, wait } = remember();
    await look('day');
    play(true);
    for (let i = 0; i < 40; i++) {
      store.set({ cursor: 1000 + i, timeWindow: [1000, 1000 + i + 1] });
      await wait(250);
    }
    expect(last.save).not.toHaveBeenCalled();
    play(false);
    await wait(2000);
    expect(saved()).toMatchObject([{ cursor: 1039 }]);
    // A filter in between is worth it.
    play(true);
    store.set({ filter: FILTER });
    await wait(2000);
    expect(last.save).toHaveBeenCalledTimes(2);
  });

  it('writes the last changes of a recording before another one takes its place', async () => {
    const { store, viewer, saved, look, wait } = remember();
    await look('a');
    const window: [number, number] = [1000, 1500];
    store.set({ filter: FILTER, playback: { speed: 60, trail: 1800, window } });
    await viewer.openDataset('b');
    await wait(0);
    // As it was, although closing it has ended the playback.
    expect(saved()).toMatchObject([{ dataset: 'a', filter: FILTER, playback: { window } }]);
    await wait(2000);
    expect(saved().slice(1)).toEqual([{ dataset: 'b' }]);
  });

  it('writes when the page closes, unless that is too much for the browser', async () => {
    const { store, look, last, wait } = remember();
    await look('a');
    store.set({ filter: FILTER });
    dispatchEvent(new Event('pagehide'));
    expect(last.save).toHaveBeenLastCalledWith(expect.objectContaining({ dataset: 'a' }), true);
    await wait(2000);
    dispatchEvent(new Event('pagehide'));
    expect(last.save).toHaveBeenCalledTimes(1);
    store.set({ filter: chosen(20_000) });
    dispatchEvent(new Event('pagehide'));
    expect(last.save).toHaveBeenCalledTimes(1);
    // That is why it does not wait long.
    await wait(300);
    expect(last.save).toHaveBeenCalledTimes(2);
  });

  it('writes when another tab comes to the front', async () => {
    const { store, look, last, wait } = remember();
    await look('a');
    store.set({ filter: FILTER });
    const state = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange'));
    state.mockRestore();
    await wait(0);
    expect(last.save).toHaveBeenCalledTimes(1);
  });

  it('writes again at the end of the page what may not have arrived', async () => {
    const { store, look, last, wait } = remember();
    await look('a');
    last.save.mockImplementationOnce(() => new Promise(() => undefined));
    store.set({ filter: FILTER });
    await wait(2000);
    dispatchEvent(new Event('pagehide'));
    expect(last.save.mock.calls[1]).toEqual([last.save.mock.calls[0]![0], true]);
  });

  it('opens another recording at once, although the server does not answer', async () => {
    const { store, viewer, look, last, memory, wait } = remember();
    await look('a');
    last.save.mockImplementation(() => new Promise(() => undefined));
    store.set({ filter: FILTER });
    const other = memory.stateOf('b');
    await wait(0);
    expect((await other).state).toEqual({});
    await viewer.openDataset('b');
    // What is on its way is known here.
    last.state.mockClear();
    expect((await memory.stateOf('a')).state.filter).toEqual(FILTER);
    expect(last.state).not.toHaveBeenCalled();
  });

  it('sends what has failed again, and then once more what is open', async () => {
    const { store, viewer, look, last, saved, wait } = remember();
    await look('a');
    last.save.mockRejectedValueOnce(new ApiError('No answer', 0));
    store.set({ filter: FILTER });
    await viewer.openDataset('b');
    await wait(2000);
    expect(saved()).toMatchObject([
      { dataset: 'a', filter: FILTER },
      { dataset: 'a', filter: FILTER },
      { dataset: 'b' },
    ]);
    // A recording that is gone is not sent for ever.
    last.save.mockRejectedValueOnce(new ApiError('There is no recording', 404));
    store.set({ filter: FILTER });
    await wait(2000);
    last.save.mockClear();
    store.set({ theme: 'dark' });
    await wait(2000);
    expect(last.save.mock.calls).toEqual([
      [{ dataset: 'b', general: expect.objectContaining({ theme: 'dark' }), state: null, version: 'v1' }],
    ]);
  });

  it('tells once that nothing can be kept, and tries again with the next change', async () => {
    const { store, viewer, last, complain, wait } = remember();
    last.save.mockRejectedValue(new ApiError('The view cannot be kept: disk full', 500));
    await viewer.openDataset('a');
    await wait(2000);
    store.set({ altitude: [1, null] });
    await wait(2000);
    expect(last.save).toHaveBeenCalledTimes(2);
    expect(complain.mock.calls).toEqual([['The view cannot be kept: disk full']]);
  });

  it('is silent when the server is gone, which the page tells anyway', async () => {
    const { viewer, last, complain, wait } = remember();
    last.save.mockRejectedValue(new ApiError('No answer', 0));
    await viewer.openDataset('a');
    await wait(2000);
    expect(complain).not.toHaveBeenCalled();
  });

  it('sends nothing to another server that has taken the place of the old one', async () => {
    const { store, last, memory, look, wait } = remember();
    await look('a');
    expect(await memory.isElsewhere()).toBe(false);
    last.save.mockRejectedValueOnce(new ApiError('No answer', 0));
    store.set({ filter: FILTER });
    await wait(2000);
    last.save.mockClear();
    last.opened.mockResolvedValue({ ...NOTHING, run: 'run 2' });
    expect(await memory.isElsewhere()).toBe(true);
    await wait(10_000);
    dispatchEvent(new Event('pagehide'));
    expect(last.save).not.toHaveBeenCalled();
  });

  it('waits long for a slow server while something is shown, and without an answer trusts no old view', async () => {
    const { last, memory, look, wait } = remember();
    await look('a');
    const slow = (ms: number) => () =>
      new Promise<LastOpened>((resolve) => setTimeout(() => resolve({ ...NOTHING, run: 'run 2' }), ms));
    last.opened.mockImplementationOnce(slow(5000));
    const isElsewhere = memory.isElsewhere();
    await wait(5000);
    expect(await isElsewhere).toBe(true);
    expect(memory.run).toBe('run 2');
    last.opened.mockRejectedValue(new ApiError('No answer', 0));
    expect(await memory.isElsewhere()).toBe(true);
    // Whoever does not know the first one cannot say that it is the same.
    last.opened.mockReset().mockResolvedValue(NOTHING);
    expect(await memory.isElsewhere()).toBe(true);
    expect(await memory.isElsewhere()).toBe(false);
  });

  it('says to which files a view belongs, and sends it no more if they are others', async () => {
    const { store, viewer, last, look, complain, files, wait } = remember();
    await look('a');
    const replaced = new ApiError('It was replaced', 409);
    last.save.mockRejectedValueOnce(replaced);
    store.set({ filter: FILTER });
    await wait(2000);
    expect(last.save.mock.lastCall![0]).toMatchObject({ dataset: 'a', version: 'v1', state: {} });
    last.save.mockClear();
    // What is shown then is kept, and nobody has to touch it for that. The old one is not even tried.
    files.version = 'v2';
    await viewer.openDataset('a', () => store.get());
    await wait(4000);
    expect(last.save.mock.calls.map(([{ version }]) => version)).toEqual(['v2']);
    expect(last.save.mock.lastCall![0]).toMatchObject({ dataset: 'a', state: { filter: { text: 'DLH' } } });

    // Nobody has changed anything: then what the server keeps stays.
    last.save.mockClear();
    files.version = 'v3';
    await viewer.openDataset('a', () => store.get());
    await wait(4000);
    expect(last.save.mock.calls).toEqual([[{ dataset: 'a', general: null, state: null, version: 'v3' }]]);

    // Another one is open by now, so nothing waits for it.
    last.save.mockRejectedValueOnce(replaced);
    store.set({ altitude: [1, null] });
    await viewer.openDataset('b');
    await wait(4000);
    last.save.mockClear();
    store.set({ altitude: [2, null] });
    await wait(4000);
    expect(last.save.mock.calls.map(([{ dataset }]) => dataset)).toEqual(['b']);
    expect(complain).not.toHaveBeenCalled();
  });

  it('takes over what is the same for all recordings, without a mark', async () => {
    const mark = { set: 's', uid: 'u', name: 'U' };
    const aero = { ...DEFAULT_AERO, sets: ['s'], selected: mark };
    const { general } = splitSession({ ...initialState(), theme: 'light', aero });
    const { store, memory } = remember({ ...NOTHING, general });
    memory.adopt((await memory.opened())!);
    expect(store.get()).toMatchObject({ theme: 'light', aero: { sets: ['s'], selected: null } });
  });

  it('takes the airspaces of an older version from the browser once', async () => {
    localStorage.setItem('visualizair.aero', JSON.stringify({ ...DEFAULT_AERO, sets: ['old'] }));
    const { store, viewer, memory, wait } = remember();
    memory.adopt((await memory.opened())!);
    expect(store.get().aero.sets).toEqual(['old']);
    // Not before the server has it, and that is not before somebody changes something.
    await viewer.openDataset('a');
    await wait(2000);
    expect(localStorage.getItem('visualizair.aero')).not.toBeNull();
    store.set({ aero: { ...store.get().aero, labels: false } });
    await wait(2000);
    expect(localStorage.getItem('visualizair.aero')).toBeNull();
  });

  it('takes damaged content as nothing', async () => {
    const { memory, store, complain } = remember(
      { ...NOTHING, general: { version: 99 } },
      { a: { filter: 7, version: 'x' } },
    );
    memory.adopt((await memory.opened())!);
    expect(store.get().theme).toBe('auto');
    expect(await memory.stateOf('a')).toMatchObject({ state: {}, hadLongList: false });
    memory.tellUnread();
    expect(complain).not.toHaveBeenCalled();
  });

  it('asks twice, says that there was no answer, and overwrites nothing then', async () => {
    const { last, memory, viewer, store, complain, saved, wait } = remember(NOTHING, { a: { cursor: 1500 } });
    last.state.mockRejectedValueOnce(new Error('no'));
    expect((await memory.stateOf('a')).state.cursor).toBe(1500);
    last.opened.mockRejectedValue(new Error('no'));
    last.state.mockRejectedValue(new Error('no'));
    expect(await memory.opened()).toBeNull();
    expect(last.opened).toHaveBeenCalledTimes(2);
    expect((await memory.stateOf('a')).state).toEqual({});
    await viewer.openDataset('a');
    memory.tellUnread();
    memory.tellUnread();
    expect(complain.mock.calls).toEqual([['The filters and settings of last time could not be read.']]);
    await wait(10_000);
    expect(last.save).not.toHaveBeenCalled();
    store.set({ altitude: [1, null] });
    await wait(2000);
    expect(saved()).toMatchObject([{ dataset: 'a', altitude: [1, null] }]);
    expect(last.save.mock.calls[0]![0].general).toBeNull();
  });

  it('does not wait long for an answer', async () => {
    vi.spyOn(AbortSignal, 'timeout').mockImplementation((ms) => {
      const controller = new AbortController();
      setTimeout(() => controller.abort(), ms);
      return controller.signal;
    });
    const { last, memory, wait } = remember();
    last.opened.mockImplementation(
      (signal) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason))),
    );
    const answer = memory.opened();
    await wait(2000);
    expect(await answer).toBeNull();
    expect(last.opened).toHaveBeenCalledTimes(1);
  });
});

describe('the page', () => {
  async function start(
    list: string[],
    opened?: Omit<LastOpened, 'run'>,
    states?: Record<string, unknown>,
    damaged?: string,
    prepare: (last: ReturnType<typeof standInLast>) => void = () => undefined,
  ) {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    const stand = standInViewer(damaged);
    const last = standInLast({ ...NOTHING, ...opened }, states);
    prepare(last);
    let places!: Places;
    function Page() {
      const notices = useNotices();
      places = usePlaces(notices);
      return <NoticeList notices={notices} />;
    }
    const element = document.body.appendChild(document.createElement('div'));
    const root = createRoot(element);
    ended.push(() => {
      act(() => root.unmount());
      element.remove();
    });
    const datasets = vi.fn(async () => list.map(recording));
    const services = { viewer: stand.viewer, last, datasets };
    await act(async () =>
      root.render(
        <ServicesContext value={services as never}>
          <Page />
        </ServicesContext>,
      ),
    );
    const button = (text: string) =>
      [...element.querySelectorAll('button')].find(({ textContent }) => textContent === text)!;
    return {
      ...{ ...stand, last, datasets, element, button, places: () => places },
      go: (id: string | null) => act(async () => (id === null ? places.explore() : places.open(id))),
    };
  }
  const filtered = (dataset: string) => sessionOf({ ...initialState(), dataset, filter: FILTER });
  const { general } = splitSession({ ...initialState(), theme: 'light' });

  it('goes on with the last recording, and says that it has filters', async () => {
    const { store, element, button, viewer } = await start(
      ['a', 'b'],
      { place: 'recording', dataset: 'b', general },
      { b: filtered('b') },
    );
    expect(store.get()).toMatchObject({ dataset: 'b', theme: 'light', filter: { text: 'DLH' } });
    expect(location.hash).toBe('#b');
    expect(element.textContent).toContain('Continued with the filters of last time.');
    await act(async () => button('Start fresh').click());
    expect(viewer.startFresh).toHaveBeenCalled();
    expect(store.get()).toMatchObject({ dataset: 'b', theme: 'light', filter: { text: '' } });
    expect(element.textContent).toBe('');
  });

  it('takes the message away when the filters go, and when another recording opens', async () => {
    const states = { a: filtered('a'), b: filtered('b') };
    const { store, element, go } = await start(['a', 'b'], NOTHING, states);
    expect(element.textContent).toContain('Continued');
    // Neither the clock nor a result that hides the tracks changes a filter.
    await act(async () => store.set({ theme: 'dark', selection: [1], cursor: 1500, showTracks: false }));
    expect(element.textContent).toContain('Continued');
    // It is not the one of last time any more, and **Start fresh** would take away what somebody has just typed.
    await act(async () => store.set({ filter: { ...FILTER, text: 'EWG' } }));
    expect(element.textContent).toBe('');
    await go('b');
    expect(element.textContent).toContain('Continued');
    await act(async () => store.set({ filter: { ...FILTER, text: '' } }));
    await go('a');
    expect(element.textContent).toContain('Continued');
    // Back to the other one, which has no filters any more.
    await go('b');
    expect(element.textContent).toBe('');
  });

  it('takes the message about the playback away when it goes on, and the one about tracks with them', async () => {
    const window: [number, number] = [DAY.start, DAY.end];
    const playing = { cursor: 1500, playback: { ...initialState().playback, window } };
    const { store, element, go } = await start(['a', 'b'], NOTHING, {
      a: sessionOf({ ...initialState(), dataset: 'a', timeWindow: [1400, 1500], ...playing }),
      b: sessionOf({ ...initialState(), dataset: 'b', timeWindow: window, showTracks: false }),
    });
    expect(element.textContent).toContain('The playback stands');
    await act(async () => store.set({ cursor: 1501, timeWindow: [1401, 1501] }));
    expect(element.textContent).toBe('');
    await go('b');
    expect(element.textContent).toContain('The tracks are hidden');
    await act(async () => store.set({ showTracks: true }));
    expect(element.textContent).toBe('');
  });

  it('lets what is set now stay when another recording is opened', async () => {
    const other = {
      ...initialState(),
      theme: 'dark' as const,
      playback: { speed: 9, trail: 9, window: null },
    };
    const { store, go } = await start(['a', 'b'], NOTHING, { b: sessionOf(other) });
    await act(async () => store.set({ theme: 'light', playback: { speed: 600, trail: 60, window: null } }));
    await go('b');
    expect(store.get()).toMatchObject({ theme: 'light', playback: { speed: 600, trail: 60 } });
  });

  it('is the same after a reload, without a message', async () => {
    const view = { ...initialState(), dataset: 'a', filter: { ...FILTER, text: 'TAB' } };
    sessionStorage.setItem('visualizair.view', JSON.stringify({ ...sessionOf(view), run: RUN }));
    history.replaceState(null, '', '#a');
    const { store, element, last } = await start(['a'], NOTHING, { a: filtered('a') });
    expect(store.get().filter.text).toBe('TAB');
    expect(last.state).not.toHaveBeenCalled();
    expect(element.textContent).toBe('');
  });

  it('goes on with what the server knows after a new start of it, whatever the tab has shown', async () => {
    const view = { ...initialState(), dataset: 'a', filter: { ...FILTER, text: 'TAB' } };
    sessionStorage.setItem('visualizair.view', JSON.stringify({ ...sessionOf(view), run: 'run 0' }));
    const { store } = await start(['a'], NOTHING, { a: filtered('a') });
    expect(store.get().filter.text).toBe('DLH');
  });

  it('starts over without what was kept, and puts the defaults in its place', async () => {
    sessionStorage.setItem('visualizair.startOver', 'yes');
    history.replaceState(null, '', '#a');
    const { store, last, element } = await start(
      ['a'],
      { place: 'recording', dataset: 'a', general },
      { a: filtered('a') },
    );
    expect(store.get()).toMatchObject({ theme: 'auto', filter: { text: '' } });
    expect(element.textContent).toBe('');
    dispatchEvent(new Event('pagehide'));
    expect(last.save.mock.lastCall![0]).toMatchObject({
      ...{ dataset: 'a', general: { theme: 'auto' }, state: { filter: { text: '' } } },
    });
    expect(sessionStorage.getItem('visualizair.startOver')).toBeNull();
  });

  it('opens a recording that a notebook wants as it was left', async () => {
    const { viewer, store, element } = await start(['a', 'b'], NOTHING, { b: filtered('b') });
    await act(async () => viewer.openWith!('b'));
    expect(store.get()).toMatchObject({ dataset: 'b', filter: { text: 'DLH' } });
    expect(element.textContent).toContain('Continued');
  });

  it('leaves the view as it is when the files change, unless they are those of another server', async () => {
    const { viewer, store, last } = await start(['a'], NOTHING, { a: filtered('a') });
    await act(async () => store.set({ filter: { ...FILTER, text: 'NOW' } }));
    await act(async () => viewer.openWith!('a'));
    expect(store.get().filter.text).toBe('NOW');
    last.state.mockResolvedValue(filtered('a'));
    last.opened.mockResolvedValue({ ...NOTHING, run: 'run 2' });
    await act(async () => viewer.openWith!('a'));
    expect(store.get().filter.text).toBe('DLH');
  });

  it('keeps what somebody types while the new files are loading', async () => {
    const { viewer, store } = await start(['a'], NOTHING, { a: filtered('a') });
    const open = viewer.openDataset.getMockImplementation()!;
    viewer.openDataset.mockImplementationOnce(async (id, state) => {
      store.set({ filter: { ...FILTER, text: 'LATE' } });
      await open(id, state);
    });
    await act(async () => viewer.openWith!('a'));
    expect(store.get().filter.text).toBe('LATE');
  });

  it('shows all times again if the open recording gets more of them, but leaves a chosen window', async () => {
    const { viewer, store, files } = await start(['a']);
    files.end = 9000;
    await act(async () => viewer.openWith!('a'));
    expect(store.get().timeWindow).toEqual([1000, 9000]);
    expect(viewer.fitDataset).toHaveBeenCalledTimes(1);
    await act(async () => store.set({ timeWindow: [1000, 1500] }));
    await act(async () => viewer.openWith!('a'));
    expect(store.get().timeWindow).toEqual([1000, 1500]);
    expect(viewer.fitDataset).toHaveBeenCalledTimes(1);
  });

  it('keeps the place of the map at which the airspaces were chosen', async () => {
    const { store, last, go } = await start(['a']);
    const camera = { ...store.get().camera, longitude: 30 };
    await act(async () => store.set({ camera }));
    await go(null);
    dispatchEvent(new Event('pagehide'));
    expect(last.save.mock.lastCall![0]).toMatchObject({ dataset: null, state: { camera } });
  });

  it('shows the whole recording if it has other times than last time', async () => {
    const state = (end: number) => ({ a: { ...filtered('a'), period: [DAY.start, end] } });
    const same = await start(['a'], NOTHING, state(DAY.end));
    expect(same.viewer.fitDataset).not.toHaveBeenCalled();
    const other = await start(['a'], NOTHING, state(DAY.end - 500));
    expect(other.viewer.fitDataset).toHaveBeenCalled();
  });

  it('does not open the first recording while it asks for the last one', async () => {
    let answer = () => {};
    const { emit, viewer, store, datasets } = await start(['a', 'b'], undefined, {}, undefined, (last) =>
      last.opened.mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            answer = () => resolve({ ...NOTHING, place: 'recording', dataset: 'b', general });
          }),
      ),
    );
    await act(async () => emit('datasets', [recording('a'), recording('b')]));
    expect(viewer.openDataset).not.toHaveBeenCalled();
    await act(async () => answer());
    expect(store.get()).toMatchObject({ dataset: 'b', theme: 'light' });
    expect(datasets).toHaveBeenCalledTimes(1);
  });

  it('opens the airspaces alone where they were, and at the place of the map when they are chosen', async () => {
    const camera = { ...initialState().camera, longitude: 20 };
    const alone = sessionOf({ ...initialState(), camera, altitude: [null, 3000] });
    const { viewer, element, go, places } = await start(
      ['a'],
      { place: 'airspace', dataset: null, general: null },
      { '': alone },
    );
    expect(viewer.exploreAirspace).toHaveBeenLastCalledWith(expect.objectContaining({ camera }));
    expect(location.hash).toBe('#~airspace');
    expect(element.textContent).toContain('Continued with the altitude band of last time.');
    expect(places().opening).toBeNull();
    await go('a');
    expect(location.hash).toBe('#a');
    await go(null);
    expect(viewer.exploreAirspace.mock.lastCall![0]).toMatchObject({ altitude: [null, 3000] });
    expect(viewer.exploreAirspace.mock.lastCall![0]).not.toHaveProperty('camera');
  });

  it('opens a recording by itself only while nothing is open', async () => {
    const { viewer, emit, datasets, element, button } = await start([]);
    expect(viewer.openDataset).not.toHaveBeenCalled();
    datasets.mockResolvedValue([recording('new')]);
    await act(async () => emit('datasets', [recording('new')]));
    expect(viewer.openDataset).toHaveBeenCalledTimes(1);
    await act(async () => viewer.exploreAirspace());
    await act(async () => emit('datasets', [recording('new'), recording('newer')]));
    expect(viewer.openDataset).toHaveBeenCalledTimes(1);
    expect(location.hash).toBe('#~airspace');
    expect(element.textContent).toBe('There is a new recording: “newer”.Open it');
    await act(async () => button('Open it').click());
    expect(viewer.current!.detail.id).toBe('newer');
    expect(element.textContent).toBe('');
  });

  it('follows a notebook that opens a recording', async () => {
    const { viewer } = await start(['a'], { place: 'airspace', dataset: null, general: null });
    await act(async () => viewer.openDataset('a'));
    expect(location.hash).toBe('#a');
  });

  it('opens only the last one that was asked for', async () => {
    const { viewer, last, places } = await start(['a', 'b', 'c']);
    let answer = (_state: null) => {};
    last.state.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    await act(async () => {
      places().open('b');
      await vi.waitFor(() => expect(last.state).toHaveBeenLastCalledWith('b', expect.anything()));
      places().open('c');
    });
    await act(async () => answer(null));
    expect(viewer.current!.detail.id).toBe('c');
    expect(viewer.openDataset.mock.calls.map(([id]) => id)).toEqual(['a', 'c']);
  });

  it('says why nothing opens, and keeps nothing then', async () => {
    const { viewer, last, places, element, go } = await start(['bad', 'good'], NOTHING, {}, 'bad');
    expect(places()).toMatchObject({ problem: 'bad is damaged', opening: null });
    dispatchEvent(new Event('pagehide'));
    expect(last.save).not.toHaveBeenCalled();
    await go('good');
    expect(places().problem).toBeNull();
    // Once something is open, it is a message, and what is open stays.
    await go('bad');
    expect(places().problem).toBeNull();
    expect(element.textContent).toBe('bad is damaged');
    expect(viewer.current!.detail.id).toBe('good');
  });
});
