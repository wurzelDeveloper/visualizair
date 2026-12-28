import { useId, useRef, useState } from 'react';
import type { AnalysisInfo, AnalysisResult, ResultLayer, ShownResult, TableInfo } from '@visualizair/sdk';
import { resultFilters } from '../filters/filterState';
import { useAttributes } from '../filters/useAttributes';
import { count, plural } from '../format';
import { useCurrent, useViewer } from '../hooks';
import { duration } from '../time';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Chart } from './Chart';
import { TableExport } from './Exports';
import { useLargeView } from './hooks';
import { staleText } from './legends';
import { ParamForm } from './ParamForm';
import { hasPlaces } from './tableData';
import { ResultGrid } from './ResultGrid';
import { fieldsOf, paramsText, splitUnit, usedParams } from './schema';
import { factText, scopeText } from './scope';
import { useResultTable } from './useResultTable';

interface ResultCardProps {
  shown: ShownResult;
  /** Null if the page cannot run it: it comes from a notebook, or the plugin is gone or broken. */
  info: AnalysisInfo | null;
  onClose: () => void;
}

/** One analysis on the page: how far it is, what it found, and how that is shown on the map. */
export function ResultCard({ shown, info, onClose }: ResultCardProps) {
  const { analyses } = useViewer();
  const id = useId();
  const [editing, setEditing] = useState(false);
  const change = useRef<HTMLButtonElement>(null);
  const { analysis, title, result, job, error, follow } = shown;
  const fields = info ? fieldsOf(info.parameters) : [];
  // What stands above the numbers has to be what they were calculated with, also after a mistake in the next run.
  const settings = result && !job ? usedParams(fields, result.info.params) : paramsText(fields, shown.params);
  return (
    <section className="section result-card" aria-labelledby={id}>
      <header>
        <h3 id={id} tabIndex={-1} data-entry={analysis}>
          {title}
        </h3>
        <IconButton icon="close" label={`Close ${title}`} onClick={onClose} />
      </header>
      {fields.length > 0 && (
        <div className="settings">
          {!editing && <p className="hint">{settings}</p>}
          <button
            ref={change}
            type="button"
            className="quiet"
            aria-expanded={editing}
            onClick={() => setEditing(!editing)}
          >
            {editing ? 'Close settings' : 'Change'}
          </button>
        </div>
      )}
      {editing && info && (
        <ParamForm
          info={info}
          name={analysis}
          params={shown.params}
          onRun={(params) => {
            analyses.run(analysis, params);
            setEditing(false);
            change.current!.focus();
          }}
        />
      )}
      <Status shown={shown} canRun={info !== null} />
      {info && (result || job) && (
        <label className="check follow" title="Runs again whenever time window, altitude or filters change">
          <input
            type="checkbox"
            checked={follow}
            onChange={(event) => analyses.setFollow(analysis, event.target.checked)}
          />
          Keep up to date with the filters
        </label>
      )}
      {error && !job && (
        <Failure error={error} hasResult={result !== null} onAgain={() => analyses.again(analysis)} />
      )}
      {result && <Findings shown={shown} result={result} />}
    </section>
  );
}

/** Progress, or that the result is no longer that of the filters. Always in the same place. */
function Status({ shown, canRun }: { shown: ShownResult; canRun: boolean }) {
  const { analysis, job, result, stale, isFromElsewhere, error, follow } = shown;
  const { analyses } = useViewer();
  if (job)
    return (
      <div className="job" role="status">
        <progress
          max={1}
          // Without a number the bar only shows that something happens.
          value={job.state === 'running' && job.progress > 0 ? job.progress : undefined}
          aria-label="Progress"
        />
        <span className="hint">
          {job.state === 'waiting' ? 'Waiting for another calculation…' : job.text || 'Calculating…'}
        </span>
        <button type="button" onClick={() => analyses.cancel(analysis)}>
          Cancel
        </button>
      </div>
    );
  // After a failure the message has its own button.
  if (stale && result && !error && !follow)
    return (
      <div className="stale" role="status">
        <Icon name="warning" />
        <span>{staleText(shown)}</span>
        {canRun && (
          <button type="button" onClick={() => analyses.again(analysis)}>
            {isFromElsewhere ? 'Run with the filters of the page' : 'Run again'}
          </button>
        )}
      </div>
    );
  return null;
}

interface FailureProps {
  error: NonNullable<ShownResult['error']>;
  hasResult: boolean;
  onAgain: () => void;
}

export function Failure({ error, hasResult, onAgain }: FailureProps) {
  return (
    <div className="failure" role="alert">
      <Icon name="warning" />
      <div>
        <p>{error.message}</p>
        {hasResult && <p className="hint">Below is the result from before.</p>}
        <Traceback text={error.detail} />
        <button type="button" onClick={onAgain}>
          Try again
        </button>
      </div>
    </div>
  );
}

/** For the author of the plugin. Everybody else needs only the sentence above it. */
export function Traceback({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <details>
      <summary>Details</summary>
      <pre>{text}</pre>
    </details>
  );
}

