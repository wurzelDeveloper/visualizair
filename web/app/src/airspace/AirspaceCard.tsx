import { useEffect, useMemo, useRef, useState } from 'react';
import type { Airspace, AirspaceRef, AirspaceVolume, LimitBasis } from '@visualizair/sdk';
import { setFilter } from '../filters/filterState';
import { plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { limitsOf, openLimits, sameRef } from './limits';
import { dateOf, dateText, titleWithSource } from './sets';
import { setAero, useAero } from './useAero';
import { fullName, kindText } from './words';

export interface Place {
  longitude: number;
  latitude: number;
}

interface AirspaceCardProps {
  /** Where the map was clicked; null shows only the one that is marked. */
  place: Place | null;
  onClose: () => void;
}

/** All airspaces at a place, one above the other as they lie in the air. */
export function AirspaceCard({ place, onClose }: AirspaceCardProps) {
  const viewer = useViewer();
  const aero = useAero();
  const { selected } = useStateKey('aero');
  const alone = useAirspace(place ? null : selected);
  const list = place ? aero.at(place.longitude, place.latitude) : alone ? [alone] : [];
  // The pointer may have left with the card.
  useEffect(() => () => aero.highlight(null), [aero]);
  const cameFrom = useRef<Element | null>(null);
  if (list.length === 0) return null;
  // Whoever came with the keyboard is again where he was, or on the map.
  const close = () => {
    const back = cameFrom.current?.isConnected
      ? cameFrom.current
      : document.querySelector('.maplibregl-canvas');
    (back as HTMLElement | null)?.focus();
    onClose();
  };
  return (
    <aside
      className="airspace-card"
      aria-label="Airspaces here"
      onFocus={({ currentTarget, relatedTarget }) => {
        if (!currentTarget.contains(relatedTarget)) cameFrom.current = relatedTarget;
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        close();
      }}
    >
      <header>
        <h2>{place ? `${plural(list.length, 'airspace')} here` : 'Airspace'}</h2>
        {place && <span className="hint">{placeText(place)}</span>}
        <IconButton icon="close" label="Close the airspaces" onClick={close} />
      </header>
      <ul className="scroll">
        {list.map((airspace) => {
          const { ref } = airspace;
          const isOpen = sameRef(ref, selected);
          return (
            <li key={`${ref.set} ${ref.uid}`} style={{ borderColor: colourOf(viewer, airspace) }}>
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => setAero(viewer, { selected: isOpen && place ? null : ref })}
                onPointerEnter={() => aero.highlight(ref)}
                onPointerLeave={() => aero.highlight(null)}
                onFocus={() => aero.highlight(ref)}
                onBlur={() => aero.highlight(null)}
              >
                <Limits volumes={airspace.volumes} />
                <span className="names">
                  <strong>{airspace.name}</strong>
                  <span className="hint">{kindText(airspace)}</span>
                </span>
              </button>
              {isOpen && <About airspace={airspace} />}
            </li>
          );
        })}
      </ul>
    </aside>
  );
}

const colourOf = ({ style, mode }: ReturnType<typeof useViewer>, { group }: Airspace) =>
  style?.[mode].airspaces.groups[group];

/** Written as on aeronautical charts: the upper limit above the lower one. */
function Limits({ volumes }: { volumes: AirspaceVolume[] }) {
  const { lower, upper } = limitsOf(volumes);
  return (
    <span className="limits">
      <span>{upper}</span>
      <span className="visually-hidden"> down to </span>
      <span>{lower}</span>
    </span>
  );
}

/** Limits that say nothing about the pressure altitude that aircraft send. */
const ABOUT: LimitBasis[] = ['above_ground', 'msl', 'ellipsoid', 'assumed_msl'];

function About({ airspace }: { airspace: Airspace }) {
  const viewer = useViewer();
  const { aero } = viewer;
  const { area } = useStateKey('filter');
  const { ref, designator, volumes, activation, remarks, sourceType } = airspace;
  const isFilter = area !== null && 'airspace' in area && sameRef(area.airspace, ref);
  const set = aero.answer?.sets.find(({ id }) => id === ref.set);
  const isAbout = volumes.some(
    ({ lower, upper }) => ABOUT.includes(lower.basis) || ABOUT.includes(upper.basis),
  );
  const openText = openLimits(volumes);
  const date = set && dateOf(set);
  const facts: [string, string | null | undefined][] = [
    ['Designator', designator !== airspace.name ? designator : null],
    ['Times', activation],
    ['Remarks', remarks],
    ['Source type', sourceType],
    ['Source', set && `${titleWithSource(set, aero.answer!)}, ${date ? dateText(date) : 'no date'}`],
  ];
  return (
    <div className="about">
      {volumes.length > 1 && (
        <ul className="volumes" aria-label="Parts">
          {volumes.map(({ lower, upper, icaoClass }, i) => (
            <li key={i}>
              {lower.text} to {upper.text}
              {icaoClass && `, class ${icaoClass}`}
            </li>
          ))}
        </ul>
      )}
      <dl>
        {facts.map(
          ([label, text]) =>
            text && (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{text}</dd>
              </div>
            ),
        )}
      </dl>
      <div className="set-actions">
        <button
          type="button"
          aria-pressed={isFilter}
          onClick={() =>
            setFilter(viewer, { area: isFilter ? null : { airspace: { ...ref, name: fullName(airspace) } } })
          }
        >
          {isFilter ? 'All flights again' : 'Only flights through it'}
        </button>
        <button type="button" className="quiet" onClick={() => aero.flyTo(ref)}>
          <Icon name="target" />
          Go to
        </button>
      </div>
      {openText && <p className="hint">{openText}</p>}
      {isAbout && isFilter && (
        <p className="hint">
          Not exact: limits above sea level or ground are compared with the pressure altitude that aircraft
          send.
        </p>
      )}
    </div>
  );
}

/** One airspace by its address, which may need its table first. */
function useAirspace(ref: AirspaceRef | null): Airspace | null {
  const aero = useAero();
  const [found, setFound] = useState<Airspace | null>(null);
  const key = useMemo(() => ref && `${ref.set} ${ref.uid}`, [ref]);
  useEffect(() => {
    let left = false;
    if (!ref) setFound(null);
    else
      aero.get(ref).then(
        (airspace) => !left && setFound(airspace),
        // The set may be gone. Then there is nothing to say about it.
        () => !left && setFound(null),
      );
    return () => {
      left = true;
    };
    // The answer changes when a set arrives or goes.
  }, [aero, aero.answer, key]);
  return found;
}

/** "53.630° N, 9.988° E" */
function placeText({ longitude, latitude }: Place): string {
  const part = (value: number, [positive, negative]: [string, string]) =>
    `${Math.abs(value).toFixed(3)}° ${value < 0 ? negative : positive}`;
  return `${part(latitude, ['N', 'S'])}, ${part(longitude, ['E', 'W'])}`;
}
