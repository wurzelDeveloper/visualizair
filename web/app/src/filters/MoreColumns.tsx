import { useState } from 'react';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';

export interface Choice {
  key: string;
  title: string;
  /** Its value can change during a flight. */
  changes: boolean;
}

interface MoreColumnsProps {
  choices: readonly Choice[];
  shown: ReadonlySet<string>;
  /** Titles of columns without any value, which nobody can filter by. */
  empty: readonly string[];
  onToggle: (key: string) => void;
}

/** Chooses which further columns of the recording are filters. */
export function MoreColumns({ choices, shown, empty, onToggle }: MoreColumnsProps) {
  const [search, setSearch] = useState('');
  const wanted = search.trim().toLowerCase();
  const found = choices.filter(({ title }) => title.toLowerCase().includes(wanted));
  const groups = [
    { title: 'One value for each flight', of: found.filter(({ changes }) => !changes) },
    { title: 'Changing during a flight', of: found.filter(({ changes }) => changes) },
  ].filter(({ of }) => of.length > 0);
  return (
    <Popover
      button={
        <>
          <Icon name="plus" />
          More columns
        </>
      }
      buttonClass="quiet"
      label="More columns"
      title="Filter by other columns of this recording"
      align="end"
      side="roomier"
      className="column-choice more-columns"
    >
      {() => (
        <>
          <h3>Filter by more columns</h3>
          <input
            type="search"
            className="facet-search"
            aria-label="Search the columns"
            placeholder={`Search ${choices.length} columns`}
            spellCheck={false}
            autoComplete="off"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          {groups.map(({ title, of }) => (
            <div key={title} role="group" aria-label={title}>
              <h4>{title}</h4>
              <ul>
                {of.map((choice) => (
                  <li key={choice.key}>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={shown.has(choice.key)}
                        onChange={() => onToggle(choice.key)}
                      />
                      <span className="name" title={choice.title}>
                        {choice.title}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {found.length === 0 && <p className="hint">No column has this text in its name.</p>}
          {empty.length > 0 && (
            <p className="hint">Without any value in this recording: {empty.join(', ')}.</p>
          )}
        </>
      )}
    </Popover>
  );
}
