import { useEffect, useState } from 'react';
import {
  type AeroApi,
  type AirportPlace,
  type Airspace,
  chartNumber,
  type PointPlace,
} from '@visualizair/sdk';
import { plural } from '../format';
import { useViewer } from '../hooks';
import { PointSwatch } from './Points';
import { pointText, procedureText } from './procedures';
import { choose } from './ProcedureSection';
import { ProcedureSwatch } from './ProcedureSwatch';
import { Swatch } from './Swatch';
import { NOTHING_MARKED, setAero, showCard, useAero } from './useAero';
import { kindText } from './words';

const MOST = 6;

interface FindProps {
  /** There are airspaces, or procedures, to look for. */
  hasSets: boolean;
  hasProcedures: boolean;
  /** Points are on the map. */
  hasPoints: boolean;
}

/** Finds an airspace, an airport, a procedure or a point by its name, and goes there. */
export function Find({ hasSets, hasProcedures, hasPoints }: FindProps) {
  const viewer = useViewer();
  const aero = useAero();
  const [text, setText] = useState('');
  const wanted = text.trim();
  const airports = useAirports(aero, wanted);
  const { airspaces, more } = wanted.length < 2 ? { airspaces: [], more: 0 } : aero.find(wanted, MOST);
  const { procedures, more: moreProcedures } =
    wanted.length < 2 || !hasProcedures ? { procedures: [], more: 0 } : aero.findProcedures(wanted, MOST);
  const { points, more: morePoints } =
    wanted.length < 2 || !hasPoints ? { points: [], more: 0 } : aero.findPoints(wanted, MOST);
  const label = findLabel({ hasSets, hasProcedures, hasPoints });
  const goToAirspace = ({ ref }: Airspace) => {
    showCard(viewer, { ...NOTHING_MARKED, selected: ref, airspaces: true });
    aero.flyTo(ref);
  };
  const goToAirport = (code: string) => {
    setAero(viewer, { airports: true });
    aero.flyToAirport(code);
  };
  const goToPoint = (point: PointPlace) => {
    const { pointKinds } = viewer.store.get().aero;
    if (pointKinds && !pointKinds.includes(point.kind))
      setAero(viewer, { pointKinds: [...pointKinds, point.kind] });
    aero.flyToPoint(point);
  };
  return (
    <div className="find">
      <input
        type="search"
        aria-label={label}
        placeholder={label}
        spellCheck={false}
        autoComplete="off"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== 'Enter') return;
          if (airports[0]) goToAirport(airports[0].code);
          else if (airspaces[0]) goToAirspace(airspaces[0]);
          else if (procedures[0]) choose(viewer, procedures[0]);
          else if (points[0]) goToPoint(points[0]);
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
          {procedures.map((procedure) => (
            <li key={`${procedure.ref.set} ${procedure.ref.uid}`}>
              <button type="button" onClick={() => choose(viewer, procedure)}>
                <ProcedureSwatch kind={procedure.kind} />
                <span className="name">{procedure.name}</span>
                <span className="hint">{procedureText(procedure)}</span>
              </button>
            </li>
          ))}
          {moreProcedures > 0 && (
            <li className="hint nothing">
              and {plural(moreProcedures, 'more procedure')}. The list below has them all.
            </li>
          )}
          {points.map((point) => (
            <li key={`${point.set} ${point.uid}`}>
              <button type="button" onClick={() => goToPoint(point)}>
                <PointSwatch {...point} />
                <span className="name">{point.name}</span>
                <span className="hint">{pointText(point)}</span>
              </button>
            </li>
          ))}
          {morePoints > 0 && (
            <li className="hint nothing">
              and {plural(morePoints, 'more point')}. A longer name finds fewer.
            </li>
          )}
          {airports.length + airspaces.length + procedures.length + points.length === 0 && (
            <li className="hint nothing">
              {hasSets || hasProcedures || hasPoints
                ? 'Nothing with this name in the data that is shown.'
                : 'No airport with this name.'}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/** "Find an airspace, airport or procedure": what can be found with the data that is shown. */
function findLabel({ hasSets, hasProcedures, hasPoints }: FindProps): string {
  const things = [
    hasSets && 'an airspace',
    'airport',
    hasProcedures && 'procedure',
    hasPoints && 'point',
  ].filter(Boolean);
  const text = [things.slice(0, -1).join(', '), things.at(-1)].filter(Boolean).join(' or ');
  return `Find ${hasSets ? '' : 'an '}${text}`;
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
