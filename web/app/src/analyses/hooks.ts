import { createContext, useCallback, useContext, useEffect, useReducer, useSyncExternalStore } from 'react';
import type { PluginsApi, ShownResult } from '@visualizair/sdk';
import { useViewer } from '../hooks';

export function useAnalyses(): readonly ShownResult[] {
  const { analyses } = useViewer();
  return useSyncExternalStore(
    useCallback((changed) => analyses.onChange(changed), [analyses]),
    () => analyses.list,
  );
}

export function usePlugins(): PluginsApi {
  const { plugins } = useViewer();
  const [, changed] = useReducer((count: number) => count + 1, 0);
  useEffect(() => plugins.onChange(changed), [plugins]);
  return plugins;
}

/** A table or a chart of a result that is open below the map. */
export interface LargeView {
  analysis: string;
  kind: 'table' | 'chart';
  /** Position in the lists of the result. */
  index: number;
}

export const LargeViewContext = createContext<{
  view: LargeView | null;
  open: (view: LargeView | null) => void;
}>({ view: null, open: () => undefined });

export const useLargeView = () => useContext(LargeViewContext);
