import { useEffect, useMemo, useRef, useState } from 'react';
import type { ExportPreview, OpenDataset } from '@visualizair/sdk';
import { isAbort } from '@visualizair/sdk';
import { Traceback } from '../analyses/ResultCard';
import { scopeText, wholeScopeText } from '../analyses/scope';
import { useServices, useViewer } from '../hooks';
import { ExportLabels } from '../labels/ExportLabels';
import { useLabels } from '../labels/useLabels';
import { sizeText } from '../imports/request';
import { IconButton, Segments } from '../ui/controls';
import { Icon } from '../ui/Icon';
import {
  type Choice,
  type Chosen,
  chosen,
  contentText,
  emptyText,
  exportRequest,
  FIRST_CHOICE,
  FORMATS,
  limitsPositions,
  needsPoints,
  noteLabels,
} from './request';
import type { ExportProcess } from './useExport';
import '../imports/imports.css';
import './exports.css';

interface ExportDialogProps {
  current: OpenDataset;
  open: boolean;
  onClose: () => void;
  process: ExportProcess;
}

/** Saves what the filters leave as files for other programs. */
export function ExportDialog({ current, open, onClose, process }: ExportDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [choice, setChoice] = useState(FIRST_CHOICE);
  const { step, job, bytes, saved, mistake } = process.state;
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
  const { again } = process;
  useEffect(() => {
    if (!open && saved) again(); // next time there is something else to export
  }, [open, saved, again]);
  return (
    <dialog ref={dialog} className="dialog import" aria-labelledby="export-title" onClose={onClose}>
      <header>
        <h2 ref={title} id="export-title" tabIndex={-1}>
          Export flights
        </h2>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </header>
      {open && step === 'form' && (
        <>
          <ExportForm current={current} choice={choice} onChoice={setChoice} process={process} />
          <Traceback text={mistake?.detail ?? null} />
        </>
      )}
      {open && step === 'running' && job && (
        <div className="importing" role="status">
          <progress
            max={1}
            value={job.progress > 0 ? job.progress : undefined}
            aria-label="Progress of the export"
          />
          <p>{job.text || (job.state === 'waiting' ? 'Waiting for another export…' : 'Exporting…')}</p>
          <p className="hint">You can close this window. The export goes on.</p>
          <footer>
            <button type="button" onClick={process.cancel}>
              Cancel the export
            </button>
            <span className="spacer" />
            <button type="button" onClick={onClose}>
              Close
            </button>
          </footer>
        </div>
      )}
      {open && step === 'ready' && (
        <div className="importing">
          <p role="status">The export is ready: one zip file with {sizeText(bytes)}.</p>
          <p className="hint">
            {saved && 'The browser saves it where it puts downloads. '}README.txt in it says what the files
            are, and what may be done with them.
          </p>
          <footer>
            <button type="button" onClick={process.again}>
              Export something else
            </button>
            <span className="spacer" />
            <button type="button" className={saved ? '' : 'primary'} onClick={() => void process.save()}>
              {saved ? 'Save it again' : 'Save the file'}
            </button>
            <button type="button" className={saved ? 'primary' : ''} onClick={onClose}>
              Close
            </button>
          </footer>
        </div>
      )}
    </dialog>
  );
}

interface ExportFormProps {
  current: OpenDataset;
  choice: Choice;
  onChoice: (choice: Choice) => void;
  process: ExportProcess;
}

const LEVELS = [
  { value: 'raw', label: 'Every position' },
  { value: '5s', label: 'One per 5 s' },
  { value: '30s', label: 'One per 30 s' },
] as const;

