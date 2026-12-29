import { useRef, useState } from 'react';
import {
  isAbort,
  type AeroInspection,
  type AeroSetFields,
  type AeroSetInfo,
  type Job,
  type ViewerApi,
} from '@visualizair/sdk';
import { sameJson } from '../analyses/schema';
import { setFilter } from '../filters/filterState';
import { useServices } from '../hooks';
import { setAero } from './useAero';

export interface AddState {
  step: 'files' | 'form' | 'running';
  paths: string[];
  found: AeroInspection | null;
  /** What the files were looked at with. */
  options: Record<string, unknown>;
  /** The set in whose place the files come, if that was chosen before them. */
  old: AeroSetInfo | null;
  job: Job | null;
  busy: boolean;
  mistake: { message: string; detail: string | null } | null;
}

const BEGINNING: AddState = {
  ...{ step: 'files', paths: [], found: null, options: {}, old: null, job: null, busy: false, mistake: null },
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

  /** `replace` is the set in whose place the files come: what was chosen for it is proposed again. */
  const look = (paths: string[], replace: string | null) =>
    attempt(async (signal) => {
      const request = { paths, options: {}, ...(replace !== null && { replace }) };
      const found = await aero.inspect(request, signal);
      patch({ step: 'form', paths, found, options: {} });
    });

  return {
    state,
    /** The dialog opens: for any files, or for those that replace a set. What was begun for something else is over. */
    prepare: (old: AeroSetInfo | null) => {
      if (state.step === 'running') return;
      if (state.old?.id === old?.id) {
        // Somebody may have corrected the files since.
        if (state.step === 'form') void look(state.paths, old?.id ?? null);
        return;
      }
      asking.current?.abort();
      setState({ ...BEGINNING, old });
    },
    choose: (paths: string[]) => look(paths, state.old?.id ?? null),
    /** The files shall replace this set, or none. */
    propose: (replace: string | null) => look(state.paths, replace),
    /** `replace` is the id of the set that is removed as soon as the new one is stored. */
    begin: (options: Record<string, unknown>, set: AeroSetFields, replace: string | null) =>
      attempt(async (signal) => {
        const { paths, found, options: before } = state;
        // Another property for the limits may bring up its unit, which nobody has looked at yet.
        if (!sameJson(options, before)) {
          const asked = { paths, options, ...(replace !== null && { replace }) };
          const again = await aero.inspect(asked, signal);
          const isNew = again.confirm.some((name) => !found!.confirm.includes(name));
          patch({ found: again, options });
          if (isNew) return;
        }
        const first = await aero.start({ paths, options, set, ...(replace !== null && { replace }) });
        patch({ step: 'running', job: first, busy: false });
        const job = await viewer.jobs.follow(first, (next) => patch({ job: next }));
        if (job.state === 'done') {
          // The same file once more is no new set, but it should still appear.
          if (job.result) void viewer.aero.show(job.result);
          if (replace !== null && job.result && job.result !== replace) follow(viewer, replace, job.result);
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

/** The state still names a set that was replaced under another id. The page would say that it is missing. */
function follow(viewer: ViewerApi, old: string, now: string): void {
  const { aero, filter } = viewer.store.get();
  if (aero.sets.includes(old)) setAero(viewer, { sets: aero.sets.filter((entry) => entry !== old) });
  const { area } = filter;
  if (area === null || !('airspace' in area) || area.airspace.set !== old) return;
  const airspace = { ...area.airspace, set: now };
  // At once, before the flights in the old one are asked for.
  const next = { airspace };
  setFilter(viewer, { area: next });
  const end = (found: unknown) => {
    if (found === null && viewer.store.get().filter.area === next) setFilter(viewer, { area: null });
  };
  // The new file may not have this area any more. A filter by it could never end by itself.
  viewer.aero.get(airspace).then(end, () => undefined);
}

export type AeroAdd = ReturnType<typeof useAeroAdd>;
