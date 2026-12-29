import { useEffect, useReducer } from 'react';
import { flushSync } from 'react-dom';
import { readSession, type AeroApi, type AeroView, type ViewerApi } from '@visualizair/sdk';
import { useViewer } from '../hooks';

/** The aeronautical data. Renders again when some of it was loaded or changed. */
export function useAero(): AeroApi {
  const { aero } = useViewer();
  const [, changed] = useReducer((count: number) => count + 1, 0);
  useEffect(() => aero.onChange(changed), [aero]);
  return aero;
}

export const setAero = (viewer: ViewerApi, patch: Partial<AeroView>): void =>
  viewer.store.set({ aero: { ...viewer.store.get().aero, ...patch } });

/** Marks something, with its card at once: what the camera goes to next then comes to the part of the map beside it. */
export const showCard = (viewer: ViewerApi, patch: Partial<AeroView>): void =>
  flushSync(() => setAero(viewer, patch));

const KEY = 'visualizair.aero';

export const NOTHING_MARKED = { selected: null, selectedProcedure: null };

/**
 * What of the aeronautical data is shown is meant for every recording, so the browser keeps it. A saved view, or the one
 * from before a reload, comes with its own. Returns the function that ends it.
 */
export function keepAero({ store }: ViewerApi): () => void {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(KEY) ?? 'null');
    const { aero } = readSession({ aero: kept });
    if (aero) store.set({ aero: { ...aero, ...NOTHING_MARKED } });
  } catch {
    // Nothing kept, or nothing that can be read.
  }
  return store.subscribe(['aero'], ({ aero }) => {
    try {
      localStorage.setItem(KEY, JSON.stringify({ ...aero, ...NOTHING_MARKED }));
    } catch {
      // Private windows may refuse to store.
    }
  });
}
