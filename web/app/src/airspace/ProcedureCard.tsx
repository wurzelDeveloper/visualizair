import { useEffect, useState, type ReactNode } from 'react';
import type { Procedure, ProcedureLeg, ProcedureRef } from '@visualizair/sdk';
import { plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { Card, type Place } from './Card';
import { legEnd, legWay, partTitle, procedureText, sameProcedure, wayStart } from './procedures';
import { dateOf, dateText, titleWithSource } from './sets';
import { setAero, useAero } from './useAero';

interface ProcedureCardProps {
  /** Those that were found where the map was clicked; null shows only the one that is marked. */
  found: { place: Place; procedures: readonly Procedure[] } | null;
  onClose: () => void;
  /** Below the list. */
  children?: ReactNode;
}

/** The procedures at a place, the nearest first, or one that was chosen by its name. */
export function ProcedureCard({ found, onClose, children }: ProcedureCardProps) {
  const viewer = useViewer();
  const aero = useAero();
  const { selectedProcedure: selected } = useStateKey('aero');
  const whole = useProcedure(selected);
  const list = found?.procedures ?? (whole ? [whole] : []);
  // The pointer may have left with the card.
  useEffect(() => () => aero.highlightProcedure(null), [aero]);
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
      <ul className="scroll">
        {list.map((procedure) => {
          const { ref, name, kind, hasPath, description } = procedure;
          const isOpen = !found || sameProcedure(ref, selected);
          return (
            <li key={`${ref.set} ${ref.uid}`} style={{ borderColor: style?.[mode].procedures.kinds[kind] }}>
              <button
                type="button"
                className="procedure"
                aria-expanded={isOpen}
                onClick={() =>
                  setAero(viewer, { selected: null, selectedProcedure: isOpen && found ? null : ref })
                }
                onPointerEnter={() => aero.highlightProcedure(ref)}
                onPointerLeave={() => aero.highlightProcedure(null)}
                onFocus={() => aero.highlightProcedure(ref)}
                onBlur={() => aero.highlightProcedure(null)}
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
              </button>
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
  const isExpected = parts.some(({ legs }) => legs.some(hasExpectedHeight));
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
      {isExpected && (
        <p className="hint">
          An expected height only says how high aircraft are there. It is no restriction.
        </p>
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

const hasExpectedHeight = ({ height, heightRule }: ProcedureLeg) => height !== null && heightRule === null;

/** One leg: where it leads to, how high and how fast one has to be there, and how to get there. */
function Step({ leg, isLast }: { leg: ProcedureLeg; isLast: boolean }) {
  const { height, speed, remarks, flyOver, hasPath, type } = leg;
  const way = legWay(leg);
  return (
    <li>
      <span className={leg.end === null ? 'fix hint' : 'fix'}>{legEnd(leg, isLast)}</span>
      <span className="limits-there">
        {height && (
          <span className={hasExpectedHeight(leg) ? 'hint' : undefined}>
            {hasExpectedHeight(leg) ? `expected ${height}` : height}
          </span>
        )}
        {speed && <span>{speed}</span>}
        {way && <span className="hint">{way}</span>}
        {flyOver && <span className="hint">fly-over point</span>}
        {/* The first point of a way has no line that leads to it. */}
        {!hasPath && type !== 'IF' && way !== '' && <span className="hint">not drawn</span>}
        {remarks && <span className="hint">{remarks}</span>}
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
