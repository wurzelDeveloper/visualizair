import type { LabelSetInfo } from '@visualizair/sdk';
import { IconButton } from '../ui/controls';
import { KeptFold } from '../ui/Fold';
import { useLabels } from './useLabels';
import { labelsText } from './words';

/** How several people work on one set: with copies of its folder, which can always be put together again. */
export function Sharing({ set, onNotice }: { set: LabelSetInfo; onNotice: (text: string) => void }) {
  const { state } = useLabels();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(set.folder);
      onNotice('Copied the path of the folder.');
    } catch {
      onNotice('The browser did not allow copying. Mark the path and copy it yourself.');
    }
  };
  return (
    <KeptFold
      name="labels.sharing"
      title="Work together"
      initially={false}
      summary={set.people.length > 1 ? `${set.people.length} people` : undefined}
    >
      <div className="sharing">
        {set.people.length > 0 && (
          <ul aria-label="Who has labelled">
            {set.people.map(({ name, labels }) => (
              <li key={name}>
                <b>{name}</b> <span className="hint">{labelsText(labels)}</span>
              </li>
            ))}
          </ul>
        )}
        <p>The set is this folder. Give it to others with Git, a cloud drive or a memory stick:</p>
        <p className="folder-line">
          <code>{set.folder}</code>
          <IconButton icon="copy" label="Copy the path of the folder" onClick={() => void copy()} />
        </p>
        <p>
          Whoever does not have the set yet copies the folder into the own folder for label sets. On this
          computer that is <code>{state.answer?.folder}</code>
        </p>
        <p>
          Never put a copy that comes back in the place of this folder: labels that only you have would be
          lost. This command takes in what is new in the copy, and nothing is lost:
        </p>
        <p>
          <code>visualizair labels merge COPY {set.name}</code>
        </p>
        <p className="hint">
          The folder holds the addresses, callsigns and times of the flights, the short names of the people,
          all their notes and texts, and the names of files from which labels were imported. Look whether
          others may have that before you give it away.
        </p>
      </div>
    </KeptFold>
  );
}
