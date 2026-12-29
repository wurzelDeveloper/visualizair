import { useEffect, useRef } from 'react';
import { Traceback } from '../analyses/ResultCard';
import { IconButton } from '../ui/controls';
import { FileChooser } from './FileChooser';
import { ImportForm } from './ImportForm';
import type { ImportProcess } from './useImport';
import './imports.css';

interface ImportDialogProps {
  open: boolean;
  onClose: () => void;
  process: ImportProcess;
  datasets: string[];
}

export function ImportDialog({ open, onClose, process, datasets }: ImportDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const { state } = process;
  const { step } = state;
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
    <dialog ref={dialog} className="dialog import" aria-labelledby="import-title" onClose={onClose}>
      <header>
        <h2 ref={title} id="import-title" tabIndex={-1}>
          Import a recording
        </h2>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </header>
      {open && (
        <>
          {state.step === 'files' && (
            <FileChooser
              hint="Choose tables (CSV, Parquet) or adsb.lol archives. Several files, or a whole folder, become one dataset. Your files stay as they are."
              wholeFolder
              busy={state.busy}
              mistake={state.mistake?.message ?? null}
              onChange={process.forget}
              onChoose={(paths) => void process.choose(paths)}
            />
          )}
          {state.step === 'form' && state.found && (
            <>
              <ImportForm
                found={state.found}
                answers={state.answers}
                onAnswers={process.answer}
                name={state.name}
                onName={process.rename}
                datasets={datasets}
                taken={state.taken}
                busy={state.busy}
                mistake={state.mistake?.message ?? null}
                onBack={process.back}
                onImport={(overwrite) => void process.begin(overwrite)}
              />
              <Traceback text={state.mistake?.detail ?? null} />
            </>
          )}
          {state.step === 'running' && state.job && (
            <div className="importing" role="status">
              <progress
                max={1}
                value={state.job.progress > 0 ? state.job.progress : undefined}
                aria-label="Progress of the import"
              />
              <p>
                {state.job.state === 'waiting'
                  ? 'Waiting for another import…'
                  : state.job.text || 'Importing…'}
              </p>
              <p className="hint">You can close this window. The import goes on.</p>
              <footer>
                <button type="button" onClick={process.cancel}>
                  Cancel the import
                </button>
                <span className="spacer" />
                <button type="button" onClick={onClose}>
                  Close
                </button>
              </footer>
            </div>
          )}
        </>
      )}
    </dialog>
  );
}
