import { useRef, useState } from 'react';
import { ApiError, isAbort, type InspectionAnswer, type Job } from '@visualizair/sdk';
import { useServices } from '../hooks';
import { hasRoles, importOptions, NO_ANSWERS, suggestedName, type Answers } from './request';

export interface ImportState {
  step: 'files' | 'form' | 'running';
  paths: string[];
  found: InspectionAnswer | null;
  answers: Answers;
  name: string;
  /** The name that the server refused because something is called so already. */
  taken: string | null;
  job: Job | null;
  busy: boolean;
  mistake: { message: string; detail: string | null } | null;
}

const BEGINNING: ImportState = {
  step: 'files',
  paths: [],
  found: null,
  answers: NO_ANSWERS,
  name: '',
  taken: null,
  job: null,
  busy: false,
  mistake: null,
};

/** One import from choosing the files to the finished dataset. It goes on while its dialog is closed. */
export function useImport(onDone: (dataset: string) => void) {
  const { imports, viewer } = useServices();
  const [state, setState] = useState(BEGINNING);
  const patch = (change: Partial<ImportState>) => setState((old) => ({ ...old, ...change }));
  const asking = useRef<AbortController | null>(null);
  const done = useRef(onDone);
  done.current = onDone;

  const attempt = async (action: (signal: AbortSignal) => Promise<void>) => {
    asking.current?.abort();
    const controller = (asking.current = new AbortController());
    patch({ busy: true, mistake: null });
    try {
      await action(controller.signal);
    } catch (error) {
      if (isAbort(error)) return;
      const mistake = { message: error instanceof Error ? error.message : String(error), detail: null };
      // The server may have been started again during the import. The answers are still here for another attempt.
      setState((old) => ({ ...old, mistake, job: null, step: old.step === 'running' ? 'form' : old.step }));
    }
    if (asking.current === controller) patch({ busy: false });
  };

  const run = async (overwrite: boolean) => {
    const { paths, answers, name } = state;
    const first = await imports
      .start({ paths, options: importOptions(answers), name, overwrite })
      .catch((error: unknown) => {
        // While another tab is importing a dataset with this name, the status is 423: there is nothing to replace yet.
        if (error instanceof ApiError && error.status === 409) patch({ taken: name });
        throw error;
      });
    patch({ step: 'running', job: first, busy: false, taken: null });
    const job = await viewer.jobs.follow(first, (next) => patch({ job: next }));
    if (job.state === 'done') {
      setState(BEGINNING);
      done.current(job.result ?? name);
    } else patch({ step: 'form', job: null, mistake: job.state === 'failed' ? job.error : null });
  };

  return {
    state,
    choose: (paths: string[]) =>
      attempt(async (signal) => {
        const found = await imports.inspect({ paths, options: {} }, signal);
        patch({ step: 'form', paths, found, answers: NO_ANSWERS, name: suggestedName(paths) });
      }),
    /** An answer can bring a new question, for example the unit of a column that was only named now. */
    begin: (overwrite: boolean) =>
      attempt(async (signal) => {
        const { paths, answers, found } = state;
        if (found!.questions.length > 0 || hasRoles(answers, found!.freeRoles)) {
          const again = await imports.inspect({ paths, options: importOptions(answers) }, signal);
          const isNew = again.questions.length > 0;
          // What was asked and answered before stays in sight, so that an answer can be changed.
          const { questions, freeColumns, freeRoles } = found!;
          const isFirst = hasRoles(answers, freeRoles);
          patch({
            found: {
              ...again,
              ...(!isNew && { questions }),
              ...(isFirst && { freeColumns, freeRoles }),
            },
          });
          if (isNew) return;
        }
        await run(overwrite);
      }),
    answer: (answers: Answers) => patch({ answers }),
    rename: (name: string) => patch({ name }),
    /** The mistake was about files that are not chosen any more. */
    forget: () => setState((old) => (old.mistake ? { ...old, mistake: null } : old)),
    back: () => patch({ step: 'files', mistake: null }),
    cancel: () => {
      if (state.job) void imports.cancel(state.job.id).catch(() => undefined);
    },
  };
}

export type ImportProcess = ReturnType<typeof useImport>;
