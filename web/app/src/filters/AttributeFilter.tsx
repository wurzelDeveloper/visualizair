import { useMemo } from 'react';
import {
  ownerOf,
  type AttributeColumn,
  type AttributeTable,
  type ListedAttributes,
  type Moments,
  type OpenDataset,
} from '@visualizair/sdk';
import { Failure } from '../analyses/ResultCard';
import { count, plural, type Value } from '../format';
import { useKept, useMoments, useStateKey, useViewer } from '../hooks';
import { Fold } from '../ui/Fold';
import { MOST_NUMBERS, MOST_VALUES, toggleValue } from './columnIndex';
import {
  attributeColumns,
  attributesText,
  passingWithoutAttributes,
  setAttribute,
  setAttributes,
} from './filterState';
import { RangeFields } from './RangeFields';
import { useAttributes } from './useAttributes';
import { Instead, type Match } from './ValueLine';
import { ValueList, ValueSearch } from './ValueList';
import { valueText } from './values';

/**
 * Filters by what a plugin says about each flight, for example the runway it used, or by what changes during a flight, such
 * as the squawk. Nothing is calculated before somebody opens this.
 */
export function AttributeFilter({ current, info }: { current: OpenDataset; info: ListedAttributes }) {
  const viewer = useViewer();
  const attributes = useAttributes();
  const { name, title, description } = info;
  const conditions = useStateKey('filter').attributes[name];
  // Not remembered longer than the page: opening it can start a long calculation.
  const [open, setOpen] = useKept(`attributes ${current.detail.id} ${name}`, false);
  const { status, progress, text, error, table } = attributes.state(name);
  const load = () => void attributes.load(name).catch(() => undefined);
  return (
    <Fold
      title={title}
      open={open}
      onOpen={(next) => {
        setOpen(next);
        if (next && status === 'off') load();
      }}
      summary={conditions ? attributesText(name, conditions, attributes) : description || undefined}
      action={
        conditions && (
          <button type="button" className="quiet" onClick={() => setAttributes(viewer, name, null)}>
            Clear<span className="visually-hidden"> {title}</span>
          </button>
        )
      }
    >
      {description && <p className="hint">{description}</p>}
      {status === 'loading' && (
        <div className="job" role="status">
          <progress max={1} value={progress > 0 ? progress : undefined} aria-label={`Progress of ${title}`} />
          <span className="hint">{text || 'Calculating…'}</span>
          <button type="button" onClick={() => attributes.cancel(name)}>
            Cancel
          </button>
        </div>
      )}
      {status === 'off' && (
        <button type="button" onClick={load}>
          Calculate
        </button>
      )}
      {status === 'failed' && error && <Failure error={error} hasResult={false} onAgain={load} />}
      {table && <Columns current={current} info={info} table={table} />}
    </Fold>
  );
}

interface ColumnsProps {
  current: OpenDataset;
  info: ListedAttributes;
  table: AttributeTable;
}

function Columns({ current, info: { name, title }, table }: ColumnsProps) {
  const viewer = useViewer();
  const filter = useStateKey('filter');
  const altitude = useStateKey('altitude');
  const conditions = filter.attributes[name];
  const passing = useMemo(
    () => passingWithoutAttributes(current, filter, altitude, viewer, name),
    [current, filter, altitude, viewer, name],
  );
  const limits = useMoments();
  const moments = table.hasMoments ? limits : null;
  const without = useMemo(() => {
    const has = table.flightsWithRow(moments);
    return passing.reduce((sum, passes, i) => sum + (passes === 1 && has[i] === 0 ? 1 : 0), 0);
  }, [table, passing, moments]);
  const none = conditions !== undefined && 'none' in conditions;
  if (table.rows === 0)
    return (
      <>
        <p className="hint">Nothing of this kind was found in this recording.</p>
        <Notes current={current} table={table} />
      </>
    );
  const columns = table.columns.filter(({ hidden, kind }) => !hidden && kind !== 'list');
  // A whole number of the positions can be a kind of something, such as a sector.
  const isKind = (column: string) =>
    ownerOf(name) === 'points' && column === 'value' && table.coded(column).values.length <= MOST_NUMBERS;
  const isRange = ({ kind, name: column }: AttributeColumn) =>
    kind === 'time' || (kind === 'number' && !isKind(column));
  const ranges = columns.filter(isRange);
  return (
    <>
      {moments && <p className="hint at-times">Only events at the chosen times count.</p>}
      {columns
        .filter((column) => !isRange(column))
        .map((column) => (
          <Values key={column.name} {...{ name, title, table, column, passing, moments }} />
        ))}
      {ranges.length > 0 && (
        <div className="number-ranges">
          {ranges.map(({ name: column, title: label, unit, kind }) => (
            <RangeFields
              key={column}
              label={label}
              unit={unit}
              kind={kind === 'time' ? 'time' : null}
              condition={attributeColumns(filter, name)[column]}
              day={current.detail.start}
              onChange={(condition) => setAttribute(viewer, name, column, condition)}
            />
          ))}
        </div>
      )}
      <ul className="facet without-any">
        <li className="hint instead">Or instead:</li>
        <li>
          <label className={without === 0 ? 'none' : undefined}>
            <Instead
              checked={none}
              onToggle={() => setAttributes(viewer, name, none ? null : { none: true })}
            />
            <span className="name">Flights without any</span>
            <span className="count">{count(without)}</span>
          </label>
        </li>
      </ul>
      <Notes current={current} table={table} />
    </>
  );
}