function ExportForm({ current, choice, onChoice, process }: ExportFormProps) {
  const viewer = useViewer();
  // `current` is new after every change of the filters. Behind this window nobody can move the time.
  const what = useMemo(() => chosen(current, viewer), [current, viewer]);
  const { preview, problem } = usePreview(what, choice);
  const { busy, mistake } = process.state;
  const set = (change: Partial<Choice>) => onChoice({ ...choice, ...change });
  const withPoints = choice.points || needsPoints(choice.format);
  const isEmpty = preview?.flights === 0;
  const { sets } = useLabels();
  const titleOf = (column: string) =>
    sets.find(({ name }) => name === choice.labels?.set)?.columns.find(({ id }) => id === column)?.title ??
    column;
  // Labels are no filter.
  const passing = preview && preview.flights + (preview.withoutLabels ?? 0);
  return (
    <form
      className="import-form export-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!what) return;
        noteLabels(viewer, choice);
        void process.begin(what.dataset, exportRequest(choice, what));
      }}
    >
      <div className="scroll">
        <p>
          <Subject what={what} current={current} flights={passing} />
        </p>
        <fieldset>
          <legend>Format</legend>
          {FORMATS.map(({ value, label, hint }) => (
            <label key={value}>
              <input
                type="radio"
                name="format"
                checked={choice.format === value}
                onChange={() => set({ format: value })}
              />
              <span>{label}</span>
              <span className="hint">{hint}</span>
            </label>
          ))}
        </fieldset>
        <section aria-label="Content">
          <h3>Content</h3>
          <label className="check">
            <input
              type="checkbox"
              checked={withPoints}
              disabled={needsPoints(choice.format)}
              onChange={(event) => set({ points: event.target.checked })}
            />
            Positions, besides the list of flights
          </label>
          {withPoints && (
            <Segments
              label="How many positions"
              value={choice.level}
              options={[...LEVELS]}
              onChange={(level) => set({ level })}
            />
          )}
          {withPoints && what && limitsPositions(what.scope) && (
            <label className="check">
              <input
                type="checkbox"
                checked={choice.wholeFlights}
                onChange={(event) => set({ wholeFlights: event.target.checked })}
              />
              Whole flights, also their positions outside the chosen times and altitudes
            </label>
          )}
        </section>
        <ExportLabels
          value={choice.labels}
          preview={preview}
          // For what a flight was, its whole way counts.
          onChange={(labels) => set({ labels, ...(labels && !choice.labels && { wholeFlights: true }) })}
        />
        <p className="amount" role="status" aria-busy={!preview}>
          {problem !== null
            ? ''
            : !preview
              ? 'Counting…'
              : isEmpty
                ? ''
                : contentText(preview, { ...choice, points: withPoints })}
        </p>
        {preview && <Terms preview={preview} />}
      </div>
      {(problem ?? mistake?.message) && (
        <p className="mistake" role="alert">
          {problem ?? mistake!.message}
        </p>
      )}
      <footer>
        {/* Beside the button that it explains, because the rest of the form may be out of sight. */}
        <p className="spacer" role="status">
          {problem === null && isEmpty && emptyText(preview, choice.labels, titleOf)}
        </p>
        <button type="submit" className="primary" disabled={busy || !what || isEmpty || problem !== null}>
          {busy ? 'One moment…' : 'Export'}
        </button>
      </footer>
    </form>
  );
}

function Subject(props: { what: Chosen | null; current: OpenDataset; flights: number | null }) {
  const { what, current, flights } = props;
  if (!what)
    return current.areaProblem !== null
      ? 'The flights in the area of the filter are not known. Remove that filter to export.'
      : 'Waiting for the values of a filter…';
  const { scope, filters } = what;
  const everything = scope.flightBits === null && !limitsPositions(scope);
  if (everything) return `The whole recording “${current.detail.title}”.`;
  const text =
    flights === null
      ? scopeText(scope, null, current.detail, filters)
      : wholeScopeText(scope, flights, current.detail, filters);
  return `What the filters leave: ${text}.`;
}

/** Whether the files may be passed on. The page never hides that behind a click. */
function Terms({ preview: { redistributable, licence } }: { preview: ExportPreview }) {
  const [first, ...others] = licence;
  return (
    <section className={redistributable ? 'terms' : 'terms warning'} aria-label="Source and licence">
      {!redistributable && <Icon name="warning" />}
      <div>
        <p className="first">{first}</p>
        {others.map((sentence) => (
          <p key={sentence} className="hint">
            {sentence}
          </p>
        ))}
      </div>
    </section>
  );
}

/** Quick changes of the choice are one question. */
const CALM_MS = 150;

/** What the export would contain. The answer before stays until the next one is there, so that nothing jumps. */
function usePreview(what: Chosen | null, choice: Choice) {
  const { exports } = useServices();
  const [answer, setAnswer] = useState<{ preview: ExportPreview | null; problem: string | null }>({
    preview: null,
    problem: null,
  });
  useEffect(() => {
    if (!what) return;
    const controller = new AbortController();
    const ask = () =>
      exports.preview(what.dataset, exportRequest(choice, what), controller.signal).then(
        (preview) => setAnswer({ preview, problem: null }),
        (error: unknown) => {
          if (isAbort(error)) return;
          setAnswer({ preview: null, problem: error instanceof Error ? error.message : String(error) });
        },
      );
    const timer = setTimeout(() => void ask(), CALM_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [exports, what, choice]);
  return answer;
}
