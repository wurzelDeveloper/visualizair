import { readSession, sessionOf, type ViewerApi, type ViewerState } from '@visualizair/sdk';

/** Belongs to this tab and is gone with it. */
const KEY = 'visualizair.view';
const START_OVER = 'visualizair.startOver';
const WRITE_MS = 500;

/**
 * Keeps what is shown, so that a reload changes nothing. `run` is the start of the server that the page talks to. Returns
 * the function that ends it.
 */
export function keepView(viewer: ViewerApi, run: () => string | null): () => void {
  const { store } = viewer;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const write = () => {
    clearTimeout(timer);
    timer = undefined;
    if (viewer.place === null) return;
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ ...sessionOf(store.get()), run: run() }));
    } catch {
      // Private windows may refuse to store. A reload then begins anew.
    }
  };
  const stop = store.subscribe(null, () => (timer ??= setTimeout(write, WRITE_MS)));
  addEventListener('pagehide', write);
  return () => {
    clearTimeout(timer);
    stop();
    removeEventListener('pagehide', write);
  };
}

/**
 * The view from before the reload, if it showed this recording, or for null the airspaces alone. After a new start of the
 * server it does not count: that may show another recording of the same name, and it knows itself what was open last.
 */
export function keptView(dataset: string | null, run: string | null): Partial<ViewerState> | undefined {
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) ?? 'null');
    const view = readSession(kept);
    return view.dataset === dataset && (run === null || kept.run === run) ? view : undefined;
  } catch {
    return undefined;
  }
}

/** Loads the page anew, without what was kept. For when that is what breaks it. */
export function startOver(): void {
  try {
    sessionStorage.removeItem(KEY);
    sessionStorage.setItem(START_OVER, 'yes');
  } catch {
    // Without storage the page can only try once more.
  }
  location.reload();
}

/** Whether `startOver` has loaded the page. Only the first one to ask gets to know it. */
export function isStartOver(): boolean {
  try {
    const answer = sessionStorage.getItem(START_OVER) !== null;
    sessionStorage.removeItem(START_OVER);
    return answer;
  } catch {
    return false;
  }
}

/** Stands in the address for the airspaces alone. The id of a recording never has a ~. */
export const AIRSPACE = '~airspace';

/** So that a reload and a link lead here again. `dataset` null: the airspaces alone. */
export function putInAddress(dataset: string | null): void {
  history.replaceState(null, '', `#${encodeURIComponent(dataset ?? AIRSPACE)}`);
}

/** What stands after the # of the address: the id of a recording or `AIRSPACE`. Null if it cannot be read. */
export function placeInAddress(hash: string): string | null {
  try {
    return decodeURIComponent(hash.slice(1)) || null;
  } catch {
    return null;
  }
}
