import { useId, useState } from 'react';
import { useViewer } from '../hooks';
import { useLabels } from './useLabels';
import { labelsText, shortName } from './words';
import './labels.css';

const RULE = 'Use 1 to 20 letters from a to z, digits and “-”.';

interface WhoAreYouProps {
  /** For somebody who has a name already and may keep it. */
  onCancel?: () => void;
  onDone?: () => void;
}

/** Asks for the short name that stands beside every label. */
export function WhoAreYou({ onCancel, onDone }: WhoAreYouProps) {
  const { flightLabels } = useViewer();
  const { state, sets, me, setMe } = useLabels();
  const proposed = state.answer?.me ?? null;
  const [text, setText] = useState(me || (proposed ?? ''));
  /** Somebody has labelled with this name, and that may be another person. */
  const [known, setKnown] = useState<{ name: string; labels: number } | null>(null);
  const [isWrong, setWrong] = useState(false);
  const id = useId();

  const take = (name: string) => {
    setMe(name);
    setKnown(null);
    // Other people on this server have their own name. Only the first one, and my own, are proposed anew.
    if (proposed === null || proposed === me) flightLabels.propose(name).catch(() => undefined);
    onDone?.();
  };
  const check = () => {
    const name = shortName(text);
    setWrong(name === null);
    if (name === null) return;
    const labels = sets
      .flatMap(({ people }) => people)
      .reduce((sum, person) => sum + (person.name === name ? person.labels : 0), 0);
    if (labels > 0 && name !== me) setKnown({ name, labels });
    else take(name);
  };
  if (known)
    return (
      <div className="who" role="group" aria-label="Your short name">
        <p>
          “{known.name}” has given {labelsText(known.labels)} already. Is this you?
        </p>
        <div className="who-line">
          <button type="button" className="primary" autoFocus onClick={() => take(known.name)}>
            Yes, that is me
          </button>
          <button type="button" onClick={() => setKnown(null)}>
            No, another name
          </button>
        </div>
      </div>
    );
  return (
    <form
      className="who"
      onSubmit={(event) => {
        event.preventDefault();
        check();
      }}
    >
      <label htmlFor={id}>Your short name</label>
      <div className="who-line">
        <input
          id={id}
          type="text"
          value={text}
          maxLength={40}
          spellCheck={false}
          autoComplete="off"
          autoCapitalize="off"
          placeholder="Initials, for example"
          aria-invalid={isWrong}
          aria-describedby={`${id}-hint`}
          onChange={(event) => {
            setText(event.target.value);
            setWrong(false);
          }}
        />
        <button type="submit" className="primary">
          That is me
        </button>
        {onCancel && (
          <button type="button" className="quiet" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
      <p id={`${id}-hint`} className={isWrong ? 'mistake' : 'hint'}>
        {isWrong ? RULE : 'It stands beside each of your labels, so that several people can compare theirs.'}
      </p>
    </form>
  );
}
