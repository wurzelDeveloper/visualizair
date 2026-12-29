import type { Procedure } from '@visualizair/sdk';
import { count } from '../format';
import { procedureText } from './procedures';
import { ProcedureSwatch } from './ProcedureSwatch';

/** Near a runway, dozens lie on each other. A click shows all of them. */
const MOST = 4;

/** Names of the procedures under the pointer. */
export function ProcedureNames({ procedures }: { procedures: readonly Procedure[] }) {
  // Never "and 1 more", which needs as much room as the one itself.
  const shown = procedures.length > MOST + 1 ? procedures.slice(0, MOST) : procedures;
  const more = procedures.length - shown.length;
  return (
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
  );
}
