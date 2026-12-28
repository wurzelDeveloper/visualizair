import { DEFAULT_KINDS, type AeroAnswer, type AeroView, type AirspaceGroup } from '@visualizair/sdk';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { shownSets } from './sets';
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

/** What the colours of the airspaces mean, between those of the results and of the tracks. */
export function AirspaceLegend() {
  const viewer = useViewer();
  const { answer } = useAero();
  const view = useStateKey('aero');
  if (shownSets(answer, view).length === 0) return null;
  const groups = shownGroups(answer, view);
  const eye = (
    <IconButton
      icon={view.airspaces ? 'eye' : 'eyeOff'}
      label={view.airspaces ? 'Hide the airspaces' : 'Show the airspaces'}
      className="eye"
      aria-pressed={view.airspaces}
      onClick={() => setAero(viewer, { airspaces: !view.airspaces })}
    />
  );
  return (
    <section className="legend" aria-label="Airspaces">
      <header>
        {eye}
        <h2 className={view.airspaces ? undefined : 'hint'}>
          {view.airspaces ? 'Airspaces' : 'Airspaces are hidden'}
        </h2>
      </header>
      {groups.length > 0 && (
        <ul className="entries">
          {groups.map(({ group, name }) => (
            <li key={group}>
              <Swatch group={group} />
              <span className="name">{name}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
