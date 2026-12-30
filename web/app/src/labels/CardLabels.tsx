import { useEffect, useRef, useState } from 'react';
import {
  labelsName,
  type LabelColumnInfo,
  type LabelContent,
  type LabelEntry,
  type LabelWrite,
  type OpenDataset,
} from '@visualizair/sdk';
import { useAttributes } from '../filters/useAttributes';
import { count, flightName, plural } from '../format';
import { useViewer } from '../hooks';
import { Segments } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { focusFirst, useFocusAfter } from './focus';
import { isAbout, type OfColumn, ofColumn } from './ofFlight';
import { useLabels } from './useLabels';
import { useOfFlight } from './useOfFlight';
import { ValueControl } from './ValueControl';
import { WhoAreYou } from './WhoAreYou';
import { closedText, contentText } from './words';
import './labels.css';

/** The most flights that get one label at once, as the server allows it. */
const MOST_FLIGHTS = 1000;

interface CardLabelsProps {
  current: OpenDataset;
  flight: number;
  selection: readonly number[];
  /** Opens the panel in which columns are made. */
  onPanel: () => void;
}

/** In the card of the selected flight: what people say about it. Nothing without a label set. */
export function CardLabels({ current, flight, selection, onPanel }: CardLabelsProps) {
  const { state, set, sets, choose, me } = useLabels();
  const [wantsAll, setWantsAll] = useState(false);
  const section = useRef<HTMLElement>(null);
  const focusAfter = useFocusAfter();
  if (!set) return null;
  const columns = set.columns.filter(({ hidden }) => !hidden);
  const closed = closedText(set);
  const isAll = wantsAll && selection.length > 1;
  const { id: dataset, version } = current.detail;
  const of = { dataset, version, set: set.name, setId: set.id };
  // What was begun for other flights is not to be given to these. After other files have come, a number is another flight.
  const key = Object.values(of).join(' ');
  return (
    <section ref={section} className="card-labels" aria-label="Labels">
      <header>
        <h3>Labels</h3>
        {sets.length > 1 ? (
          <select aria-label="Label set" value={set.name} onChange={(event) => choose(event.target.value)}>
            {sets.map(({ name, title }) => (
              <option key={name} value={name}>
                {title}
              </option>
            ))}
          </select>
        ) : (
          <span className="hint" title={set.title}>
            {set.title}
          </span>
        )}
      </header>
      {closed ? (
        <p className="hint">{closed}</p>
      ) : me === '' ? (
        <WhoAreYou onDone={() => focusAfter(() => focusFirst(section.current))} />
      ) : (
        columns.length === 0 && (
          <p className="hint">
            This set has no columns yet.{' '}
            <button type="button" className="quiet" onClick={onPanel}>
              Add a column
            </button>
          </p>
        )
      )}
      {(me !== '' || closed) && columns.length > 0 && (
        <>
          {selection.length > 1 && (
            <Segments
              label="Which flights get the label"
              value={isAll ? 'all' : 'one'}
              options={[
                { value: 'one', label: 'This flight' },
                { value: 'all', label: `All ${count(selection.length)} selected` },
              ]}
              onChange={(next) => setWantsAll(next === 'all')}
            />
          )}
          {isAll ? (
            <OfSelection
              key={`${key} ${selection.join()}`}
              {...{ current, of, selection, columns, me, disabled: closed !== null }}
            />
          ) : (
            <OfOne
              key={key}
              {...{ current, of, flight, columns, version: set.version, me }}
              writes={state.writes}
              disabled={closed !== null}
            />
          )}
        </>
      )}
    </section>
  );
}

interface ColumnsProps {
  current: OpenDataset;
  columns: readonly LabelColumnInfo[];
  /** In which recording and set. */
  of: Pick<LabelWrite, 'dataset' | 'version' | 'set' | 'setId'>;
  me: string;
  disabled: boolean;
}

