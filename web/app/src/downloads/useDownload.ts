import { useEffect, useRef, useState } from 'react';
import { ApiError, type DownloadRequest, type EstimateRequest, type Job } from '@visualizair/sdk';
import type { Draft } from '../analyses/schema';
import { useServices } from '../hooks';
import type { AreaLimits } from '../imports/request';
import { proposedName } from './request';

/** What the user has chosen. It stays while the dialog is closed. */
export interface Choices {
  /** Id; null: the first one. */
  source: string | null;
  /** What was changed in the forms, by source and option. */
  values: Record<string, Record<string, Draft>>;
  area: AreaLimits;
  /** Null as long as it follows the choices. */
  name: string | null;
  overwrite: boolean;
  /** To the terms of the source, for the next download only. */
  agreed: boolean;
}

export interface DownloadState {
  choices: Choices;
  /** The downloads that run or wait, in the order in which they were started. */
  jobs: readonly Job[];
  /** The form is shown although something runs. */
  another: boolean;
  /** The name that the server refused because something is called so already. */
  taken: string | null;
  busy: boolean;
  /** `field`: the option that the server refused, or "area", "name" or "terms". */
  mistake: { message: string; detail: string | null; field: string | null } | null;
  /** What to know after a cancel. */
  note: string | null;
}

const BEGINNING: DownloadState = {
  choices: {
    source: null,
    values: {},
    area: [null, null, null, null],
    name: null,
    overwrite: false,
    agreed: false,
  },
  jobs: [],
  another: false,
  taken: null,
  busy: false,
  mistake: null,
  note: null,
};

interface Listeners {
  /** `dataset` is ready. */
  onDone: (dataset: string) => void;
  /** A download has failed, or the server has lost it. */
  onFailed: (message: string) => void;
  /** A cancelled download has left something that the user has to know. */
  onCancelled: (message: string) => void;
  /** Something may be different now with the sources or their keys. */
  onRefused: () => void;
}

const nameOf = ({ title }: Job) => title.replace(/^Download /, '');
const isRunning = ({ state }: Job) => state === 'waiting' || state === 'running';

/** The choices for a download, and the downloads that run. They go on while the dialog is closed, or the page. */
export function useDownload(listeners: Listeners) {
  const { sources, viewer } = useServices();
  const [state, setState] = useState(BEGINNING);
  const patch = (change: Partial<DownloadState>) => setState((old) => ({ ...old, ...change }));
  const latest = useRef(listeners);
  latest.current = listeners;
  const followed = useRef(new Set<string>());

  const follow = async (first: Job) => {
    if (followed.current.has(first.id)) return;
    followed.current.add(first.id);
    const name = nameOf(first);
    const without = (jobs: readonly Job[]) => jobs.filter(({ id }) => id !== first.id);
    setState((old) => ({ ...old, jobs: [...old.jobs, first] }));
    const fail = (message: string, detail: string | null) => {
      const text = `The download of “${name}” has failed. ${message}`;
      setState((old) => ({
        ...old,
        jobs: without(old.jobs),
        mistake: { message: text, detail, field: null },
      }));
      latest.current.onFailed(text);
      latest.current.onRefused();
    };
    try {
      const job = await viewer.jobs.follow(first, (next) =>
        setState((old) => ({ ...old, jobs: old.jobs.map((entry) => (entry.id === next.id ? next : entry)) })),
      );
      if (job.state === 'failed') return fail(job.error?.message ?? '', job.error?.detail ?? null);
      if (job.state === 'cancelled') {
        const text = `The download of “${name}” was cancelled.${job.text && ` ${job.text}`}`;
        const note = `${text} What has arrived stays for a week: with the same choices and the same name, the download goes on from there.`;
        setState((old) => ({ ...old, jobs: without(old.jobs), note }));
        if (job.text) latest.current.onCancelled(text);
        return;
      }
      setState((old) => ({
        ...old,
        jobs: without(old.jobs),
        // The next one gets a name of its own, and its own consent.
        choices:
          old.choices.name === name || old.choices.name === null
            ? { ...old.choices, name: null, overwrite: false, agreed: false }
            : old.choices,
      }));
      latest.current.onDone(job.result ?? name);
    } catch (error) {
      fail(error instanceof Error ? error.message : String(error), null);
    }
  };
  const followLatest = useRef(follow);
  followLatest.current = follow;

  // After the page was loaded again, a download may wait for a sign-in that only this page can show.
  useEffect(() => {
    let left = false;
    sources
      .jobs()
      .then((jobs) => {
        if (left) return;
        for (const job of jobs) if (job.source !== null && isRunning(job)) void followLatest.current(job);
      })
      // Without the answer, the page only does not show what runs.
      .catch(() => undefined);
    return () => void (left = true);
  }, [sources]);

  return {
    state,
    /** The mistake was about what was chosen before. */
    choose: (change: Partial<Choices>) =>
      setState((old) => ({ ...old, choices: { ...old.choices, ...change }, mistake: null, note: null })),
    showForm: (another: boolean) => patch({ another }),
    /** `name` null: the one that the source proposes, which the page does not know yet. */
    begin: async (
      source: string,
      request: EstimateRequest,
      { name, overwrite, known }: { name: string | null; overwrite: boolean; known: readonly string[] },
    ) => {
      patch({ busy: true, mistake: null, note: null });
      let folder = name;
      try {
        folder ??= proposedName((await sources.estimate(source, request)).name, known);
        const { agreed } = state.choices;
        const whole: DownloadRequest = { ...request, name: folder, overwrite, terms: agreed };
        const job = await sources.start(source, whole);
        void follow(job);
        patch({ busy: false, another: false, taken: null });
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        const isTaken = error instanceof ApiError && error.status === 409;
        const field = isTaken ? 'name' : error instanceof ApiError ? error.field : null;
        const mistake = { message, detail: null, field };
        patch({ busy: false, mistake, ...(isTaken && { taken: folder }) });
        latest.current.onRefused();
      }
    },
    cancel: (job: string) => void sources.cancel(job).catch(() => undefined),
  };
}

export type DownloadProcess = ReturnType<typeof useDownload>;
