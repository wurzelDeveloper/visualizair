import { useMemo } from 'react';
import { ownerOf, type OpenDataset } from '@visualizair/sdk';
import { columnLabel, columnUnit } from '../format';
import { useMoments, useSetting, useStateKey, useViewer } from '../hooks';
import { KeptFold } from '../ui/Fold';
import { AttributeFilter } from './AttributeFilter';
import { filterColumns, formOf } from './columnIndex';
import { Facet } from './Facet';
import { conditionText, setAttributes, setCondition } from './filterState';
import { type Choice, MoreColumns } from './MoreColumns';
import { RangeFields } from './RangeFields';
import { useAttributes } from './useAttributes';

/** So many columns whose values change during a flight are there from the start. */
const FIRST_OF_POINTS = 6;
/** With more columns of the source than this, their lists are closed at first, or nobody would find the end. */
const MOST_OPEN = 5;
/** Before the name of a column of the flights in the list of what somebody has chosen. */
const OF_FLIGHTS = 'flights.';

/** Filters by the columns of the recording: of its flights, and of the positions of each flight. */
export function ColumnFilters({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const { flights, detail } = current;
  const { categories, ranges, others, empty } = useMemo(
    () => filterColumns(flights, detail.extraFlightColumns),
    [flights, detail],
  );
  const filter = useStateKey('filter');
  const attributes = useAttributes();
  const isLimited = useMoments() !== null;
  const [chosen, setChosen] = useSetting<string[]>('filterColumns', []);

  const ofPoints = attributes.list.filter(({ name }) => ownerOf(name) === 'points');
  // The callsign is a filter of the flights already, and that it changes is rare.
  const first = ofPoints.filter(({ id }) => id !== 'callsign').slice(0, FIRST_OF_POINTS);
  const choices: Choice[] = [
    ...others.map((column) => ({ key: OF_FLIGHTS + column, title: columnLabel(column), changes: false })),
    ...ofPoints
      .filter((info) => !first.includes(info))
      .map(({ name, title }) => ({ key: name, title, changes: true })),
  ];
  // A filter that hides something is never out of sight.
  const isUsed = (key: string) =>
    key.startsWith(OF_FLIGHTS)
      ? Object.hasOwn(filter.columns, key.slice(OF_FLIGHTS.length))
      : Object.hasOwn(filter.attributes, key);
  const shown = new Set(choices.map(({ key }) => key).filter((key) => chosen.includes(key) || isUsed(key)));
  const toggle = (key: string) => {
    if (!shown.has(key)) return setChosen([...chosen, key]);
    // Columns that this recording does not have stay chosen for those that do.
    setChosen(chosen.filter((entry) => entry !== key));
    if (!isUsed(key)) return;
    if (key.startsWith(OF_FLIGHTS)) setCondition(viewer, key.slice(OF_FLIGHTS.length), null);
    else setAttributes(viewer, key, null);
  };
  const own = categories.filter((column) => detail.extraFlightColumns.includes(column));

  return (
    <>
      <header className="columns-head">
        <h3>Columns of the recording</h3>
        <MoreColumns choices={choices} shown={shown} empty={empty.map(columnLabel)} onToggle={toggle} />
      </header>
      {isLimited && (
        <p className="hint of-all-times">
          The numbers below count flights at any time, not only at the chosen times.
        </p>
      )}
      {others
        .filter((column) => shown.has(OF_FLIGHTS + column))
        .map((column) =>
          formOf(flights, column) === 'range' ? (
            <RangeFold key={column} current={current} column={column} />
          ) : (
            <Facet key={column} current={current} column={column} />
          ),
        )}
      {/* Closed they are one line each, and nothing is calculated before somebody opens one. */}
      {ofPoints
        .filter((info) => first.includes(info) || shown.has(info.name))
        .map((info) => (
          <AttributeFilter key={info.name} current={current} info={info} />
        ))}
      {categories.map((column) => (
        <Facet
          key={column}
          current={current}
          column={column}
          initially={own.length <= MOST_OPEN || !own.includes(column)}
        />
      ))}
      {ranges.length > 0 && (
        <KeptFold name="numbers" title="Numbers">
          <div className="number-ranges">
            {ranges.map((column) => (
              <ColumnRange key={column} current={current} column={column} />
            ))}
          </div>
        </KeptFold>
      )}
    </>
  );
}

interface ColumnProps {
  current: OpenDataset;
  column: string;
}

function RangeFold({ current, column }: ColumnProps) {
  const viewer = useViewer();
  const condition = useStateKey('filter').columns[column];
  const label = columnLabel(column);
  return (
    <KeptFold
      name={`column.${column}`}
      title={label}
      summary={condition && conditionText(column, condition, current.flights.kind(column))}
      action={
        condition && (
          <button type="button" className="quiet" onClick={() => setCondition(viewer, column, null)}>
            Clear<span className="visually-hidden"> {label}</span>
          </button>
        )
      }
    >
      <div className="number-ranges">
        <ColumnRange current={current} column={column} />
      </div>
    </KeptFold>
  );
}

function ColumnRange({ current, column }: ColumnProps) {
  const viewer = useViewer();
  return (
    <RangeFields
      {...columnUnit(column)}
      label={columnLabel(column)}
      kind={current.flights.kind(column)}
      condition={useStateKey('filter').columns[column]}
      day={current.detail.start}
      onChange={(condition) => setCondition(viewer, column, condition)}
    />
  );
}
