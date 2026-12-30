import { useEffect, useReducer } from 'react';
import { flushSync } from 'react-dom';
import type { AeroApi, AeroView, ViewerApi } from '@visualizair/sdk';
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

export const NOTHING_MARKED = { selected: null, selectedProcedure: null };
