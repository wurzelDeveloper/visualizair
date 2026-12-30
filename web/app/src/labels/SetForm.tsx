import { useId, useState } from 'react';
import type { LabelSetInfo } from '@visualizair/sdk';
import { useViewer } from '../hooks';
import { FormHead } from './FormHead';
import { useLabels, useTask } from './useLabels';
import { WhoAreYou } from './WhoAreYou';

interface SetFormProps {
  /** Then it says what labels are good for. */
  isFirst: boolean;
  onBack: (() => void) | null;
  onDone: (set: LabelSetInfo) => void;
}

export function SetForm({ isFirst, onBack, onDone }: SetFormProps) {
  const { flightLabels } = useViewer();
  const { state, me } = useLabels();
  const { busy, mistake, run } = useTask();
  const [title, setTitle] = useState('');
  const id = useId();
  return (
    <section className="section" aria-label="New label set">
      <FormHead title={isFirst ? 'Label flights yourself' : 'New label set'} onBack={onBack} />
      {isFirst && (
        <p className="description">
          Say about each flight what the data does not know, for example whether it was VFR or IFR. You can
          filter, colour and export by it, and several people can put their labels together.
        </p>
      )}
      <p className="hint">
        Has somebody given you the folder of a set? Copy it into {state.answer?.folder}. It then appears here
        by itself.
      </p>
      {me === '' ? (
        <WhoAreYou />
      ) : (
        <form
          className="label-form"
          onSubmit={(event) => {
            event.preventDefault();
            run(async () => onDone(await flightLabels.create(title.trim(), me)));
          }}
        >
          <label htmlFor={id}>Name of the set</label>
          <input
            id={id}
            type="text"
            autoFocus
            value={title}
            maxLength={100}
            placeholder="What you want to find out"
            aria-describedby={`${id}-hint`}
            onChange={(event) => setTitle(event.target.value)}
          />
          <p id={`${id}-hint`} className="hint">
            A set is one task with its questions and all answers. It is a folder in {state.answer?.folder}.
          </p>
          {mistake && (
            <p className="mistake" role="alert">
              {mistake}
            </p>
          )}
          <div className="form-actions">
            <button type="submit" className="primary" disabled={busy || title.trim() === ''}>
              {busy ? 'One moment…' : 'Create the set'}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
