import type { ReactNode } from 'react';
import { count } from '../format';

interface ValueLineProps {
  name: ReactNode;
  ticked: boolean;
  onToggle: () => void;
  /** Flights: with all filters, and with this one as the only filter; the longest line has `most` of them. */
  amount: number;
  total: number;
  most: number;
  /** It cannot be ticked together with the others: it takes their place, and they take its. */
  isInstead?: boolean;
}

/** One of these alone, and nothing beside it. Once more takes it back. */
export const Instead = ({ checked, onToggle }: { checked: boolean; onToggle: () => void }) => (
  <input type="radio" checked={checked} readOnly onClick={onToggle} />
);

/** One line to tick, with the number of flights that it leaves. */
export const ValueLine = ({
  name,
  ticked,
  onToggle,
  amount,
  total,
  most,
  isInstead = false,
}: ValueLineProps) => (
  <li>
    <label className={amount === 0 ? 'none' : undefined}>
      {isInstead ? (
        <Instead checked={ticked} onToggle={onToggle} />
      ) : (
        <input type="checkbox" checked={ticked} onChange={onToggle} />
      )}
      <span className="name">{name}</span>
      <span className="count">{count(amount)}</span>
      <span className="share" aria-hidden="true">
        <span style={{ transform: `scaleX(${total / most})` }} />
        <span style={{ transform: `scaleX(${amount / most})` }} />
      </span>
    </label>
  </li>
);

/** The filter by a text that many values have in common. */
export interface Match {
  /** What the filter asks for now; null: nothing. */
  word: string | null;
  /** How many flights would be left by a word. */
  amount: (word: string) => number;
  set: (word: string | null) => void;
}

/** All values with a text, in the place of single ones. While it is ticked, it follows what is typed. */
export function MatchLine({ match, word, values }: { match: Match; word: string; values: number }) {
  const isOn = match.word === word;
  if (values === 0 && !isOn) return null;
  const all = values === 0 ? 'No value' : values === 1 ? 'The one value' : `All ${count(values)} values`;
  return (
    <>
      <li className="match">
        <label className={values === 0 ? 'none' : undefined}>
          <Instead checked={isOn} onToggle={() => match.set(isOn ? null : word)} />
          <span className="name">
            {all} {word.includes('*') ? 'like' : 'with'} “{word}”
          </span>
          <span className="count">{count(match.amount(word))}</span>
        </label>
      </li>
      <li className="hint instead">Or instead, only what you tick here:</li>
    </>
  );
}