interface ValuesProps {
  name: string;
  /** Of the table: it is not said again above its only column of values. */
  title: string;
  table: AttributeTable;
  column: AttributeColumn;
  passing: Uint8Array;
  moments: Moments | null;
}

/** The values of one column. With "EDDH" as airport, only its runways are offered. */
export function Values({ name, title, table, column, passing, moments }: ValuesProps) {
  const viewer = useViewer();
  const filter = useStateKey('filter');
  const own = attributeColumns(filter, name);
  const condition = own[column.name];
  const ticked = condition && 'in' in condition ? condition.in : [];
  const neighbours = useMemo(() => {
    const { [column.name]: _own, ...rest } = own;
    return rest;
    // `own` is new for flights without any, and otherwise part of the filter.
  }, [filter, name, column.name]);
  const all: readonly Value[] = table.coded(column.name).values;
  const isLong = all.length > MOST_VALUES;
  // At any time, so that the lines stay where they are while somebody moves the time window.
  const possible = useMemo(
    () => table.counts(column.name, neighbours, null),
    [table, column.name, neighbours],
  );
  const { values, totals, counts } = useMemo(() => {
    const now = table.counts(column.name, neighbours, passing, moments);
    if (isLong) return { values: all, totals: possible, counts: now };
    const offered = [...all.keys()].filter((code) => possible[code]! > 0 || ticked.includes(all[code]!));
    return {
      values: offered.map((code) => all[code]!),
      totals: offered.map((code) => possible[code]!),
      counts: offered.map((code) => now[code]!),
    };
  }, [table, column.name, neighbours, possible, passing, moments, condition]);
  const match: Match = {
    word: condition && 'match' in condition ? condition.match : null,
    amount: (word) => {
      const has = table.flightsWithRow(moments, { ...neighbours, [column.name]: { match: word } });
      return passing.reduce((sum, passes, i) => sum + (passes === 1 && has[i] === 1 ? 1 : 0), 0);
    },
    set: (word) => setAttribute(viewer, name, column.name, word === null ? null : { match: word }),
  };
  const List = isLong ? ValueSearch : ValueList;
  return (
    <div className="attribute" role="group" aria-label={column.title}>
      {column.title !== title && <h4>{column.title}</h4>}
      <List
        label={column.title}
        values={values}
        totals={totals}
        counts={counts}
        ticked={ticked}
        text={(value) => valueText(column, value)}
        onToggle={(value) => setAttribute(viewer, name, column.name, toggleValue(condition, value))}
        match={column.kind === 'text' && !column.values ? match : undefined}
      />
    </div>
  );
}

/** What the author says about it, for example how many landings have no runway. */
function Notes({ current, table: { notes, rows } }: { current: OpenDataset; table: AttributeTable }) {
  return (
    <details className="attribute-notes" open={rows === 0}>
      <summary>About these numbers</summary>
      <p className="hint">
        {plural(rows, 'entry', 'entries')} for {plural(current.flights.length, 'flight')} of the whole
        recording. All that is ticked has to be true of the same entry.
      </p>
      {notes.map((note) => (
        <p key={note} className="hint">
          {note}
        </p>
      ))}
    </details>
  );
}
