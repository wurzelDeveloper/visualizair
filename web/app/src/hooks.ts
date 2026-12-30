import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type RefObject,
} from 'react';
import type { Moments, OpenDataset, ViewerApi, ViewerEvents, ViewerState } from '@visualizair/sdk';
import type { Services } from './services';

export const ServicesContext = createContext<Services | null>(null);

/** Counts up after every change of the colours, for what is drawn on a canvas and cannot use CSS variables. */
export const LookContext = createContext(0);

export function useServices(): Services {
  const services = useContext(ServicesContext);
  if (!services) throw new Error('ServicesContext is missing');
  return services;
}

export const useViewer = (): ViewerApi => useServices().viewer;

/**
 * Part of the shared state. The component renders again only when the result of `select` changes, so it must return
 * a plain value or an object that lies in the state. Playback changes `timeWindow` and `cursor` for every frame:
 * never select those as they are.
 */
export function useSelect<T>(key: keyof ViewerState, select: (state: Readonly<ViewerState>) => T): T {
  const { store } = useViewer();
  const subscribe = useCallback((changed: () => void) => store.subscribe([key], changed), [store, key]);
  return useSyncExternalStore(subscribe, () => select(store.get()));
}

type Calm = Exclude<keyof ViewerState, 'timeWindow' | 'cursor' | 'camera'>;
export const useStateKey = <K extends Calm>(key: K): ViewerState[K] => useSelect(key, (state) => state[key]);

/** The open dataset, new after every change of the filter. */
export function useCurrent(): OpenDataset | null {
  const viewer = useViewer();
  const subscribe = useCallback(
    (changed: () => void) => {
      const stops = [viewer.on('dataset', changed), viewer.on('filtered', changed)];
      return () => stops.forEach((stop) => stop());
    },
    [viewer],
  );
  return useSyncExternalStore(subscribe, () => viewer.current);
}

/** Whether a recording is open or the airspaces alone; null at the start, before one of them is there. */
export function usePlace(): ViewerApi['place'] {
  const viewer = useViewer();
  // Together with `useCurrent`: the event of the recording comes first, and both are right by then.
  const subscribe = useCallback(
    (changed: () => void) => {
      const stops = [viewer.on('dataset', changed), viewer.on('place', changed)];
      return () => stops.forEach((stop) => stop());
    },
    [viewer],
  );
  return useSyncExternalStore(subscribe, () => viewer.place);
}

/** Whether a recording is open, for what else is said or offered beside airspaces. */
export const useHasFlights = (): boolean => useSelect('dataset', ({ dataset }) => dataset !== null);

/** The time limits for events, null without any. During playback they are those from before, so nothing renders. */
export function useMoments(): Moments | null {
  const viewer = useViewer();
  const subscribe = useCallback(
    (changed: () => void) => {
      const stops = [
        viewer.store.subscribe(['timeWindow', 'recurring', 'playback'], changed),
        viewer.on('dataset', changed),
      ];
      return () => stops.forEach((stop) => stop());
    },
    [viewer],
  );
  return useSyncExternalStore(subscribe, () => viewer.moments);
}

export function useViewerEvent<K extends keyof ViewerEvents>(
  event: K,
  listener: (value: ViewerEvents[K]) => void,
): void {
  const viewer = useViewer();
  const latest = useRef(listener);
  useEffect(() => {
    latest.current = listener;
  });
  useEffect(() => viewer.on(event, (value) => latest.current(value)), [viewer, event]);
}

export interface PlaybackState {
  playing: boolean;
  /** Playing or paused in between: there is a cursor. */
  active: boolean;
  speed: number;
  trail: number;
}

export function usePlayback(): PlaybackState {
  const { playback } = useViewer();
  const [state, setState] = useState(() => ({
    playing: playback.playing,
    speed: playback.speed,
    trail: playback.trail,
  }));
  useEffect(() => {
    const read = () => setState({ playing: playback.playing, speed: playback.speed, trail: playback.trail });
    read();
    return playback.onChange(read);
  }, [playback]);
  const active = useSelect('cursor', (state) => state.cursor !== null);
  return { ...state, active };
}

/** A setting of the page itself, such as the width of a panel. It stays in this browser. */
export function useSetting<T>(name: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const stored = localStorage.getItem(`visualizair.${name}`);
      const parsed: unknown = stored === null ? null : JSON.parse(stored);
      return typeof parsed === typeof initial && Array.isArray(parsed) === Array.isArray(initial)
        ? (parsed as T)
        : initial;
    } catch {
      return initial;
    }
  });
  const store = useCallback(
    (next: T) => {
      setValue(next);
      try {
        localStorage.setItem(`visualizair.${name}`, JSON.stringify(next));
      } catch {
        // Private windows may refuse to store. The setting then lasts until the page is closed.
      }
    },
    [name],
  );
  return [value, store];
}

const kept = new Map<string, unknown>();

/** Like `useState`, but the value outlasts the component, for example while another tab is open. */
export function useKept<T>(key: string, initial: T): [T, (value: T) => void] {
  const [, render] = useState(0);
  const set = useCallback(
    (next: T) => {
      kept.set(key, next);
      render((count) => count + 1);
    },
    [key],
  );
  return [kept.has(key) ? (kept.get(key) as T) : initial, set];
}

/** Size of an element in CSS pixels, [0, 0] before the first layout. */
export function useSize(ref: RefObject<HTMLElement | null>): [number, number] {
  const [size, setSize] = useState<[number, number]>([0, 0]);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.contentRect;
      setSize([width, height]);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (changed: () => void) => {
      const media = matchMedia(query);
      media.addEventListener('change', changed);
      return () => media.removeEventListener('change', changed);
    },
    [query],
  );
  return useSyncExternalStore(subscribe, () => matchMedia(query).matches);
}

/** Tells the viewer how much of the map a panel covers. What the camera goes to is centred in the rest. */
export function useInset(
  side: 'right' | 'bottom',
  panel: RefObject<HTMLElement | null>,
  size?: number,
): void {
  const viewer = useViewer();
  useEffect(() => {
    const { offsetWidth = 0, offsetHeight = 0 } = panel.current ?? {};
    return cover(viewer, side, side === 'right' ? offsetWidth : offsetHeight);
  }, [viewer, side, panel, size]);
}

/** Tells the viewer which corner of the map the legends in `foot` cover. `isOpen`: a card is, which can hide them. */
export function useCorner(foot: RefObject<HTMLElement | null>, isOpen: boolean): void {
  const viewer = useViewer();
  useEffect(() => {
    const element = foot.current;
    if (!element) return;
    const set = (corner?: { width: number; height: number }) => {
      viewer.insets = { top: 0, right: 0, bottom: 0, left: 0, ...viewer.insets, corner };
    };
    const measure = () => {
      const width = element.querySelector<HTMLElement>('.legends')?.offsetWidth ?? 0;
      set(width > 0 ? { width: width + FOOT_MARGIN, height: element.offsetHeight + FOOT_MARGIN } : undefined);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => {
      observer.disconnect();
      set();
    };
  }, [viewer, foot, isOpen]);
}

/** Pixels between the legends and the edge of the map. */
const FOOT_MARGIN = 10;

/** The function that it returns gives the edge free again. */
export function cover(viewer: ViewerApi, side: 'left' | 'right' | 'bottom', pixels: number): () => void {
  const set = (value: number) => {
    viewer.insets = { top: 0, right: 0, bottom: 0, left: 0, ...viewer.insets, [side]: value };
  };
  set(pixels);
  return () => set(0);
}
