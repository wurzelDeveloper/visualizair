import { useEffect, useRef } from 'react';
import { Traceback } from '../analyses/ResultCard';
import { DownloadForm } from '../downloads/DownloadForm';
import { Running } from '../downloads/Running';
import type { DownloadProcess } from '../downloads/useDownload';
import type { SourceList } from '../downloads/useSources';
import { plural } from '../format';
import { IconButton, Segments } from '../ui/controls';
import { FileChooser } from './FileChooser';
import { ImportForm } from './ImportForm';
import type { ImportProcess } from './useImport';
import './imports.css';
import '../downloads/downloads.css';

/** From where a recording comes: files on the computer of the server, or a download. */
export type Way = 'files' | 'download';

interface ImportDialogProps {
  open: boolean;
  onClose: () => void;
  way: Way;
  onWay: (way: Way) => void;
  process: ImportProcess;
  /** Why files cannot be imported; null if they can. */
  noFiles: string | null;
  download: DownloadProcess;
  /** Without any, the dialog is about files alone. */
  sources: SourceList;
  datasets: string[];
}

export function ImportDialog(props: ImportDialogProps) {
  const { open, onClose, onWay, process, noFiles, download, sources, datasets } = props;
  const hasSources = sources.all.length > 0;
  const way = hasSources ? props.way : 'files';
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const { state } = process;
  const step = way === 'files' ? state.step : isDownloading(download) ? 'running' : 'form';
  // The button that led to the next step is gone, and with it the focus.
  const last = useRef({ step, way });
  useEffect(() => {
    if (open && last.current.step !== step && last.current.way === way) title.current!.focus();
    last.current = { step, way };
  }, [open, step, way]);
  useEffect(() => {
    if (open) dialog.current!.showModal();
    else dialog.current!.close();
  }, [open]);
  return (
    <dialog ref={dialog} className="dialog import" aria-labelledby="import-title" onClose={onClose}>
      <header>
        <h2 ref={title} id="import-title" tabIndex={-1}>
          {hasSources ? 'Add a recording' : 'Import a recording'}
        </h2>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </header>
      {open && hasSources && (
        <Segments
          label="Where the recording comes from"
          value={way}
          options={[
            { value: 'files', label: 'From files' },
            { value: 'download', label: 'Download' },
          ]}
          onChange={onWay}
        />
      )}
      {open && way === 'download' && <Download {...{ onClose, download, sources, datasets }} />}
      {open && way === 'files' && noFiles !== null && <p>{noFiles}</p>}
      {open && way === 'files' && noFiles === null && (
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

/** Something runs, and nobody has asked for the form beside it. */
export const isDownloading = ({ state }: DownloadProcess) => state.jobs.length > 0 && !state.another;

type DownloadProps = Pick<ImportDialogProps, 'onClose' | 'download' | 'sources' | 'datasets'>;

function Download({ onClose, download, sources, datasets }: DownloadProps) {
  const { state, showForm, cancel } = download;
  const { answer, refresh } = sources;
  // Keys may have been set in a terminal meanwhile.
  useEffect(() => {
    const look = () => void refresh();
    look();
    window.addEventListener('focus', look);
    return () => window.removeEventListener('focus', look);
  }, [refresh]);
  if (isDownloading(download))
    return (
      <>
        <div className="scroll downloads">
          <Running jobs={state.jobs} onCancel={cancel} />
        </div>
        <p className="hint">You can close this window. The download goes on.</p>
        <footer>
          <button type="button" className="quiet" onClick={() => showForm(true)}>
            Download something else, too
          </button>
          <span className="spacer" />
          <button type="button" onClick={onClose}>
            Close
          </button>
        </footer>
      </>
    );
  return (
    <>
      {state.jobs.length > 0 && (
        <p className="also-running">
          {plural(state.jobs.length, 'download')} not finished yet. A further one waits for its turn.{' '}
          <button type="button" className="quiet" onClick={() => showForm(false)}>
            Show {state.jobs.length === 1 ? 'it' : 'them'}
          </button>
        </p>
      )}
      <DownloadForm answer={answer!} refresh={refresh} process={download} datasets={datasets} />
    </>
  );
}
