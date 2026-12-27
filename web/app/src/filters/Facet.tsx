import { useMemo, useState } from 'react';
import type { Airborne, OpenDataset } from '@visualizair/sdk';
import { categoryLabel, columnLabel, count, FT, LOW_FT, plural, type Value } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { Section } from '../ui/controls';
import { columnIndex, countValues, endsLow, toggleValue } from './columnIndex';
import { passingWithout, setCondition } from './filterState';

const SHORT = 6;
const LONG = 200;

/** The values of one column to tick, with the number of flights each would leave. */
export function Facet({ current, column }: { current: OpenDataset; column: string }) {
  const viewer = useViewer();
  const filter = useStateKey('filter');
  const altitude = useStateKey('altitude');
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const index = columnIndex(current.flights, column)!;
  const totals = useMemo(() => countValues(index, null), [index]);
  const passing = useMemo(
    () => passingWithout(current, filter, altitude, column),
    [current, filter, altitude, column],
  );
  const counts = useMemo(() => countValues(index, passing), [index, passing]);
  const text = (code: number) => categoryLabel(column, index.values[code]!, current.flights.kind(column));
  const condition = filter.columns[column];
  const ticked = condition && 'in' in condition ? condition.in : [];

  // Sorted by the total, so that the lines keep their place while a filter changes the numbers.
  const sorted = useMemo(
    () => [...index.values.keys()].sort((a, b) => totals[b]! - totals[a]!),
    [index, totals],
  );
  const wanted = search.trim().toLowerCase();
  const matching = wanted ? sorted.filter((code) => text(code).toLowerCase().includes(wanted)) : sorted;
  const many = sorted.length > SHORT + 1;
  const shown = many && !open ? matching.slice(0, SHORT) : matching.slice(0, LONG);
  // A ticked value must never be out of sight.
  const hidden =
    many && !open ? sorted.slice(SHORT).filter((code) => ticked.includes(index.values[code]!)) : [];
  const most = Math.max(1, ...[...shown, ...hidden].map((code) => totals[code]!));
  const label = columnLabel(column);

  const line = (code: number) => {
    const value: Value = index.values[code]!;
    const amount = counts[code]!;
    return (
      <li key={code}>
        <label className={amount === 0 ? 'none' : undefined}>
          <input
            type="checkbox"
            checked={ticked.includes(value)}
            onChange={() => setCondition(viewer, column, toggleValue(condition, value))}
          />
          <span className="name">{text(code)}</span>
          <span className="count">{count(amount)}</span>
          <span className="share" aria-hidden="true">
            <span style={{ transform: `scaleX(${totals[code]! / most})` }} />
            <span style={{ transform: `scaleX(${amount / most})` }} />
          </span>
        </label>
      </li>
    );
  };

  return (
    <Section
      title={label}
      action={
        ticked.length > 0 && (
          <button type="button" className="quiet" onClick={() => setCondition(viewer, column, null)}>
            Clear<span className="visually-hidden"> {label}</span>
          </button>
        )
      }
    >
      {open && sorted.length > 12 && (
        <input
          type="search"
          className="facet-search"
          aria-label={`Search in ${label}`}
          placeholder={`Search ${count(sorted.length)} values`}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      )}
      <ul className="facet">
        {hidden.map(line)}
        {shown.map(line)}
      </ul>
      {column === 'end_reason' && current.airborne && (
        <EndsLow airborne={current.airborne} reasons={current.flights.column(column)!} passing={passing} />
      )}
      {open && matching.length > LONG && (
        <p className="hint">{count(matching.length - LONG)} more. Search to find them.</p>
      )}
      {open && matching.length === 0 && <p className="hint">No value contains this text.</p>}
      {many && (
        <button
          type="button"
          className="quiet more"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
            setSearch('');
          }}
        >
          {open ? 'Show fewer' : `Show all ${count(sorted.length)}`}
        </button>
      )}
    </Section>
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
