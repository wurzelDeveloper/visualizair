import { useEffect, useState, type ReactNode } from 'react';
import { isHold, type Procedure, type ProcedureLeg, type ProcedureRef } from '@visualizair/sdk';
import { plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { Card, type Place } from './Card';
import { MarkButton } from './MarkButton';
import {
  heightNotes,
  holdNote,
  isCalculated,
  legEnd,
  legWay,
  partTitle,
  procedureText,
  sameProcedure,
  turnNote,
  wayStart,
} from './procedures';
import { dateOf, dateText, titleWithSource } from './sets';
import { setAero, useAero } from './useAero';

interface ProcedureCardProps {
  /** Those that were found where the map was clicked; null shows only the one that is marked. */
  found: { place: Place; procedures: readonly Procedure[] } | null;
  onClose: () => void;
  above?: ReactNode;
  /** Below the list. */
  children?: ReactNode;
}

/** The procedures at a place, the nearest first, or one that was chosen by its name. */
export function ProcedureCard({ found, onClose, above, children }: ProcedureCardProps) {
  const viewer = useViewer();
  const aero = useAero();
  const { selectedProcedure: selected } = useStateKey('aero');
  const whole = useProcedure(selected);
  const list = found?.procedures ?? (whole ? [whole] : []);
  if (list.length === 0) return null;
  const { style, mode } = viewer;
  return (
    <Card
      label="Procedures here"
      title={found ? `${plural(list.length, 'procedure')} here` : 'Procedure'}
      closeLabel="Close the procedures"
      place={found?.place ?? null}
      onClose={onClose}
    >
      {above}
      <ul className="scroll">
        {list.map((procedure) => {
          const { ref, name, kind, hasPath, description } = procedure;
          const isOpen = !found || sameProcedure(ref, selected);
          return (
            <li key={`${ref.set} ${ref.uid}`} style={{ borderColor: style?.[mode].procedures.kinds[kind] }}>
              <MarkButton
                className="procedure"
                aria-expanded={isOpen}
                onClick={() =>
                  setAero(viewer, { selected: null, selectedProcedure: isOpen && found ? null : ref })
                }
                onMark={(on) => aero.highlightProcedure(on ? ref : null)}
              >
                <span className="names">
                  <strong>{name}</strong>
                  <span className="hint">{procedureText(procedure)}</span>
                  {!hasPath && (
                    <span className="hint">
                      {description ? 'Published in words only' : 'Its way is not in the data'}, so it is not
                      on the map
                    </span>
                  )}
                </span>
              </MarkButton>
              {isOpen && (whole ? <About procedure={whole} /> : <p className="about hint">Loading…</p>)}
            </li>
          );
        })}
      </ul>
      {children}
    </Card>
  );
}

function About({ procedure }: { procedure: Procedure }) {
  const { aero } = useViewer();
  const { ref, name, designator, airport, rnav, description, remarks, incomplete, sourceType } = procedure;
  const parts = procedure.parts.filter(({ legs }) => legs.length > 0);
  const set = aero.answer?.sets.find(({ id }) => id === ref.set);
  const date = set && dateOf(set);
  const place = airport && aero.procedureAirports().find(({ code }) => code === airport)?.name;
  const notes = heightNotes(procedure);
  const estimates = [turnNote(procedure), holdNote(procedure)].filter((note) => note !== null);
  const facts: [string, string | null | undefined][] = [
    ['Airport', place && `${airport}, ${place}`],
    ['Designator', designator !== name ? designator : null],
    ['Navigation', rnav === null ? null : rnav ? 'Area navigation (RNAV) is needed' : 'Without RNAV'],
    ['In words', description],
    ['Remarks', remarks],
    ['Missing', incomplete],
    ['Source type', sourceType],
    ['Source', set && `${titleWithSource(set, aero.answer!)}, ${date ? dateText(date) : 'no date'}`],
  ];
  return (
    <div className="about">
      {parts.map((part, i) => {
        const title = partTitle(part);
        const start = wayStart(part.legs);
        return (
          <section key={i} className="way" aria-label={title ?? 'The way'}>
            {title && <h3>{title}</h3>}
            <ol>
              {start && (
                <li>
                  <span className="fix">{start}</span>
                </li>
              )}
              {part.legs.map((leg, j) => (
                <Step key={j} leg={leg} isLast={j === part.legs.length - 1} />
              ))}
            </ol>
          </section>
        );
      })}
      {estimates.length > 0 && <p className="hint">{estimates.join(' ')}</p>}
      {notes.length > 0 && <p className="hint">{notes.join(' ')}</p>}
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
      {procedure.hasPath && (
        <div className="set-actions">
          <button type="button" className="quiet" onClick={() => aero.flyToProcedure(ref)}>
            <Icon name="target" />
            Go to
          </button>
        </div>
      )}
    </div>
  );
}

/** One leg: where it leads to, how high and how fast one has to be there, and how to get there. */
function Step({ leg, isLast }: { leg: ProcedureLeg; isLast: boolean }) {
  const { height, speed, remarks, flyOver, estimatedTurn, estimatedHold, hasPath, type } = leg;
  const way = legWay(leg);
  // The first point of a way has no line that leads to it.
  const isMissing = !hasPath && !estimatedHold && type !== 'IF' && (way !== '' || isHold(type));
  return (
    <li>
      <span className={leg.end === null ? 'fix hint' : 'fix'}>{legEnd(leg, isLast)}</span>
      <span className="limits-there">
        {height && (
          <span className={isCalculated(leg) ? 'hint' : undefined}>
            {isCalculated(leg) ? `calculated ${height}` : height}
          </span>
        )}
        {speed && <span>{speed}</span>}
        {way && <span className="hint">{way}</span>}
        {flyOver !== null && <span className="hint">{flyOver ? 'fly-over' : 'fly-by'}</span>}
        {estimatedTurn && <span className="hint">turn estimated at {estimatedTurn}</span>}
        {isMissing && <span className="hint">not drawn</span>}
        {remarks && <span className="hint">{remarks}</span>}
        {/* After the remark, which says what is published of the hold. */}
        {estimatedHold && (
          <span className="hint">
            drawn at {estimatedHold.speed}
            {!estimatedHold.isPublished && ', the highest speed that ICAO allows for holds at this height'}
          </span>
        )}
      </span>
    </li>
  );
}

/** One procedure with its legs, which may need its table first. */
function useProcedure(ref: ProcedureRef | null): Procedure | null {
  const aero = useAero();
  const [found, setFound] = useState<{ key: string; procedure: Procedure | null } | null>(null);
  const key = ref && `${ref.set} ${ref.uid}`;
  useEffect(() => {
    if (!ref || key === null) return setFound(null);
    let left = false;
    const answer = (procedure: Procedure | null) => {
      if (!left) setFound({ key, procedure });
    };
    // The set may be gone. Then there is nothing to say about it.
    aero.getProcedure(ref).then(answer, () => answer(null));
    return () => {
      left = true;
    };
    // The answer changes when a set arrives or goes.
  }, [aero, aero.answer, key]);
  return found?.key === key ? found.procedure : null;
}