function Findings({ shown, result }: { shown: ShownResult; result: AnalysisResult }) {
  const current = useCurrent();
  const attributes = useAttributes();
  const { info } = result;
  const { facts, notes, charts, tables, scope } = info;
  return (
    <div className="findings" aria-busy={shown.job !== null}>
      {current && (
        <p className="hint basis" title={`Calculated in ${duration(info.seconds)}`}>
          {scopeText(scope, info.flights, current.detail, resultFilters(shown, current, attributes))}
        </p>
      )}
      {facts.length > 0 && (
        <dl className="tiles">
          {facts.map(({ label, value }) => {
            const [name, unit] = splitUnit(label);
            const text = `${factText(value)}${unit && ` ${unit}`}`;
            return (
              <div key={label} className={text.length > 14 || name.length > 26 ? 'wide' : undefined}>
                <dt>{name}</dt>
                <dd>{text}</dd>
              </div>
            );
          })}
        </dl>
      )}
      {shown.layers.length > 0 && (
        <ul className="layers" aria-label="On the map">
          {shown.layers.map((layer) => (
            <LayerRow key={layer.spec.id} analysis={shown.analysis} layer={layer} />
          ))}
        </ul>
      )}
      {charts.map((chart, i) => (
        <ChartBlock key={i} shown={shown} result={result} index={i} title={chart.title} />
      ))}
      {tables.map((table, i) => (
        <TableBlock key={table.name} shown={shown} result={result} index={i} info={table} />
      ))}
      {notes.length > 0 && (
        <ul className="result-notes" aria-label="Notes">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function LayerRow({ analysis, layer }: { analysis: string; layer: ResultLayer }) {
  const { analyses } = useViewer();
  const { spec, visible, opacity, error } = layer;
  const set = (change: { visible?: boolean; opacity?: number }) =>
    analyses.setLayer(analysis, spec.id, change);
  return (
    <li>
      <IconButton
        icon={visible ? 'eye' : 'eyeOff'}
        label={visible ? `Hide ${spec.title}` : `Show ${spec.title}`}
        className="eye"
        aria-pressed={visible}
        onClick={() => set({ visible: !visible })}
      />
      <span className="name" title={spec.title}>
        {spec.title}
      </span>
      {error ? (
        <span className="mistake">{error}</span>
      ) : (
        <input
          type="range"
          min={5}
          max={100}
          step={5}
          disabled={!visible}
          value={Math.round(opacity * 100)}
          aria-label={`Opacity of ${spec.title}`}
          aria-valuetext={`${Math.round(opacity * 100)} %`}
          title={`Opacity ${Math.round(opacity * 100)} %`}
          onChange={(event) => set({ opacity: event.target.valueAsNumber / 100 })}
        />
      )}
    </li>
  );
}

interface BlockProps {
  shown: ShownResult;
  result: AnalysisResult;
  index: number;
}

function ChartBlock({ shown, result, index, title }: BlockProps & { title: string }) {
  const { open } = useLargeView();
  return (
    <figure>
      <figcaption>
        <span className="name">{title || `Chart ${index + 1}`}</span>
        <IconButton
          icon="large"
          label="Open the chart below the map"
          onClick={() => open({ analysis: shown.analysis, kind: 'chart', index })}
        />
      </figcaption>
      <Chart result={result} index={index} />
    </figure>
  );
}

function TableBlock({ shown, result, index, info }: BlockProps & { info: TableInfo }) {
  const { open } = useLargeView();
  const [folded, setFolded] = useState(index > 0);
  return (
    <div className="table-block">
      <div className="caption">
        <button type="button" className="fold" aria-expanded={!folded} onClick={() => setFolded(!folded)}>
          <Icon name={folded ? 'right' : 'down'} />
          <span className="name">{info.title}</span>
          <span className="hint">{plural(info.rows, 'row')}</span>
        </button>
        <IconButton
          icon="large"
          label={`Open the table ${info.title} below the map`}
          onClick={() => open({ analysis: shown.analysis, kind: 'table', index })}
        />
        <TableExport result={result} table={info.name} />
      </div>
      {!folded && <TablePreview shown={shown} result={result} info={info} />}
    </div>
  );
}

const PREVIEW_ROWS = 6;
const ROW = 26;
const HEAD = 28;

function TablePreview(props: { shown: ShownResult; result: AnalysisResult; info: TableInfo }) {
  const { shown, result, info } = props;
  const { layers } = shown;
  const { table, problem } = useResultTable(result, info.name);
  if (problem) return <p className="mistake">{problem}</p>;
  // The scroll bar for the width needs some room too.
  const height = HEAD + ROW * Math.min(PREVIEW_ROWS, Math.max(2, info.rows)) + 10;
  return (
    <>
      <div className="preview" style={{ height }}>
        {table && <ResultGrid shown={shown} table={table} />}
      </div>
      <TableHints info={info} layers={layers} shown={table?.numRows ?? null} />
    </>
  );
}

interface TableHintsProps {
  info: TableInfo;
  layers: readonly ResultLayer[];
  /** Number of rows that the page has. */
  shown: number | null;
}

export function TableHints({ info, layers, shown }: TableHintsProps) {
  const hints = [
    info.flights
      ? 'Choose a row to see its flights.'
      : hasPlaces(layers, info.name) && 'Choose a row to see it on the map.',
    info.truncated &&
      shown !== null &&
      `The page shows the first ${count(shown)} rows; a saved table has all.`,
  ].filter(Boolean);
  return hints.length > 0 ? <p className="hint">{hints.join(' ')}</p> : null;
}
