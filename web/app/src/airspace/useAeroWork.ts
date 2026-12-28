import { useRef, useState } from 'react';
import type { Job } from '@visualizair/sdk';
import { useServices, useViewerEvent } from '../hooks';

export interface AeroWork {
  /** The download or import that runs now, whoever started it. */
  job: Job | null;
  /** Why the last one failed, in words. */
  problem: string | null;
  fetch: (source: string, countries: string[]) => void;
  cancel: () => void;
  forget: () => void;
}

/** Downloads and imports of aeronautical data. They go on while another tab is open. */
export function useAeroWork(onEnd: (job: Job) => void): AeroWork {
  const { viewer, aero } = useServices();
  const [job, setJob] = useState<Job | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const followed = useRef(new Set<string>());
  const follow = async (first: Job) => {
    followed.current.add(first.id);
    setProblem(null);
    setJob(first);
    try {
      // Also asks now and then, in case a message of the server is lost.
      const last = await viewer.jobs.follow(first, setJob);
      if (last.state === 'failed') setProblem(last.error?.message ?? 'The data could not be loaded.');
      onEnd(last);
    } catch (error) {
      setProblem(messageOf(error));
    }
    setJob((now) => (now?.id === first.id ? null : now));
  };
  useViewerEvent('job', (job) => {
    if (job.kind === 'aero' && !followed.current.has(job.id)) void follow(job);
  });
  return {
    job,
    problem,
    fetch: (source, countries) => {
      setProblem(null);
      viewer.aero.fetch(source, countries).catch((error: unknown) => setProblem(messageOf(error)));
    },
    cancel: () => {
      if (job) void aero.cancel(job.id).catch(() => undefined);
    },
    forget: () => setProblem(null),
  };
}

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));
