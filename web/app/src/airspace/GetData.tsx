import { useMemo, useState } from 'react';
import type { AeroAnswer } from '@visualizair/sdk';
import { count } from '../format';
import { useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Work } from './AirspacePanel';
import { dateText } from './sets';
import { setAero } from './useAero';
import type { AeroWork } from './useAeroWork';

interface GetDataProps {
  answer: AeroAnswer;
  work: AeroWork;
  onAddFile: (() => void) | null;
  /** Null if this is all there is, because nothing is stored yet. */
  onBack: (() => void) | null;
}

/** Tick countries and download them. */
export function GetData({ answer, work, onAddFile, onBack }: GetDataProps) {
  const viewer = useViewer();
  const [sourceId, setSource] = useState(answer.sources[0]?.id ?? '');
  const [chosen, setChosen] = useState<readonly string[]>([]);
  const [search, setSearch] = useState('');
  const source = answer.sources.find(({ id }) => id === sourceId) ?? answer.sources[0];
  const stored = useMemo(() => {
    const dates = new Map<string, string>();
    // The newest comes first in the answer.
    for (const set of answer.sets)
      if (set.source === source?.id && set.country && !dates.has(set.country))
        dates.set(set.country, set.retrieved);
    return dates;
  }, [answer, source]);
  const wanted = search.trim().toLowerCase();
  const countries = source?.countries ?? [];
  const matching = countries.filter(
    ({ code, name }) => name.toLowerCase().includes(wanted) || code.toLowerCase() === wanted,
  );
  // What was ticked stays in sight while somebody searches for the next one.
  const listed = [...countries.filter(({ code }) => chosen.includes(code) && wanted !== ''), ...matching];
  const toggle = (code: string) =>
    setChosen(chosen.includes(code) ? chosen.filter((entry) => entry !== code) : [...chosen, code]);
  const nameOf = (code: string) => countries.find((country) => country.code === code)?.name ?? code;
  const start = () => {
    // An older one is on the map meanwhile. The new one takes its place by itself.
    const { sets } = viewer.store.get().aero;
    const older = chosen.flatMap((code) => {
      const ofCountry = answer.sets.filter((set) => set.source === source!.id && set.country === code);
      return ofCountry.some(({ id }) => sets.includes(id)) ? [] : ofCountry.slice(0, 1);
    });
    setAero(viewer, { sets: [...sets, ...older.map(({ id }) => id)], airspaces: true });
    work.fetch(source!.id, [...chosen]);
    setChosen([]);
    setSearch('');
    onBack?.();
  };
  return (
    <section className="section get-data" aria-label="Get airspaces">
      <header className="form-head">
        {onBack && <IconButton icon="left" label="Back to the data on this computer" onClick={onBack} />}
        <h3>Get airspaces</h3>
      </header>
      <Work work={work} />
      {!answer.online ? (
        <p>
          The server was started with <code>--offline</code>, so nothing can be downloaded.
          {onAddFile && ' Files on this computer can still be added.'}
        </p>
      ) : source ? (
        <>
          {answer.sources.length > 1 && (
            <label className="source-choice">
              <span>Source</span>
              <select
                value={source.id}
                onChange={(event) => {
                  setSource(event.target.value);
                  setChosen([]);
                }}
              >
                {answer.sources.map(({ id, title }) => (
                  <option key={id} value={id}>
                    {title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <input
            type="search"
            className="country-search"
            aria-label="Search countries"
            placeholder={`Search ${count(countries.length)} countries`}
            spellCheck={false}
            autoComplete="off"
            autoFocus={onBack !== null}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => {
              const first = matching[0];
              if (event.key !== 'Enter' || wanted === '' || !first) return;
              if (!chosen.includes(first.code)) toggle(first.code);
              setSearch('');
            }}
          />
          <ul className="countries scroll" aria-label="Countries">
            {[...new Set(listed)].map(({ code, name }) => (
              <li key={code}>
                <label>
                  <input type="checkbox" checked={chosen.includes(code)} onChange={() => toggle(code)} />
                  <span className="name">{name}</span>
                  {stored.has(code) && <span className="hint">{dateText(stored.get(code)!)}</span>}
                </label>
              </li>
            ))}
            {matching.length === 0 && (
              <li className="hint">
                {source.title} has {listed.length > 0 ? 'no other' : 'no'} country with this name.
              </li>
            )}
          </ul>
          <p className="hint">
            From{' '}
            <a href={source.url} target="_blank" rel="noreferrer">
              {source.title}
            </a>
            . {source.licence}. {source.note}
          </p>
          <div className="set-actions at-bottom">
            <button
              type="button"
              className="primary"
              disabled={chosen.length === 0 || work.job !== null}
              onClick={start}
            >
              <Icon name="download" />
              {chosen.length === 0
                ? 'Download'
                : chosen.length === 1
                  ? `Download ${nameOf(chosen[0]!)}`
                  : `Download ${chosen.length} countries`}
            </button>
          </div>
        </>
      ) : (
        <p className="hint">There is no source to download from.</p>
      )}
      {onAddFile && onBack === null && (
        <p className="own-file">
          Or use your own AIXM 5.1 or GeoJSON file with airspaces, procedures or routes:{' '}
          <button type="button" className="quiet" onClick={() => onAddFile()}>
            Add a file…
          </button>
        </p>
      )}
    </section>
  );
}
