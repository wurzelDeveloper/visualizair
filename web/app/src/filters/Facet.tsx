import { useMemo } from 'react';
import { matchingValues, type Airborne, type OpenDataset } from '@visualizair/sdk';
import { categoryLabel, columnLabel, count, FT, hasWords, LOW_FT, plural, type Value } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { KeptFold } from '../ui/Fold';
import { columnIndex, countValues, endsLow, MOST_VALUES, toggleValue } from './columnIndex';
import { conditionText, passingWithout, setCondition } from './filterState';
import type { Match } from './ValueLine';
import { ValueList, ValueSearch } from './ValueList';

interface FacetProps {
  current: OpenDataset;
  column: string;
  /** Open as long as nobody has opened or closed it. */
  initially?: boolean;
}

/** The values of one column to tick, with the number of flights each would leave. */
export function Facet({ current, column, initially = true }: FacetProps) {
  const viewer = useViewer();
  const filter = useStateKey('filter');
  const altitude = useStateKey('altitude');
  const index = columnIndex(current.flights, column)!;
  const totals = useMemo(() => countValues(index, null), [index]);
  const passing = useMemo(
    () => passingWithout(current, filter, altitude, viewer, column),
    [current, filter, altitude, viewer, column],
  );
  const counts = useMemo(() => countValues(index, passing), [index, passing]);
  const condition = filter.columns[column];
  const kind = current.flights.kind(column);
  const label = columnLabel(column);
  const Values = index.values.length > MOST_VALUES ? ValueSearch : ValueList;
  // The words of the page and the numbers are not what the filter would search in.
  const isPlain = !hasWords(column) && index.values.some((value) => typeof value === 'string');
  const match: Match = {
    word: condition && 'match' in condition ? condition.match : null,
    amount: (word) => {
      const found = matchingValues(index.values, word);
      return counts.reduce((sum, amount, code) => sum + (found[code] === 1 ? amount : 0), 0);
    },
    set: (word) => setCondition(viewer, column, word === null ? null : { match: word }),
  };
  return (
    <KeptFold
      name={`column.${column}`}
      title={label}
      initially={initially}
      summary={condition && conditionText(column, condition, kind)}
      action={
        condition && (
          <button type="button" className="quiet" onClick={() => setCondition(viewer, column, null)}>
            Clear<span className="visually-hidden"> {label}</span>
          </button>
        )
      }
    >
      <Values
        label={label}
        values={index.values}
        totals={totals}
        counts={counts}
        ticked={condition && 'in' in condition ? condition.in : []}
        text={(value) => categoryLabel(column, value, kind)}
        onToggle={(value) => setCondition(viewer, column, toggleValue(condition, value))}
        match={isPlain ? match : undefined}
      />
      {column === 'end_reason' && current.airborne && (
        <EndsLow airborne={current.airborne} reasons={current.flights.column(column)!} passing={passing} />
      )}
    </KeptFold>
  );
}

/** Most landings end like this: the aircraft sinks below the horizon of the receivers before it touches down. */
function EndsLow(props: { airborne: Airborne; reasons: ArrayLike<Value>; passing: Uint8Array }) {
  const { airborne, reasons, passing } = props;
  const low = useMemo(() => endsLow(airborne, reasons, passing, LOW_FT * FT), [airborne, reasons, passing]);
  if (low === 0) return null;
  return (
    <p className="hint">
      {plural(low, 'flight')} last received in the air {low === 1 ? 'was' : 'were'} below {count(LOW_FT)} ft
      then, and may have landed unseen.
    </p>
  );
}
