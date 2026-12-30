import { createContext, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import type { FlightLabelsApi, FlightLabelsState, LabelSetInfo } from '@visualizair/sdk';
import { useSetting, useViewer } from '../hooks';

/** What the card, the panel, the filters and the export of one page share. */
export interface LabelsOfPage {
  state: FlightLabelsState;
  sets: readonly LabelSetInfo[];
  /** The set that this page works with. */
  set: LabelSetInfo | null;
  /** This page has worked with it, and its folder is not there any more. Then `set` is null, and not just any other. */
  missing: LabelSetInfo | null;
  choose(set: string): void;
  /** The short name of whoever labels in this page; empty until somebody has said who it is. */
  me: string;
  setMe(name: string): void;
  /** Says that something is lost. It stays until somebody closes it. */
  warn(text: string): void;
}

const NONE: readonly LabelSetInfo[] = [];

const LabelsContext = createContext<LabelsOfPage>({
  ...{ state: { answer: null, problem: null, writes: [], gone: [] }, sets: NONE, set: null, missing: null },
  ...{ me: '', choose: () => undefined, setMe: () => undefined, warn: () => undefined },
});
export const LabelsProvider = LabelsContext.Provider;
export const useLabels = (): LabelsOfPage => useContext(LabelsContext);

/** Of a page there is one. Another tab of the browser keeps its own name and set until it is loaded again. */
export function useLabelsOfPage(warn: (text: string) => void): LabelsOfPage {
  const { flightLabels } = useViewer();
  const state = useFlightLabels(flightLabels);
  const [me, setMe] = useSetting('labelsMe', '');
  const [wanted, choose] = useSetting('labelSet', '');
  /** Also if nobody has chosen it, because it was the only one. */
  const used = useRef('');
  const page = useMemo(() => {
    const sets = state.answer?.sets ?? NONE;
    const find = (list: readonly LabelSetInfo[], name: string) => list.find((other) => other.name === name);
    const known = [wanted, used.current].find((name) => find(sets, name) ?? find(state.gone, name));
    const gone = known === undefined ? undefined : find(state.gone, known);
    const set =
      known === undefined
        ? sets[0]
        : // Its folder may have another name now.
          (find(sets, known) ?? sets.find(({ id }) => id !== '' && id === gone?.id));
    const missing = set ? null : (gone ?? null);
    return { state, sets, set: set ?? null, missing, choose, me, setMe, warn };
  }, [state, wanted, choose, me, setMe, warn]);
  const now = page.set?.name;
  useEffect(() => {
    if (now !== undefined) used.current = now;
  }, [now]);
  return page;
}

const useFlightLabels = (labels: FlightLabelsApi): FlightLabelsState =>
  useSyncExternalStore(
    useMemo(() => (changed: () => void) => labels.onChange(changed), [labels]),
    () => labels.state,
  );

/** Asks before the page closes as long as a label is not on the disk but may still get there. */
export const useUnsaved = ({ state: { writes } }: LabelsOfPage): void =>
  useAskBefore(writes.some(({ state, isObsolete }) => state !== 'saved' && !isObsolete));

/** Lets the browser ask before the page closes. */
export function useAskBefore(wanted: boolean): void {
  useEffect(() => {
    if (!wanted) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener('beforeunload', ask);
    return () => removeEventListener('beforeunload', ask);
  }, [wanted]);
}

/** Runs something that the server may refuse, and says why. */
export function useTask(): { busy: boolean; mistake: string | null; run(task: () => Promise<void>): void } {
  const [state, setState] = useState<{ busy: boolean; mistake: string | null }>({
    busy: false,
    mistake: null,
  });
  return {
    ...state,
    run: (task) => {
      setState({ busy: true, mistake: null });
      task().then(
        () => setState({ busy: false, mistake: null }),
        (error: unknown) =>
          setState({ busy: false, mistake: error instanceof Error ? error.message : String(error) }),
      );
    },
  };
}
