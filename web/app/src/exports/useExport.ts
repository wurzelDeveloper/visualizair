import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, type ExportRequest, type Job } from '@visualizair/sdk';
import { useServices } from '../hooks';
import { saveFrom } from '../picture/save';

/** The export of this tab, until its file was fetched. It outlasts a reload of the page. */
const KEY = 'visualizair.export';

export interface ExportState {
  step: 'form' | 'running' | 'ready';
  job: Job | null;
  /** Size of the finished file. */
  bytes: number;
  /** Whether the browser has got it. */
  saved: boolean;
  /** From the click until the server has taken the export over. */
  busy: boolean;
  mistake: { message: string; detail: string | null } | null;
}

const BEGINNING: ExportState = {
  ...{ step: 'form', job: null, bytes: 0, saved: false, busy: false, mistake: null },
};

/**
 * One export from the wish to the file in the folder for downloads. It goes on while its dialog is closed and while the
 * page is loaded again. Whoever has the dialog open gets the file at once. Otherwise `onEnd` hears that it is ready, or
 * why there is none.
 */
export function useExport(isOpen: boolean, onEnd: (problem: string | null) => void) {
  const { exports, viewer } = useServices();
  const [state, setState] = useState(BEGINNING);
  const latest = useRef({ isOpen, onEnd });
  latest.current = { isOpen, onEnd };

  const fail = useCallback((message: string, detail: string | null = null) => {
    remember(null);
    setState({ ...BEGINNING, mistake: { message, detail } });
    if (!latest.current.isOpen) latest.current.onEnd(message);
  }, []);
  const save = useCallback(
    async (file: string) => {
      const bytes = await exports.size(file); // otherwise the browser would save the error as a file
      saveFrom(exports.address(file));
      remember(null);
      return bytes;
    },
    [exports],
  );

  const follow = useCallback(
    async (first: Job) => {
      const show = (job: Job) => setState({ ...BEGINNING, step: 'running', job });
      show(first);
      const job = await viewer.jobs.follow(first, show);
      if (job.state === 'done') {
        const saved = latest.current.isOpen;
        const bytes = await (saved ? save : exports.size)(job.result!);
        setState({ ...BEGINNING, step: 'ready', job, bytes, saved });
        if (!saved) latest.current.onEnd(null);
      } else if (job.state === 'failed') fail(job.error!.message, job.error!.detail);
      else {
        remember(null);
        setState(BEGINNING);
      }
    },
    [exports, viewer, save, fail],
  );
  const attempt = useCallback(
    async (start: () => Promise<Job>) => {
      try {
        await follow(await start());
      } catch (error) {
        fail(messageOf(error));
      }
    },
    [follow, fail],
  );

  useEffect(() => {
    const id = remembered();
    if (!id) return;
    void attempt(() =>
      exports.job(id).catch((error: unknown) => {
        const isGone = error instanceof ApiError && error.status === 404;
        throw isGone
          ? new Error('The server was started again and has lost the export. Export again.')
          : error;
      }),
    );
  }, [exports, attempt]);

  return {
    state,
    begin: (dataset: string, request: ExportRequest) => {
      setState({ ...BEGINNING, busy: true });
      return attempt(async () => {
        const job = await exports.start(dataset, request);
        remember(job.id);
        return job;
      });
    },
    /** Lets the browser fetch the finished file. */
    save: () =>
      save(state.job!.result!).then(
        () => setState((state) => ({ ...state, saved: true })),
        (error: unknown) => fail(messageOf(error)),
      ),
    /** Back to the form. */
    again: () => {
      remember(null);
      setState(BEGINNING);
    },
    cancel: () => {
      if (state.job) void exports.cancel(state.job.id).catch(() => undefined);
    },
  };
}

export type ExportProcess = ReturnType<typeof useExport>;

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

function remember(job: string | null): void {
  try {
    if (job) sessionStorage.setItem(KEY, job);
    else sessionStorage.removeItem(KEY);
  } catch {
    // Private windows may refuse to store. The export is then lost with a reload.
  }
}

function remembered(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}
