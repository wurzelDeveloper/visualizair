import { vi } from 'vitest';
import { createStore, type OpenDataset, type ViewerApi, type ViewerState } from '@visualizair/sdk';
import { datasetDefaults, fitState, initialState } from '../../sdk/src/state';

export const DAY = { start: 1000, end: 2000 };
const CAMERA = { longitude: 9, latitude: 51, zoom: 6, pitch: 0, bearing: 0 };
type Event = 'dataset' | 'place' | 'datasets';

/** Opens and closes recordings like the real viewer, as far as the page can tell. They last from 1000 to 2000. */
export function standInViewer(damaged?: string) {
  const store = createStore<ViewerState>(initialState());
  const listeners = new Map<string, Set<(value: never) => void>>();
  const clocks = new Set<() => void>();
  const emit = (event: Event, value: unknown) =>
    [...(listeners.get(event) ?? [])].forEach((listener) => listener(value as never));
  const playback = {
    playing: false,
    speed: 60,
    trail: 1800,
    onChange: (listener: () => void) => {
      clocks.add(listener);
      return () => void clocks.delete(listener);
    },
  };
  /** Of all recordings, until a test gives them new files. */
  const files = { version: 'v1', ...DAY };
  const viewer = {
    ...{ store, playback, current: null as OpenDataset | null, place: null as ViewerApi['place'] },
    on(event: string, listener: (value: never) => void) {
      listeners.set(event, (listeners.get(event) ?? new Set()).add(listener));
      return () => void listeners.get(event)!.delete(listener);
    },
    openDataset: vi.fn(
      async (id: string, wanted: Partial<ViewerState> | (() => Partial<ViewerState>) = {}) => {
        if (id === damaged) throw new Error(`${id} is damaged`);
        const asked = typeof wanted === 'function' ? wanted() : wanted;
        close();
        const detail = { id, title: id, ...files };
        viewer.current = { detail } as OpenDataset;
        const before = viewer.place;
        viewer.place = 'recording';
        const { state } = fitState(asked, detail, {
          indexOf: () => 0,
        });
        store.set({ ...datasetDefaults(detail as never, CAMERA), ...state, dataset: id });
        emit('dataset', viewer.current);
        if (before !== 'recording') emit('place', 'recording');
      },
    ),
    exploreAirspace: vi.fn(({ altitude, camera }: Partial<ViewerState> = {}) => {
      const wasOpen = close();
      const before = viewer.place;
      viewer.place = 'airspace';
      const place = camera ?? store.get().camera;
      const defaults = datasetDefaults({ start: 0, end: 0 }, place);
      store.set({ ...defaults, dataset: null, altitude: altitude ?? [null, null] });
      if (wasOpen) emit('dataset', null);
      if (before !== 'airspace') emit('place', 'airspace');
    }),
    openWith: null as ViewerApi['openWith'],
    fitDataset: vi.fn(),
    startFresh: vi.fn(() => store.set(datasetDefaults(viewer.current?.detail ?? DAY, CAMERA))),
  };
  /** Like the real one, it ends the playback of the old recording while that is still in the state. */
  function close(): boolean {
    const wasOpen = viewer.current !== null;
    viewer.current = null;
    store.set({ playback: { ...store.get().playback, window: null } });
    return wasOpen;
  }
  return {
    ...{ viewer: viewer as typeof viewer & ViewerApi, store, emit, files },
    play: (playing: boolean) => {
      playback.playing = playing;
      clocks.forEach((listener) => listener());
    },
  };
}