interface OfOneProps extends ColumnsProps {
  flight: number;
  /** Of the set. */
  version: string;
  writes: readonly LabelWrite[];
}

function OfOne({ current, of, flight, columns, version, me, writes, disabled }: OfOneProps) {
  const { flightLabels } = useViewer();
  const { warn } = useLabels();
  const { dataset, set } = of;
  const about = flightName(current.flights, flight);
  const { read, problem, retry } = useOfFlight(dataset, set, version, flight);
  /** "flight column" of what somebody wanted to see before the own label. */
  const [revealed, setRevealed] = useState<ReadonlySet<string>>(new Set());
  return (
    <>
      {problem !== null && (
        <p className="label-state failed" role="status">
          <Icon name="warning" />
          <span>What was said about this flight could not be read. {problem}</span>
          <button type="button" className="quiet" onClick={retry}>
            Try again
          </button>
        </p>
      )}
      <ul className="label-columns">
        {columns.map((column) => {
          const said = ofColumn(read, writes, { column, me, of, flight });
          const key = `${flight} ${column.id}`;
          const label = { ...of, column: column.id, flights: [flight], about, by: me };
          return (
            <ColumnOfFlight
              key={key}
              {...{ column, disabled, me }}
              of={said}
              isShown={said.isGiven || revealed.has(key) || disabled}
              onShow={() => setRevealed(new Set(revealed).add(key))}
              onSeen={() => flightLabels.saw({ set, column: column.id, flight })}
              onGive={(value) => flightLabels.give({ ...label, value })}
              onDecide={(value, over) => flightLabels.give({ ...label, value, over })}
              onAgain={(id) => flightLabels.again(id)}
              onLost={(text) =>
                warn(`“${text}” for ${about} in “${column.title}” is not a number. It was not saved.`)
              }
            />
          );
        })}
      </ul>
    </>
  );
}

interface ColumnOfFlightProps {
  column: LabelColumnInfo;
  of: OfColumn;
  me: string;
  disabled: boolean;
  /** Whether what others said is on the screen. */
  isShown: boolean;
  onShow: () => void;
  onSeen: () => void;
  onGive: (value: LabelContent) => void;
  onDecide: (value: LabelContent, over: string[]) => void;
  onAgain: (id: number) => void;
  onLost: (text: string) => void;
}

function ColumnOfFlight(props: ColumnOfFlightProps) {
  const { column, of, disabled, isShown, onSeen, onGive, onLost } = props;
  const box = useRef<HTMLLIElement>(null);
  const focusAfter = useFocusAfter();
  // The buttons that do these go away with it.
  const stay = () => focusFirst(box.current);
  const onAgain = (id: number) => {
    stay();
    props.onAgain(id);
  };
  const onDecide: ColumnOfFlightProps['onDecide'] = (value, over) => {
    stay();
    props.onDecide(value, over);
  };
  const hasOthers = of.others.length > 0 || of.rule !== null || of.decision !== null;
  const isSeen = isShown && hasOthers;
  useEffect(() => {
    if (isSeen) onSeen();
    // Said once for each flight and column, which are the key of this component.
  }, [isSeen]);
  return (
    <li ref={box}>
      <div className="label-head">
        <h4 title={column.description || column.title}>{column.title}</h4>
        <WriteState write={of.write} onAgain={onAgain} />
        {of.mine !== null && !disabled && (
          <button
            type="button"
            className="quiet"
            onClick={() => {
              stay();
              onGive(null);
            }}
          >
            Clear<span className="visually-hidden"> {column.title}</span>
          </button>
        )}
      </div>
      {column.description && <p className="hint">{column.description}</p>}
      <ValueControl {...{ column, disabled, onGive, onLost }} value={of.mine} />
      {of.isPart && (
        <p className="hint">
          You said this about a longer or shorter flight. Say it again if it holds for this one.
        </p>
      )}
      {hasOthers && !isShown && (
        <button
          type="button"
          className="quiet reveal"
          onClick={() => {
            focusAfter(() => box.current?.querySelector<HTMLElement>('.label-others')?.focus());
            props.onShow();
          }}
        >
          {of.others.length === 0 && of.decision === null ? 'Show what a rule says' : 'Show what others said'}
        </button>
      )}
      {isShown && <Others {...props} {...{ onDecide, onAgain }} />}
    </li>
  );
}

