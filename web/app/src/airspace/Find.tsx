import { useEffect, useState } from 'react';
import { type AeroApi, type AirportPlace, type Airspace, chartNumber } from '@visualizair/sdk';
import { plural } from '../format';
import { useViewer } from '../hooks';
import { Swatch } from './Swatch';
import { setAero, useAero } from './useAero';
import { kindText } from './words';

const MOST = 6;

/** Finds an airspace or an airport by its name, and goes there. */
export function Find({ hasSets }: { hasSets: boolean }) {
  const viewer = useViewer();
  const aero = useAero();
  const [text, setText] = useState('');
  const wanted = text.trim();
  const airports = useAirports(aero, wanted);
  const { airspaces, more } = wanted.length < 2 ? { airspaces: [], more: 0 } : aero.find(wanted, MOST);
  const goToAirspace = ({ ref }: Airspace) => {
    setAero(viewer, { selected: ref, airspaces: true });
    aero.flyTo(ref);
  };
  const goToAirport = (code: string) => {
    setAero(viewer, { airports: true });
    aero.flyToAirport(code);
  };
  return (
    <div className="find">
      <input
        type="search"
        aria-label={hasSets ? 'Find an airspace or airport' : 'Find an airport'}
        placeholder={hasSets ? 'Find an airspace or airport' : 'Find an airport'}
        spellCheck={false}
        autoComplete="off"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== 'Enter') return;
          if (airports[0]) goToAirport(airports[0].code);
          else if (airspaces[0]) goToAirspace(airspaces[0]);
        }}
      />
      {wanted.length >= 2 && (
        <ul className="found-places" aria-label="Found">
          {airports.map(({ code, name }) => (
            <li key={code}>
              <button type="button" onClick={() => goToAirport(code)}>
                <strong>{code}</strong>
                <span className="name">{name}</span>
                <span className="hint">Airport</span>
              </button>
            </li>
          ))}
          {airspaces.map((airspace) => (
            <li key={`${airspace.ref.set} ${airspace.ref.uid}`}>
              <button type="button" onClick={() => goToAirspace(airspace)}>
                <Swatch group={airspace.group} />
                <span className="name">
                  {airspace.name}
                  {/* A name like "Munsterlager" does not say that it is the area that was looked for. */}
                  {isNews(airspace) && (
                    <span className="designator"> {chartNumber(airspace.designator!)}</span>
                  )}
                </span>
                <span className="hint">{kindText(airspace)}</span>
              </button>
            </li>
          ))}
          {more > 0 && (
            <li className="hint nothing">and {plural(more, 'more airspace')}. A longer name finds fewer.</li>
          )}
          {airports.length + airspaces.length === 0 && (
            <li className="hint nothing">
              {hasSets ? 'Nothing with this name in the data that is shown.' : 'No airport with this name.'}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/** Whether the designator says more than the name already does. */
const isNews = ({ name, designator }: Airspace) =>
  designator !== null && !chartNumber(name).includes(chartNumber(designator));

/** The first search loads the list of airports, so this is not for a render. */
function useAirports(aero: AeroApi, wanted: string): AirportPlace[] {
  const [found, setFound] = useState<AirportPlace[]>([]);
  useEffect(() => {
    if (wanted.length < 2) return setFound([]);
    let isSearching = false;
    const search = () => {
      // Beginning to load is a change, too.
      if (isSearching) return;
      isSearching = true;
      setFound(aero.findAirports(wanted, MOST));
      isSearching = false;
    };
    search();
    return aero.onChange(search);
  }, [aero, wanted]);
  return found;
}
