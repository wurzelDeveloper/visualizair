import type { LabelSetInfo, LabelWrite } from '@visualizair/sdk';
import { count } from '../format';
import { useViewer } from '../hooks';
import { NoticeBox } from '../status/Notices';
import { useLabels } from './useLabels';
import { contentText } from './words';

/** Wherever somebody is by now: labels that are not on the disk are not forgotten. */
export function UnsavedLabels() {
  const { state, sets } = useLabels();
  const failed = state.writes.filter((write) => write.state === 'failed');
  return (
    <>
      <Waiting writes={failed.filter(({ isObsolete }) => !isObsolete)} />
      <Obsolete writes={failed.filter(({ isObsolete }) => isObsolete)} sets={sets} />
    </>
  );
}

function Waiting({ writes }: { writes: readonly LabelWrite[] }) {
  const { flightLabels } = useViewer();
  if (writes.length === 0) return null;
  const isOne = writes.length === 1;
  return (
    <NoticeBox kind="error">
      {isOne ? 'A label is' : `${count(writes.length)} labels are`} not saved. Keep this page open.
      <span className="hint"> {writes.at(-1)!.error}</span>
      <button type="button" className="quiet" onClick={() => flightLabels.again()}>
        Try again
      </button>
      <GiveUp writes={writes} />
    </NoticeBox>
  );
}

/** With what was said, because it has to be said again, and somebody may have written a long text. */
function Obsolete({ writes, sets }: { writes: readonly LabelWrite[]; sets: readonly LabelSetInfo[] }) {
  if (writes.length === 0) return null;
  return (
    <NoticeBox kind="error">
      The recording was replaced before {writes.length === 1 ? 'this label was' : 'these labels were'} saved,
      and its flights have other numbers now. Select the flight and label it again:
      <ul className="lost-labels">
        {writes.map((write) => (
          <li key={write.id}>{lostText(write, sets)}</li>
        ))}
      </ul>
      <GiveUp writes={writes} />
    </NoticeBox>
  );
}

/** "ACR1, Flight rules: VFR" */
function lostText({ set, setId, column, about, value }: LabelWrite, sets: readonly LabelSetInfo[]): string {
  const of = sets.find(({ name, id }) => name === set && id === setId);
  const info = of?.columns.find(({ id }) => id === column);
  const content = value === null ? 'cleared' : info ? contentText(info, value) : String(value);
  return `${about}, ${info?.title ?? column}: ${content}`;
}

function GiveUp({ writes }: { writes: readonly LabelWrite[] }) {
  const { flightLabels } = useViewer();
  return (
    <button
      type="button"
      className="quiet"
      onClick={() => writes.forEach(({ id }) => flightLabels.forget(id))}
    >
      Give up {writes.length === 1 ? 'this label' : 'these labels'}
    </button>
  );
}