/** How far my last word is on its way. It never claims more than the server has confirmed. */
function WriteState({ write, onAgain }: { write: LabelWrite | null; onAgain: (id: number) => void }) {
  if (!write) return null;
  if (write.state === 'failed')
    return (
      <span className="label-state failed" role="alert" title={write.error ?? undefined}>
        <Icon name="warning" />
        <span>Not saved</span>
        <button type="button" className="quiet" onClick={() => onAgain(write.id)}>
          Try again
        </button>
      </span>
    );
  return (
    <span className="label-state" role="status">
      {write.state === 'saved' && <Icon name="check" />}
      {write.state === 'saving' ? 'Saving…' : write.value === null ? 'Cleared' : 'Saved'}
    </span>
  );
}

/** What others and rules say, whether all agree, and a way to settle it if not. */
function Others({ column, of, disabled, me, onDecide, onAgain }: ColumnOfFlightProps) {
  const { agreement, others, rule, decision, contents, over, people } = of;
  if (!agreement) return null;
  const isOpen = agreement === 'differ' || agreement === 'unclear';
  const canDecide = isOpen && others.length > 0 && contents.length > 0 && !disabled;
  const said = (entry: LabelEntry) => contentText(column, entry.value);
  return (
    <div className="label-others" tabIndex={-1}>
      {agreement === 'agreed' && <p>Checked by {plural(people, 'person', 'people')}: all say the same.</p>}
      {agreement === 'differ' && (
        <p className="differs">
          <Icon name="warning" />
          {others.length > 0 ? `${count(people)} people differ.` : 'The labels differ.'}
        </p>
      )}
      {agreement === 'unclear' && (
        <p className="differs">
          <Icon name="warning" />
          {unclearText(column, of)}
        </p>
      )}
      {agreement === 'rule' && rule && (
        <p>
          From {rule.from ? `the rule “${rule.from}”` : 'a rule'}: <b>{said(rule)}</b>. Nobody has checked it.
        </p>
      )}
      {decision && (
        <p>
          Decided by {decision.by === me ? 'you' : decision.by}: <b>{said(decision)}</b>
          {!disabled && (
            <button type="button" className="quiet" onClick={() => onDecide(null, [])}>
              Take it back
            </button>
          )}
        </p>
      )}
      {others.length > 0 && (
        <ul aria-label={`What others said about ${column.title}`}>
          {others.map((entry) => (
            <li key={entry.id}>
              {entry.by}: <b>{said(entry)}</b>
              {entry.fit === 'part' && <span className="hint"> for a longer or shorter flight</span>}
              {entry.note && <span className="hint"> {entry.note}</span>}
            </li>
          ))}
        </ul>
      )}
      {canDecide && (
        <div className="decide" role="group" aria-label={`Decide: ${column.title}`}>
          <span>Decide:</span>
          {contents.map((content) => (
            <button key={contentText(column, content)} type="button" onClick={() => onDecide(content, over)}>
              {contentText(column, content)}
            </button>
          ))}
        </div>
      )}
      <WriteState write={of.deciding} onAgain={onAgain} />
    </div>
  );
}

function unclearText({ kind }: LabelColumnInfo, { contents, isAllParts }: OfColumn): string {
  if (contents.length > 1) return 'Unclear: labels for parts of this flight say different things.';
  const isPassedOn = kind === 'choice' || kind === 'yesno';
  if (isAllParts && !isPassedOn)
    return `Unclear: the label is about a longer or shorter flight, and ${kind === 'choices' ? 'several values do' : `a ${kind} does`} not hold for a part.`;
  return 'Unclear: the label holds for only a part of this flight.';
}

