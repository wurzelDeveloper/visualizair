import { useCallback, useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { equal, type DatasetSummary, type ViewerState } from '@visualizair/sdk';
import { useServices, useViewerEvent } from '../hooks';
import { AIRSPACE, isStartOver, keepView, keptView, placeInAddress, putInAddress } from '../reload';
import type { Notices } from '../status/Notices';
import { firstGoal, forNewFiles, noteOnKept, spokenOf } from './kept';
import { Memory, type Kept } from './Memory';

export type Datasets =
  { state: 'loading' } | { state: 'ready'; list: DatasetSummary[] } | { state: 'failed'; error: unknown };

export interface Places {
  datasets: Datasets;
  /** What is on its way to the empty map; null if nothing is, or if something is there already. */
  opening: 'recording' | 'airspace' | null;
  /** Why the first recording could not be opened. */
  problem: string | null;
  open(dataset: string): void;
  explore(): void;
  /** Asks for the recordings again, and opens the one of the beginning. */
  retry(): void;
}

const CONTINUED = 'continued';
/** Of the message about a new recording, together with its name. */
export const arrivalOf = (dataset: string): string => `arrived: ${dataset}`;

/** Which recording is open, or the airspaces alone: from the address, from the last time, or chosen in the page. */
export function usePlaces({ notify, inform, dismiss }: Notices): Places {
  const { viewer, last, datasets: ask } = useServices();
  const [datasets, setDatasets] = useState<Datasets>({ state: 'loading' });
  const [opening, setOpening] = useState<Places['opening']>(() =>
    placeInAddress(location.hash) === AIRSPACE ? 'airspace' : 'recording',
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [startsOver] = useState(isStartOver);
  const [memory] = useState(() => new Memory(viewer, last, inform, startsOver));
  /** The last one counts: what was asked for before it may only now have its answer. */
  const turn = useRef(0);
  const isBusy = useRef(false);

  useEffect(() => memory.follow(), [memory]);
  useEffect(() => keepView(viewer, () => memory.run), [viewer, memory]);

  // A result of a notebook opens its recording by itself, so the address follows the map and not the functions here.
  useViewerEvent('dataset', (current) => {
    if (!current) return;
    putInAddress(current.detail.id);
    dismiss(arrivalOf(current.detail.id));
  });
  useViewerEvent('place', (place) => place === 'airspace' && putInAddress(null));

  /** The state that the message is about. */
  const spoken = useRef<Readonly<ViewerState> | null>(null);
  const tell = useCallback(
    (kept: Kept) => {
      const state = viewer.store.get();
      const note = noteOnKept(state, viewer.current, kept);
      if (!note) return;
      spoken.current = state;
      const action = { label: 'Start fresh', run: () => viewer.startFresh() };
      notify({
        ...{ kind: 'info', text: note.text, topic: CONTINUED, stays: true },
        ...(note.leavesOut && { action }),
      });
    },
    [viewer, notify],
  );
  useEffect(
    () =>
      viewer.store.subscribe(
        ['dataset', 'timeWindow', 'recurring', 'altitude', 'filter', 'showTracks', 'playback', 'cursor'],
        (state, changed) => {
          const { current: then } = spoken;
          if (!then) return;
          // It speaks of the recording that was open, or somebody has set something else. **Start fresh** in it would
          // take that away.
          if (!changed.has('dataset') && equal(spokenOf(state, then), spokenOf(then, then))) return;
          spoken.current = null;
          dismiss(CONTINUED);
        },
      ),
    [viewer, dismiss],
  );

  /** `view`: from before a reload. Without it, the place is shown as it was left. */
  const go = useCallback(
    async (dataset: string | null, view?: Partial<ViewerState>) => {
      const mine = ++turn.current;
      isBusy.current = true;
      setOpening(dataset === null ? 'airspace' : 'recording');
      setProblem(null);
      try {
        const kept = view ? null : await memory.stateOf(dataset);
        if (mine !== turn.current) return;
        const state = view ? memory.adoptView(view) : kept!.state;
        if (dataset !== null) await viewer.openDataset(dataset, state);
        else if (viewer.place === null) {
          // At once, so that the map already has the size that it keeps when it goes to the data.
          flushSync(() => setOpening('airspace'));
          viewer.exploreAirspace(state);
        } else {
          // Whoever comes from a recording looks at a place, and wants to see the airspaces there.
          const { camera: _elsewhere, ...rest } = state;
          viewer.exploreAirspace(rest);
          memory.keepAsOpened();
        }
        if (mine !== turn.current) return;
        // Imported again: the place on the map was that of the old one, where there may be nothing now.
        if (viewer.current && kept?.hasMoved(viewer.current.detail)) viewer.fitDataset();
        if (kept) tell(kept);
        memory.tellUnread();
      } catch (error) {
        if (mine !== turn.current) return;
        const text = error instanceof Error ? error.message : String(error);
        if (viewer.place === null) setProblem(text);
        else notify({ kind: 'error', text });
      } finally {
        if (mine === turn.current) {
          isBusy.current = false;
          setOpening(null);
        }
      }
    },
    [viewer, memory, notify, tell],
  );

  const load = useCallback(async () => {
    const mine = ++turn.current;
    // A message about the recordings that arrives now must not open one before it is known what was open last.
    isBusy.current = true;
    setDatasets((old) => (old.state === 'failed' ? { state: 'loading' } : old));
    try {
      const [list, opened] = await Promise.all([ask(), memory.opened()]);
      setDatasets({ state: 'ready', list });
      // Before the first recording opens, so that the view of a reload comes later and wins.
      if (opened && !startsOver) memory.adopt(opened);
      // A notebook was faster.
      if (mine !== turn.current) return;
      const goal = firstGoal(location.hash, list, opened);
      if (goal) return await go(goal.dataset, startsOver ? {} : keptView(goal.dataset, memory.run));
    } catch (error) {
      setDatasets({ state: 'failed', error });
      if (mine !== turn.current) return;
    }
    isBusy.current = false;
    setOpening(null);
  }, [ask, memory, startsOver, go]);
  useEffect(() => void load(), [load]);

  // A notebook has a result for another recording, or the files of the open one have changed.
  useEffect(() => {
    viewer.openWith = async (dataset) => {
      const isOpen = viewer.current?.detail.id === dataset;
      // With the same address, another server may show another recording of this name.
      const isElsewhere = isOpen && (await memory.isElsewhere());
      const before = viewer.current?.detail;
      if (isElsewhere || before?.id !== dataset) return go(dataset);
      // Somebody may go on typing while the new files are loading.
      await viewer.openDataset(dataset, () => forNewFiles(viewer.store.get(), before));
      const now = viewer.current?.detail;
      // It has other times now, and may be in another place.
      if (now?.id === dataset && (now.start !== before.start || now.end !== before.end)) viewer.fitDataset();
    };
    return () => void (viewer.openWith = null);
  }, [viewer, memory, go]);

  const known = useRef<ReadonlySet<string> | null>(null);
  useEffect(() => {
    if (datasets.state === 'ready') known.current = new Set(datasets.list.map(({ id }) => id));
  }, [datasets]);
  useViewerEvent('datasets', (list) => {
    setDatasets({ state: 'ready', list });
    if (isBusy.current) return;
    // The first one arrives while the page waits for one.
    if (viewer.place === null) return void (list.length > 0 && load());
    // Whoever looks at airspaces goes on with that, and would not see that there is something new.
    if (viewer.place !== 'airspace') return;
    for (const { id } of list)
      if (known.current && !known.current.has(id))
        notify({
          ...{ kind: 'info', text: `There is a new recording: “${id}”.`, topic: arrivalOf(id) },
          action: { label: 'Open it', run: () => void go(id) },
        });
  });

  return {
    ...{ datasets, opening, problem },
    open: (dataset) => void go(dataset),
    explore: () => void go(null),
    retry: () => void load(),
  };
}
