import { useEffect, useRef } from 'react';
import { Traceback } from '../analyses/ResultCard';
import { FileChooser } from '../imports/FileChooser';
import { IconButton } from '../ui/controls';
import { AddForm } from './AddForm';
import type { AeroAdd } from './useAeroAdd';
import '../imports/imports.css';

const OWN_OBJECTS =
  'https://github.com/wurzelDeveloper/visualizair/blob/main/docs/airspaces.md#your-own-objects';

/** Adds an AIXM or GeoJSON file to the data on this computer. */
export function AddDialog({ open, onClose, add }: { open: boolean; onClose: () => void; add: AeroAdd }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const { step, found, busy, mistake, job, old } = add.state;
  // The button that led to the next step is gone, and with it the focus.
  const last = useRef(step);
  useEffect(() => {
    if (open && last.current !== step) title.current!.focus();
    last.current = step;
  }, [open, step]);
  useEffect(() => {
    if (open) dialog.current!.showModal();
    else dialog.current!.close();
  }, [open]);
  return (
    <dialog ref={dialog} className="dialog import" aria-labelledby="add-title" onClose={onClose}>
      <header>
        <h2 ref={title} id="add-title" tabIndex={-1}>
          {old ? `Replace “${old.title}”` : 'Add aeronautical data'}
        </h2>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </header>
      {open && step === 'files' && (
        <FileChooser
          hint={
            <>
              Choose files in AIXM 5.1 or GeoJSON, also as zip. Files that belong together become one set.
              Your files stay as they are.{' '}
              {old && 'The stored set is removed as soon as the new one is ready. '}
              Routes, reporting points and areas that you have drawn yourself can come from GeoJSON, for
              example the VFR routes of a chart.{' '}
              <a href={OWN_OBJECTS} target="_blank" rel="noreferrer">
                How to write such a file, with an example
              </a>
            </>
          }
          wholeFolder={false}
          busy={busy}
          mistake={mistake?.message ?? null}
          onChange={add.forget}
          onChoose={(paths) => void add.choose(paths)}
        />
      )}
      {open && step === 'form' && found && (
        <>
          <AddForm
            found={found}
            busy={busy}
            mistake={mistake?.message ?? null}
            onBack={add.back}
            onReplace={(id) => void add.propose(id)}
            old={old}
            onAdd={(options, set, replace) => void add.begin(options, set, replace)}
          />
          <Traceback text={mistake?.detail ?? null} />
        </>
      )}
      {open && step === 'running' && job && (
        <div className="importing" role="status">
          <progress
            max={1}
            value={job.progress > 0 ? job.progress : undefined}
            aria-label="Progress of the import"
          />
          <p>{job.state === 'waiting' ? 'Waiting for another import…' : job.text || 'Reading the files…'}</p>
          <p className="hint">You can close this window. The import goes on.</p>
          <footer>
            <button type="button" onClick={add.cancel}>
              Cancel the import
            </button>
            <span className="spacer" />
            <button type="button" onClick={onClose}>
              Close
            </button>
          </footer>
        </div>
      )}
    </dialog>
  );
}