interface OfSelectionProps extends ColumnsProps {
  selection: readonly number[];
}

/** One label for all selected flights, after a question that names their number. */
function OfSelection({ current, of, selection, columns, me, disabled }: OfSelectionProps) {
  const { set } = of;
  const { flightLabels } = useViewer();
  const { state } = useLabels();
  const attributes = useAttributes();
  const [question, setQuestion] = useState<{ column: LabelColumnInfo; value: LabelContent } | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const focusAfter = useFocusAfter();
  const names = columns.map(({ id }) => labelsName({ set, column: id })).join(' ');
  useEffect(() => {
    // For the question, which says how many of them have a label already.
    for (const name of names.split(' '))
      if (attributes.state(name).status === 'off') attributes.load(name).catch(() => undefined);
  }, [attributes, names]);
  if (selection.length > MOST_FLIGHTS)
    return (
      <p className="hint">
        At most {count(MOST_FLIGHTS)} flights get a label at once. These are {count(selection.length)}. Select
        fewer.
      </p>
    );
  const flights = plural(selection.length, 'flight');
  if (question) {
    const { column, value } = question;
    const close = () => {
      setQuestion(null);
      focusAfter(() => focusFirst(list.current?.children[columns.indexOf(column)]));
    };
    const table = attributes.state(labelsName({ set, column: column.id })).table;
    const has = table?.flightsWithRow();
    const labelled = has ? selection.filter((id) => has[current.flights.indexOf(id)] === 1).length : 0;
    return (
      <div
        className="label-question"
        role="group"
        aria-label={`Label ${flights}`}
        onKeyDown={(event) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          close();
        }}
      >
        <p>
          {value === null ? (
            <>
              Take back your labels in “{column.title}” for {flights}?
            </>
          ) : (
            <>
              Label {flights} in “{column.title}” as <b>{contentText(column, value)}</b>?
            </>
          )}
        </p>
        {labelled > 0 && value !== null && (
          <p className="hint">
            {count(labelled)} of these flights {labelled === 1 ? 'has' : 'have'} a label there already. If it
            is yours, the new one takes its place.
          </p>
        )}
        <div className="who-line">
          <button
            type="button"
            className="primary"
            autoFocus
            onClick={() => {
              flightLabels.give({
                ...of,
                column: column.id,
                flights: selection,
                about: flights,
                value,
                by: me,
              });
              close();
            }}
          >
            {value === null ? 'Take back' : `Label ${flights}`}
          </button>
          <button type="button" onClick={close}>
            Cancel
          </button>
        </div>
      </div>
    );
  }
  const isSame = (write: LabelWrite) =>
    isAbout(write, of) &&
    write.flights.length === selection.length &&
    write.flights.every((id, i) => id === selection[i]);
  return (
    <ul ref={list} className="label-columns">
      {columns.map((column) => {
        const write = state.writes.findLast((entry) => entry.column === column.id && isSame(entry)) ?? null;
        return (
          <li key={column.id}>
            <div className="label-head">
              <h4 title={column.title}>{column.title}</h4>
              <WriteState write={write} onAgain={(id) => flightLabels.again(id)} />
              {!disabled && (
                <button type="button" className="quiet" onClick={() => setQuestion({ column, value: null })}>
                  Clear<span className="visually-hidden"> {column.title}</span>
                </button>
              )}
            </div>
            <ValueControl
              {...{ column, disabled }}
              // What was given is shown until another selection.
              value={column.kind === 'choice' || column.kind === 'yesno' ? (write?.value ?? null) : null}
              button={`Give it to ${flights}`}
              onGive={(value) => setQuestion({ column, value })}
            />
          </li>
        );
      })}
    </ul>
  );
}
