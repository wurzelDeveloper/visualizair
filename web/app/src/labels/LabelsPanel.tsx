import { useEffect, useRef, useState } from 'react';
import { type LabelSetInfo, type OpenDataset } from '@visualizair/sdk';
import { count } from '../format';
import { useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { ColumnForm } from './ColumnForm';
import { ColumnNumbers, useSummary } from './Numbers';
import { SetForm } from './SetForm';
import { Sharing } from './Sharing';
import { useLabels } from './useLabels';
import { WhoAreYou } from './WhoAreYou';
import { closedText, KINDS } from './words';
import './labels.css';

/** The set with its columns, the form of a new set, or that of a column: its id, or null for a new one. */
type View = 'set' | 'new set' | { column: string | null };

interface LabelsPanelProps {
  current: OpenDataset;
  onNotice: (text: string) => void;
}

/** The label sets: which one is used, its columns, how far the work is, and how several people share it. */
export function LabelsPanel({ current, onNotice }: LabelsPanelProps) {
  const { flightLabels } = useViewer();
  const { state, sets, set, missing, choose, me } = useLabels();
  const [view, setView] = useState<View>('set');
  const [isNaming, setNaming] = useState(false);

  const box = useRef<HTMLDivElement>(null);
  /** Selector of what gets the focus next. What had it goes away with the view it was in. */
  const goal = useRef<string | null>(null);
  useEffect(() => {
    if (goal.current) box.current?.querySelector<HTMLElement>(goal.current)?.focus();
    goal.current = null;
  });
  const go = (next: View, focus: string) => {
    goal.current = focus;
    setView(next);
  };

  const named = () => {
    goal.current = '[data-goal="name"]';
    setNaming(false);
  };

  if (!state.answer)
    return (
      <div className="labels-panel scroll">
        <div className="section">
          {state.problem === null ? (
            <p className="hint" role="status">
              Looking for label sets…
            </p>
          ) : (
            <p role="alert">
              {state.problem}{' '}
              <button type="button" className="quiet" onClick={() => void flightLabels.reload()}>
                Try again
              </button>
            </p>
          )}
        </div>
      </div>
    );
  const problems = <Problems texts={state.answer.problems} title="Label sets that cannot be used" />;
  if (missing && view !== 'new set')
    return (
      <div key="missing" ref={box} className="labels-panel scroll">
        <section className="section missing-set" aria-label="Label set">
          <p role="alert">
            The folder of the set “{missing.title}” is no longer there: <code>{missing.folder}</code>
          </p>
          <p className="hint">
            The set comes back by itself when the folder does, for example after a drive is connected again.
          </p>
          {sets.length > 0 && (
            <select aria-label="Label set" value="" onChange={(event) => choose(event.target.value)}>
              <option value="" disabled>
                Work with another set
              </option>
              {sets.map(({ name, title }) => (
                <option key={name} value={name}>
                  {title}
                </option>
              ))}
            </select>
          )}
          <button type="button" data-goal="new-set" onClick={() => go('new set', 'input')}>
            <Icon name="plus" />
            New set
          </button>
        </section>
        {problems}
      </div>
    );
  if (!set || view === 'new set')
    return (
      <div key="new set" ref={box} className="labels-panel scroll">
        <SetForm
          isFirst={!set && !missing}
          onBack={set || missing ? () => go('set', '[data-goal="new-set"]') : null}
          onDone={({ name }) => {
            choose(name);
            // A set without columns is of no use to anybody.
            go({ column: null }, 'input');
          }}
        />
        {problems}
      </div>
    );
  if (typeof view === 'object') {
    const column = set.columns.find(({ id }) => id === view.column) ?? null;
    return (
      <div key="column" ref={box} className="labels-panel scroll">
        <ColumnForm
          // For another column the form begins anew.
          key={`${set.name} ${view.column}`}
          set={set}
          column={column}
          onDone={(text) => {
            if (text) onNotice(text);
            go('set', view.column === null ? '[data-goal="new-column"]' : `[data-column="${view.column}"]`);
          }}
        />
      </div>
    );
  }
  const closed = closedText(set);
  return (
    <div key="set" ref={box} className="labels-panel scroll">
      <section className="section" aria-label="Label set">
        <div className="label-set-line">
          <select aria-label="Label set" value={set.name} onChange={(event) => choose(event.target.value)}>
            {sets.map(({ name, title }) => (
              <option key={name} value={name}>
                {title}
              </option>
            ))}
          </select>
          <button type="button" data-goal="new-set" onClick={() => go('new set', 'input')}>
            <Icon name="plus" />
            New set
          </button>
        </div>
        {set.note && <p className="hint">{set.note}</p>}
        {closed ? (
          <p className="hint">{closed}</p>
        ) : me === '' || isNaming ? (
          <WhoAreYou onCancel={me === '' ? undefined : named} onDone={named} />
        ) : (
          <p className="me">
            You label as <b>{me}</b>
            <button
              type="button"
              className="quiet"
              data-goal="name"
              onClick={() => {
                goal.current = '.who input';
                setNaming(true);
              }}
            >
              Change
            </button>
          </p>
        )}
      </section>
      <Columns
        current={current}
        set={set}
        onEdit={(column) => go({ column }, 'input')}
        isClosed={closed !== null}
      />
      <Problems texts={set.problems} title="Problems in the files of this set" />
      <Sharing set={set} onNotice={onNotice} />
      {problems}
    </div>
  );
}

interface ColumnListProps {
  current: OpenDataset;
  set: LabelSetInfo;
  isClosed: boolean;
  /** Null: a new one. */
  onEdit: (column: string | null) => void;
}

function Columns({ current, set, isClosed, onEdit }: ColumnListProps) {
  const summary = useSummary(current.detail, set);
  const shown = set.columns.filter(({ hidden }) => !hidden);
  const hidden = set.columns.filter((column) => column.hidden);
  const edit = (id: string, title: string) =>
    !isClosed && (
      <button type="button" className="quiet" data-column={id} onClick={() => onEdit(id)}>
        Change<span className="visually-hidden"> {title}</span>
      </button>
    );
  return (
    <section className="section" aria-label="Columns">
      <header>
        <h3>What is said about a flight</h3>
      </header>
      {shown.length === 0 && !isClosed && (
        <p className="hint">
          Nothing yet. A column is one question, such as “Flight rules” with VFR and IFR.
        </p>
      )}
      <ul className="column-list">
        {shown.map((column) => (
          <li key={column.id}>
            <div className="label-head">
              <h4 title={column.title}>{column.title}</h4>
              <span className="hint">{KINDS[column.kind]}</span>
              {edit(column.id, column.title)}
            </div>
            <ColumnNumbers
              current={current}
              set={set}
              column={column}
              summary={summary?.columns.find((entry) => entry.column === column.id) ?? null}
            />
          </li>
        ))}
      </ul>
      {!isClosed && (
        <button type="button" data-goal="new-column" onClick={() => onEdit(null)}>
          <Icon name="plus" />
          Add a column
        </button>
      )}
      {hidden.length > 0 && (
        <details className="hidden-columns">
          <summary>{count(hidden.length)} hidden</summary>
          <ul>
            {hidden.map(({ id, title }) => (
              <li key={id} className="label-head">
                <span>{title}</span>
                {edit(id, title)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Problems({ texts, title }: { texts: readonly string[]; title: string }) {
  if (texts.length === 0) return null;
  return (
    <section className="section file-problems" aria-label={title}>
      <header>
        <h3>
          <Icon name="warning" />
          {title}
        </h3>
      </header>
      <ul>
        {texts.map((text) => (
          <li key={text}>{text}</li>
        ))}
      </ul>
    </section>
  );
}
