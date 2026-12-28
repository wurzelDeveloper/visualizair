import { useRef, useState } from 'react';
import { isAbort, type AeroInspection, type AeroSetFields, type Job } from '@visualizair/sdk';
import { sameJson } from '../analyses/schema';
import { useServices } from '../hooks';

export interface AddState {
  step: 'files' | 'form' | 'running';
  paths: string[];
  found: AeroInspection | null;
  /** What the files were looked at with. */
  options: Record<string, unknown>;
  job: Job | null;
  busy: boolean;
  mistake: { message: string; detail: string | null } | null;
}

const BEGINNING: AddState = {
  ...{ step: 'files', paths: [], found: null, options: {}, job: null, busy: false, mistake: null },
};

/** One file of the user, from choosing it to the finished set. */
export function useAeroAdd(onDone: () => void) {
  const { aero, viewer } = useServices();
  const [state, setState] = useState(BEGINNING);
  const patch = (change: Partial<AddState>) => setState((old) => ({ ...old, ...change }));
  const asking = useRef<AbortController | null>(null);

  const attempt = async (action: (signal: AbortSignal) => Promise<void>) => {
    asking.current?.abort();
    const controller = (asking.current = new AbortController());
    patch({ busy: true, mistake: null });
    try {
      await action(controller.signal);
    } catch (error) {
      if (isAbort(error)) return;
      const mistake = { message: error instanceof Error ? error.message : String(error), detail: null };
      setState((old) => ({ ...old, mistake, job: null, step: old.step === 'running' ? 'form' : old.step }));
    }
    if (asking.current === controller) patch({ busy: false });
  };

  return {
    state,
    choose: (paths: string[]) =>
      attempt(async (signal) => {
        const found = await aero.inspect({ paths, options: {} }, signal);
        patch({ step: 'form', paths, found, options: {} });
      }),
    begin: (options: Record<string, unknown>, set: AeroSetFields) =>
      attempt(async (signal) => {
        const { paths, found, options: before } = state;
        // Another property for the limits may bring up its unit, which nobody has looked at yet.
        if (!sameJson(options, before)) {
          const again = await aero.inspect({ paths, options }, signal);
          const isNew = again.confirm.some((name) => !found!.confirm.includes(name));
          patch({ found: again, options });
          if (isNew) return;
        }
        const first = await aero.start({ paths, options, set });
        patch({ step: 'running', job: first, busy: false });
        const job = await viewer.jobs.follow(first, (next) => patch({ job: next }));
        if (job.state === 'done') {
          // The same file once more is no new set, but it should still appear.
          if (job.result) void viewer.aero.show(job.result);
          setState(BEGINNING);
          onDone();
        } else patch({ step: 'form', job: null, mistake: job.state === 'failed' ? job.error : null });
      }),
    /** The mistake was about files that are not chosen any more. */
    forget: () => setState((old) => (old.mistake ? { ...old, mistake: null } : old)),
    back: () => patch({ step: 'files', mistake: null }),
    cancel: () => {
      if (state.job) void aero.cancel(state.job.id).catch(() => undefined);
    },
  };
}

export type AeroAdd = ReturnType<typeof useAeroAdd>;
