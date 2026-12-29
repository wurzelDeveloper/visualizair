import type { ReactNode } from 'react';
import {
  DEFAULT_KINDS,
  DEFAULT_PROCEDURE_KINDS,
  type AeroAnswer,
  type AeroView,
  type AirspaceGroup,
} from '@visualizair/sdk';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { PROCEDURES } from './procedures';
import { ProcedureSwatch } from './ProcedureSwatch';
import { hasAirspaces, shownSets, withProcedures } from './sets';
import { Swatch } from './Swatch';
import { setAero, useAero } from './useAero';
import { GROUPS } from './words';

/** The groups of which something can be on the map now, in the order of the side panel. */
export function shownGroups(
  answer: AeroAnswer | null,
  view: AeroView,
): { group: AirspaceGroup; name: string }[] {
  if (!view.airspaces) return [];
  const chosen = new Set(view.kinds ?? DEFAULT_KINDS);
  const groups = new Set(
    shownSets(answer, view).flatMap(({ kinds }) =>
      kinds.filter(({ kind }) => chosen.has(kind)).map(({ group }) => group),
    ),
  );
  return GROUPS.filter(({ group }) => groups.has(group));
}

/** The kinds of procedures of which something can be on the map now. */
export function shownProcedureKinds(answer: AeroAnswer | null, view: AeroView): typeof PROCEDURES {
  if (!view.procedures) return [];
  const chosen = view.procedureKinds ?? DEFAULT_PROCEDURE_KINDS;
  const drawn = new Set(
    shownSets(answer, view).flatMap(({ procedures }) =>
      procedures.filter((entry) => entry.drawn > 0).map(({ kind }) => kind),
    ),
  );
  return PROCEDURES.filter(({ kind }) => chosen.includes(kind) && drawn.has(kind));
}

/** What the colours of the airspaces mean, between those of the results and of the tracks. */
export function AirspaceLegend() {
  const viewer = useViewer();
  const { answer } = useAero();
  const view = useStateKey('aero');
  if (!shownSets(answer, view).some(hasAirspaces)) return null;
  const groups = shownGroups(answer, view);
  return (
    <LegendBox
      title="Airspaces"
      isOn={view.airspaces}
      onSwitch={(airspaces) => setAero(viewer, { airspaces })}
      entries={groups.map(({ group, name }) => ({ key: group, name, swatch: <Swatch group={group} /> }))}
    />
  );
}

/** The same for the lines of procedures. */
export function ProcedureLegend() {
  const viewer = useViewer();
  const { answer } = useAero();
  const view = useStateKey('aero');
  if (!shownSets(answer, view).some(withProcedures)) return null;
  return (
    <LegendBox
      title="Procedures"
      isOn={view.procedures}
      onSwitch={(procedures) => setAero(viewer, { procedures })}
      entries={shownProcedureKinds(answer, view).map(({ kind, name }) => ({
        ...{ key: kind, name, swatch: <ProcedureSwatch kind={kind} /> },
      }))}
    />
  );
}

interface LegendBoxProps {
  /** "Airspaces" */
  title: string;
  isOn: boolean;
  onSwitch: (on: boolean) => void;
  entries: { key: string; name: string; swatch: ReactNode }[];
}

function LegendBox({ title, isOn, onSwitch, entries }: LegendBoxProps) {
  return (
    <section className="legend" aria-label={title}>
      <header>
        <IconButton
          icon={isOn ? 'eye' : 'eyeOff'}
          label={`${isOn ? 'Hide' : 'Show'} the ${title.toLowerCase()}`}
          className="eye"
          aria-pressed={isOn}
          onClick={() => onSwitch(!isOn)}
        />
        <h2 className={isOn ? undefined : 'hint'}>{isOn ? title : `${title} are hidden`}</h2>
      </header>
      {entries.length > 0 && (
        <ul className="entries">
          {entries.map(({ key, name, swatch }) => (
            <li key={key}>
              {swatch}
              <span className="name">{name}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
