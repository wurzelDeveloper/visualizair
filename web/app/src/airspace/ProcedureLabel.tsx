import { useState } from 'react';
import type { ViewerEvents } from '@visualizair/sdk';
import { count } from '../format';
import { useViewerEvent } from '../hooks';
import { MapLabel } from '../status/HoverLabel';
import { procedureText } from './procedures';
import { ProcedureSwatch } from './ProcedureSwatch';

/** Near a runway, dozens lie on each other. A click shows all of them. */
const MOST = 4;

/** Names of the procedures under the pointer, beside it. */
export function ProcedureLabel({ map }: { map: HTMLElement }) {
  const [hover, setHover] = useState<ViewerEvents['procedureHover']>(null);
  useViewerEvent('procedureHover', setHover);
  if (!hover || hover.procedures.length === 0) return null;
  const { procedures } = hover;
  // Never "and 1 more", which needs as much room as the one itself.
  const shown = procedures.length > MOST + 1 ? procedures.slice(0, MOST) : procedures;
  const more = procedures.length - shown.length;
  return (
    <MapLabel at={hover} map={map}>
      <ul className="procedure-label">
        {shown.map((procedure) => (
          <li key={`${procedure.ref.set} ${procedure.ref.uid}`}>
            <ProcedureSwatch kind={procedure.kind} />
            <strong>{procedure.name}</strong>
            <span className="hint">{procedureText(procedure)}</span>
          </li>
        ))}
        {more > 0 && <li className="hint">and {count(more)} more</li>}
      </ul>
    </MapLabel>
  );
}
