import { useMemo, useState } from 'react';
import { matchingValues } from '@visualizair/sdk';
import { count, type Value } from '../format';
import { useSearch } from './useSearch';
import { type Match, MatchLine, ValueLine } from './ValueLine';

const SHORT = 6;
const LONG = 200;
/** Of a column with very many values. */
const FEW = 50;

export interface ValueListProps {
  /** What the values are, for the field to search in them. */
  label: string;
  values: readonly Value[];
  /** By position in `values`: with this filter as the only one, and with all others. */
  totals: ArrayLike<number>;
  counts: ArrayLike<number>;
  ticked: readonly Value[];
  text: (value: Value) => string;
  onToggle: (value: Value) => void;
  /** Only where the values are shown as they are: then the filter can ask for all with a text. */
  match?: Match;
}

/** Values to tick, with the number of flights that each would leave. */
export function ValueList(props: ValueListProps) {
  const { label, values, totals, counts, ticked, text, onToggle, match } = props;
  const [open, setOpen] = useState(false);
  const [search, word, setSearch] = useSearch(match);
  // Sorted by the total, so that the lines keep their place while a filter changes the numbers.
  const sorted = byTotal(values, totals);
  const names = useMemo(() => values.map(text), [values]);
  const many = sorted.length > SHORT + 1;
  const isSearched = word !== '' && (open || match?.word != null);
  const isFound = isSearched ? matchingValues(names, word) : null;
  const matching = isFound ? sorted.filter((code) => isFound[code] === 1) : sorted;
  const shown = many && !open ? matching.slice(0, SHORT) : matching.slice(0, LONG);
  const hidden = ticked.length > 0 ? sorted.filter((code) => isTicked(code) && !shown.includes(code)) : [];
  function isTicked(code: number) {
    return ticked.includes(values[code]!);
  }

  return (
    <>
      {open && sorted.length > 12 && (
        <SearchField label={label} values={sorted.length} text={search} onChange={setSearch} />
      )}
      <Lines {...{ values, totals, counts, ticked, onToggle }} names={names} codes={[...hidden, ...shown]}>
        {match && isSearched && (
          <MatchLine match={match} word={word} values={sum(matchingValues(values, word))} />
        )}
      </Lines>
      {open && matching.length > LONG && (
        <p className="hint">{count(matching.length - LONG)} more. Search to find them.</p>
      )}
      {isSearched && matching.length === 0 && <p className="hint">No value matches this text.</p>}
      {many && (
        <button
          type="button"
          className="quiet more"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
            // A text that the filter asks for stays.
            if (match?.word == null) setSearch('');
          }}
        >
          {open ? 'Show fewer' : `Show all ${count(sorted.length)}`}
        </button>
      )}
    </>
  );
}

/**
 * The same for very many different values, such as callsigns: a field to find some of them. They are sorted once and not at
 * each drawing, and never more than 50 are shown.
 */
export function ValueSearch(props: ValueListProps) {
  const { label, values, totals, counts, ticked, text, onToggle, match } = props;
  const [search, word, setSearch] = useSearch(match);
  const names = useMemo(() => values.map(text), [values]);
  const sorted = useMemo(() => byTotal(values, totals).filter((code) => totals[code]! > 0), [values, totals]);
  const { codes, found } = useMemo(() => {
    if (word === '') return { codes: sorted.slice(0, SHORT), found: sorted.length };
    // Without other names it is the question of the filter, whose answer is kept.
    const isFound = matchingValues(match ? values : names, word);
    const codes = sorted.filter((code) => isFound[code] === 1);
    return { codes: codes.slice(0, FEW), found: codes.length };
  }, [sorted, values, names, word]);
  // A ticked value must never be out of sight.
  const chosen = useMemo(
    () => (ticked.length === 0 ? [] : [...values.keys()].filter((code) => ticked.includes(values[code]!))),
    [values, ticked],
  );
  return (
    <>
      <SearchField label={label} values={values.length} text={search} onChange={setSearch} />
      <Lines
        {...{ values, totals, counts, ticked, onToggle, names }}
        codes={[...chosen, ...codes.filter((code) => !chosen.includes(code))]}
      >
        {match && word !== '' && <MatchLine match={match} word={word} values={found} />}
      </Lines>
      <p className="hint" role="status">
        {word === ''
          ? `The ${SHORT} most frequent of ${count(found)} values. Type to find others; * stands for any text.`
          : found === 0
            ? 'No value matches this text.'
            : found > FEW && `${count(found)} values match this text. The ${FEW} most frequent are shown.`}
      </p>
    </>
  );
}

function SearchField(props: {
  label: string;
  values: number;
  text: string;
  onChange: (text: string) => void;
}) {
  const { label, values, text, onChange } = props;
  return (
    <input
      type="search"
      className="facet-search"
      aria-label={`Search in ${label}`}
      placeholder={`Search ${count(values)} values`}
      title="* stands for any text: DLH*"
      spellCheck={false}
      autoComplete="off"
      maxLength={300}
      value={text}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

interface LinesProps extends Pick<ValueListProps, 'values' | 'totals' | 'counts' | 'ticked' | 'onToggle'> {
  names: readonly string[];
  /** Positions in `values`, in the order in which they are shown. */
  codes: readonly number[];
  children?: React.ReactNode;
}

function Lines({ values, totals, counts, ticked, onToggle, names, codes, children }: LinesProps) {
  const most = codes.reduce((most, code) => Math.max(most, totals[code]!), 1);
  return (
    <ul className="facet">
      {children}
      {codes.map((code) => (
        <ValueLine
          key={code}
          name={names[code]!}
          ticked={ticked.includes(values[code]!)}
          onToggle={() => onToggle(values[code]!)}
          amount={counts[code]!}
          total={totals[code]!}
          most={most}
        />
      ))}
    </ul>
  );
}

const byTotal = (values: readonly Value[], totals: ArrayLike<number>): number[] =>
  [...values.keys()].sort((a, b) => totals[b]! - totals[a]!);

const sum = (flags: Uint8Array): number => flags.reduce((sum, flag) => sum + flag, 0);
