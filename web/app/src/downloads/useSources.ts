import { createContext, useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, isAbort, type RecordingSource, type SourcesAnswer } from '@visualizair/sdk';
import { useServices } from '../hooks';

export interface SourceList {
  /** Null until it is known. */
  answer: SourcesAnswer | null;
  /** Empty until it is known, and where no plugin brings one. */
  all: readonly RecordingSource[];
  /** Asks again: keys may have been set in a terminal, and plugins may have come. */
  refresh: () => Promise<void>;
}

const NONE: readonly RecordingSource[] = [];

/** For those that only have to know what the choices of a source are called. */
export const SourcesContext = createContext(NONE);

/** From where the server can download recordings. */
export function useSources(): SourceList {
  const { sources, viewer } = useServices();
  const [answer, setAnswer] = useState<SourcesAnswer | null>(null);
  const asking = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    asking.current?.abort();
    const { signal } = (asking.current = new AbortController());
    try {
      setAnswer(await sources.list(signal));
    } catch (error) {
      // The page works without sources, and whatever is wrong with the server is said elsewhere.
      if (!isAbort(error) && !(error instanceof ApiError)) throw error;
    }
  }, [sources]);
  useEffect(() => {
    void refresh();
    return () => asking.current?.abort();
  }, [refresh]);
  // They come and go with their plugins.
  useEffect(() => viewer.plugins.onChange(() => void refresh()), [viewer, refresh]);
  return { answer, all: answer?.sources ?? NONE, refresh };
}
