import { readSession, sessionOf, type Store, type ViewerState } from '@visualizair/sdk';

/** Belongs to this tab and is gone with it. */
const KEY = 'visualizair.view';
const WRITE_MS = 500;

/** Keeps what is shown, so that a reload changes nothing. Returns the function that ends it. */
export function keepView(store: Store<ViewerState>): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const write = () => {
    clearTimeout(timer);
    timer = undefined;
    if (store.get().dataset === null) return;
    try {
      sessionStorage.setItem(KEY, JSON.stringify(sessionOf(store.get())));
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

/** The view from before the reload, if it showed this dataset. */
export function keptView(dataset: string): Partial<ViewerState> | undefined {
  try {
    const view = readSession(JSON.parse(sessionStorage.getItem(KEY) ?? 'null'));
    return view.dataset === dataset ? view : undefined;
  } catch {
    return undefined;
  }
}

/** The name of a dataset after the # of the address, or null if it is not one that could be read. */
export function datasetInAddress(hash: string): string | null {
  try {
    return decodeURIComponent(hash.slice(1)) || null;
  } catch {
    return null;
  }
}
