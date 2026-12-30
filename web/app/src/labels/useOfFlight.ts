import { useEffect, useMemo, useState } from 'react';
import { isAbort, type ReadLabels } from '@visualizair/sdk';
import { useViewer } from '../hooks';

interface Answer {
  key: string;
  read: ReadLabels | null;
  problem: string | null;
}

/**
 * All labels of one flight in one set. Read again whenever the set has another version, whoever has written. Until the new
 * answer is there, the old one of the same flight stays.
 */
export function useOfFlight(dataset: string, set: string, version: string, flight: number) {
  const { flightLabels } = useViewer();
  const key = `${dataset} ${set} ${flight}`;
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    flightLabels.read(set, flight, controller.signal).then(
      (read) => !controller.signal.aborted && setAnswer({ key, read, problem: null }),
      (error: unknown) => {
        if (isAbort(error) || controller.signal.aborted) return;
        const problem = error instanceof Error ? error.message : String(error);
        setAnswer((old) => ({ key, read: old?.key === key ? old.read : null, problem }));
      },
    );
    return () => controller.abort();
  }, [flightLabels, key, set, flight, version, attempt]);
  return useMemo(
    () => ({
      read: answer?.key === key ? answer.read : null,
      problem: answer?.key === key ? answer.problem : null,
      retry: () => setAttempt((count) => count + 1),
    }),
    [answer, key],
  );
}
