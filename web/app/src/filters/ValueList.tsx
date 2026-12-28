import { useState } from 'react';
import { count, type Value } from '../format';

const SHORT = 6;
const LONG = 200;

interface ValueListProps {
  /** What the values are, for the field to search in them. */
  label: string;
  values: readonly Value[];
  /** By position in `values`: with this filter as the only one, and with all others. */
  totals: ArrayLike<number>;
  counts: ArrayLike<number>;
  ticked: readonly Value[];
  text: (value: Value) => string;
  onToggle: (value: Value) => void;
}

/** Values to tick, with the number of flights that each would leave. */
export function ValueList({ label, values, totals, counts, ticked, text, onToggle }: ValueListProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  // Sorted by the total, so that the lines keep their place while a filter changes the numbers.
  const sorted = [...values.keys()].sort((a, b) => totals[b]! - totals[a]!);
  const nameOf = (code: number) => text(values[code]!);
  const wanted = search.trim().toLowerCase();
  const matching = wanted ? sorted.filter((code) => nameOf(code).toLowerCase().includes(wanted)) : sorted;
  const many = sorted.length > SHORT + 1;
  const shown = many && !open ? matching.slice(0, SHORT) : matching.slice(0, LONG);
  // A ticked value must never be out of sight.
  const hidden = many && !open ? sorted.slice(SHORT).filter((code) => ticked.includes(values[code]!)) : [];
  const most = Math.max(1, ...[...shown, ...hidden].map((code) => totals[code]!));

  const line = (code: number) => {
    const value = values[code]!;
    const amount = counts[code]!;
    return (
      <li key={code}>
        <label className={amount === 0 ? 'none' : undefined}>
          <input type="checkbox" checked={ticked.includes(value)} onChange={() => onToggle(value)} />
          <span className="name">{nameOf(code)}</span>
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
    <>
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
    </>
  );
}
