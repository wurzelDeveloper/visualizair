import type { PointPlace, Procedure } from '@visualizair/sdk';
import { plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { AirspaceCard } from './AirspaceCard';
import { Card, type Place } from './Card';
import { sameRef } from './limits';
import { PointList } from './Points';
import { ProcedureCard } from './ProcedureCard';
import { sameProcedure } from './procedures';
import { setAero, useAero } from './useAero';

/** Where the map was clicked. */
export interface Click extends Place {
  /** Those that were drawn there. The same pixels show another place as soon as the map moves, so they are kept. */
  procedures: readonly Procedure[];
  points: readonly PointPlace[];
  /** Of which of the two the card tells. */
  shows: 'procedures' | 'airspaces';
}

interface MapCardProps {
  click: Click | null;
  onShow: (shows: Click['shows']) => void;
  onClose: () => void;
}

/**
 * What is at a place of the map, or what was chosen by its name: procedures or airspaces, never both at once. The points
 * there stand above either of them.
 */
export function MapCard({ click, onShow, onClose }: MapCardProps) {
  const viewer = useViewer();
  const aero = useAero();
  const view = useStateKey('aero');
  const { selected, selectedProcedure } = view;
  // A set can be switched off or removed while the card is open.
  const procedures = view.procedures
    ? (click?.procedures.filter(({ ref }) => view.sets.includes(ref.set)) ?? [])
    : [];
  const points = view.points ? (click?.points.filter(({ set }) => view.sets.includes(set)) ?? []) : [];
  const airspaces = click ? aero.at(click.longitude, click.latitude) : [];
  if (selectedProcedure && !procedures.some(({ ref }) => sameProcedure(ref, selectedProcedure)))
    return <ProcedureCard found={null} onClose={onClose} />;
  if (!click || (selected && view.airspaces && !airspaces.some(({ ref }) => sameRef(ref, selected))))
    return <AirspaceCard place={null} onClose={onClose} />;
  const show = (shows: Click['shows']) => {
    setAero(viewer, { selected: null, selectedProcedure: null });
    onShow(shows);
  };
  const other = (shows: Click['shows'], amount: number) => {
    const one = shows === 'procedures' ? 'procedure' : 'airspace';
    return (
      amount > 0 && (
        <p className="other-here">
          <button type="button" className="quiet" onClick={() => show(shows)}>
            Show the {amount === 1 ? one : plural(amount, one)} here
          </button>
        </p>
      )
    );
  };
  const above = points.length > 0 && <PointList points={points} />;
  if (above && procedures.length + airspaces.length === 0)
    return (
      <Card
        label="Points here"
        title={points.length === 1 ? 'Point' : `${points.length} points here`}
        closeLabel="Close the points"
        place={click}
        onClose={onClose}
      >
        {above}
      </Card>
    );
  if (procedures.length > 0 && (click.shows === 'procedures' || airspaces.length === 0))
    return (
      <ProcedureCard found={{ place: click, procedures }} onClose={onClose} above={above}>
        {other('airspaces', airspaces.length)}
      </ProcedureCard>
    );
  return (
    <AirspaceCard place={click} onClose={onClose} above={above}>
      {other('procedures', procedures.length)}
    </AirspaceCard>
  );
}
