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
import { PointSwatch } from './Points';
import { HOLD_LEGEND, PROCEDURES, REPORTS, TURN_LEGEND } from './procedures';
import { HoldSwatch, ProcedureSwatch, TurnSwatch } from './ProcedureSwatch';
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
  const { answer, estimatesTurns, estimatesHolds } = useAero();
  const view = useStateKey('aero');
  if (!shownSets(answer, view).some(withProcedures)) return null;
  return (
    <LegendBox
      title="Procedures"
      isOn={view.procedures}
      onSwitch={(procedures) => setAero(viewer, { procedures })}
      entries={[
        ...shownProcedureKinds(answer, view).map(({ kind, name }) => ({
          ...{ key: kind, name, swatch: <ProcedureSwatch kind={kind} /> },
        })),
        ...(estimatesTurns ? [{ key: 'turn', name: TURN_LEGEND, swatch: <TurnSwatch /> }] : []),
        ...(estimatesHolds ? [{ key: 'hold', name: HOLD_LEGEND, swatch: <HoldSwatch /> }] : []),
      ]}
    />
  );
}

/** The triangles of the points for VFR: what a filled one means is not written beside it on the map. */
export function PointLegend() {
  const { vfrReports } = useAero();
  if (!useStateKey('aero').points) return null;
  const entries = REPORTS.filter(({ compulsory }) => vfrReports.includes(compulsory));
  return (
    <LegendBox
      title="VFR points"
      isOn
      entries={entries.map(({ compulsory, name }) => ({
        key: name,
        name,
        swatch: <PointSwatch kind="vfr" compulsory={compulsory} />,
      }))}
    />
  );
}

interface LegendBoxProps {
  /** "Airspaces" */
  title: string;
  isOn: boolean;
  onSwitch?: (on: boolean) => void;
  entries: { key: string; name: string; swatch: ReactNode }[];
}

function LegendBox({ title, isOn, onSwitch, entries }: LegendBoxProps) {
  if (isOn && entries.length === 0) return null;
  return (
    <section className="legend" aria-label={title}>
      <header>
        {onSwitch && (
          <IconButton
            icon={isOn ? 'eye' : 'eyeOff'}
            label={`${isOn ? 'Hide' : 'Show'} the ${title.toLowerCase()}`}
            className="eye"
            aria-pressed={isOn}
            onClick={() => onSwitch(!isOn)}
          />
        )}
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
