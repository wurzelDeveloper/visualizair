import { useEffect, useRef, useState } from 'react';
import {
  DEFAULT_PROCEDURE_KINDS,
  type AeroApi,
  type AeroSetInfo,
  type Procedure,
  type ProcedureKind,
  type ViewerApi,
} from '@visualizair/sdk';
import { count, plural } from '../format';
import { useHasFlights, useKept, useStateKey, useViewer } from '../hooks';
import { KeptFold } from '../ui/Fold';
import { Icon } from '../ui/Icon';
import {
  choiceText,
  chosenRunways,
  isForRunways,
  PROCEDURES,
  procedureText,
  runwayKey,
  sameProcedure,
  toggled,
  withoutPath,
} from './procedures';
import { MarkButton } from './MarkButton';
import { ProcedureSwatch } from './ProcedureSwatch';
import { setAero, showCard, useAero } from './useAero';

/** Found by a text, at most. */
const MOST = 20;
/** An airport with more procedures shows its kinds closed. */
const FEW = 15;
const CLOSED = 'closed';

type AirportEntry = ReturnType<AeroApi['procedureAirports']>[number];

/** Departures, arrivals, approaches and routes: which kinds are on the map, and all of them by airport. */
export function ProcedureSection({ sets }: { sets: AeroSetInfo[] }) {
  const viewer = useViewer();
  const aero = useAero();
  const hasFlights = useHasFlights();
  const view = useStateKey('aero');
  const { procedures: isOn, procedureKinds } = view;
  const chosen = procedureKinds ?? DEFAULT_PROCEDURE_KINDS;
  const there = PROCEDURES.filter(({ kind }) =>
    sets.some(({ procedures }) => procedures.some((entry) => entry.kind === kind)),
  );
  const status = isOn
    ? `${plural(aero.shownProcedures, 'procedure')} on the map`
    : 'All procedures are hidden';
  const choice = choiceText(view);
  return (
    <KeptFold
      name="aero.procedures"
      title="Procedures"
      summary={[status, choice].filter(Boolean).join('. ')}
      action={
        isOn &&
        procedureKinds && (
          <button type="button" className="quiet" onClick={() => setAero(viewer, { procedureKinds: null })}>
            Usual kinds
          </button>
        )
      }
    >
      <p className="hint" role="status">
        {status}
      </p>
      {isOn ? (
        <>
          {aero.shownProcedures > 0 && (
            <p className="hint">
              {hasFlights
                ? 'Right-click a line to see which ones it is, also where flights lie on it.'
                : 'Click a line to see which ones it is.'}
            </p>
          )}
          <Kinds kinds={there} chosen={chosen} />
          <NotDrawn amount={choice ? 0 : withoutPath(sets, chosen)} />
          {choice && (
            <p className="procedure-choice">
              <span>{choice}</span>
              <button
                type="button"
                className="quiet"
                onClick={() => setAero(viewer, { procedureAirports: null, procedureRunways: null })}
              >
                All airports
              </button>
            </p>
          )}
          <Airports chosen={chosen} />
        </>
      ) : (
        <div className="set-actions">
          <button type="button" onClick={() => setAero(viewer, { procedures: true })}>
            Show procedures
          </button>
        </div>
      )}
    </KeptFold>
  );
}

function NotDrawn({ amount }: { amount: number }) {
  if (amount === 0) return null;
  return (
    <p className="hint">
      {count(amount)} more {amount === 1 ? 'has' : 'have'} no usable coordinates in the data, so nothing of{' '}
      {amount === 1 ? 'it' : 'them'} is drawn. The list below has {amount === 1 ? 'it' : 'them'}, too.
    </p>
  );
}

function Kinds({ kinds, chosen }: { kinds: typeof PROCEDURES; chosen: readonly ProcedureKind[] }) {
  const viewer = useViewer();
  const counts = useAero().procedureCounts();
  return (
    <ul className="kinds kind-list plain" aria-label="Kinds of procedures">
      {kinds.map(({ kind, name }) => (
        <li key={kind}>
          <label>
            <input
              type="checkbox"
              checked={chosen.includes(kind)}
              onChange={({ target }) => {
                const others = chosen.filter((entry) => entry !== kind);
                setAero(viewer, { procedureKinds: target.checked ? [...others, kind] : others });
              }}
            />
            <ProcedureSwatch kind={kind} />
            <span className="name">{name}</span>
            <span className="count">{count(counts.get(kind) ?? 0)}</span>
          </label>
        </li>
      ))}
    </ul>
  );
}

const keyOf = ({ code }: AirportEntry) => code ?? '';

/** All airports, or what fits the text that somebody looks for. */
function Airports({ chosen }: { chosen: readonly ProcedureKind[] }) {
  const viewer = useViewer();
  const aero = useAero();
  const [text, setText] = useState('');
  const [opened, setOpened] = useKept<string | undefined>('procedure airport', undefined);
  // Whoever has typed the whole code of an airport wants to see what is there.
  const [exactOpen, setExactOpen] = useState(true);
  const list = useRef<HTMLUListElement>(null);
  const all = aero.procedureAirports();
  const wanted = text.trim().toLowerCase();
  const isSearch = wanted.length >= 2;
  const exact = all.filter(({ code }) => code?.toLowerCase() === wanted);
  const airports =
    exact.length > 0
      ? exact
      : isSearch
        ? all.filter(({ code, name }) => `${code ?? ''} ${name ?? ''}`.toLowerCase().includes(wanted))
        : all;
  // The code of an airport would find all of its procedures, too.
  const { procedures, more } =
    isSearch && exact.length === 0 ? aero.findProcedures(wanted, MOST) : { procedures: [], more: 0 };
  // One alone needs no click.
  const open = opened ?? (all.length === 1 ? keyOf(all[0]!) : CLOSED);
  // The list can lie below the edge of the panel, and then nobody would see that something was found.
  useEffect(() => {
    if (text) list.current?.scrollIntoView({ block: 'nearest' });
  }, [text]);
  if (all.length === 0) return aero.loading ? <p className="hint">Loading the procedures…</p> : null;
  return (
    <>
      <input
        type="search"
        className="procedure-search"
        aria-label="Search procedures by airport, name or fix"
        placeholder="Airport, name or fix"
        spellCheck={false}
        autoComplete="off"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setExactOpen(true);
          if (list.current) list.current.scrollTop = 0;
        }}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || !isSearch) return;
          if (airports[0]) setOpened(keyOf(airports[0]));
          else if (procedures[0]) choose(viewer, procedures[0]);
        }}
      />
      <ul ref={list} className="procedure-airports scroll" aria-label="Procedures by airport">
        {airports.map((airport) => {
          const key = keyOf(airport);
          return (
            <Airport
              key={key}
              airport={airport}
              chosen={chosen}
              open={exact.length > 0 ? exactOpen : open === key}
              onOpen={(next) => {
                setExactOpen(next);
                setOpened(next ? key : CLOSED);
              }}
            />
          );
        })}
        {procedures.map((procedure) => (
          <Entry
            key={`${procedure.ref.set} ${procedure.ref.uid}`}
            procedure={procedure}
            hint={procedureText(procedure)}
          />
        ))}
        {more > 0 && (
          <li className="hint nothing">and {plural(more, 'more procedure')}. A longer text finds fewer.</li>
        )}
        {airports.length + procedures.length === 0 && (
          <li className="hint nothing">No airport, procedure or fix with this name.</li>
        )}
      </ul>
    </>
  );
}

interface AirportProps {
  airport: AirportEntry;
  chosen: readonly ProcedureKind[];
  open: boolean;
  onOpen: (open: boolean) => void;
}

function Airport({ airport, chosen, open, onOpen }: AirportProps) {
  const viewer = useViewer();
  const { procedureAirports } = useStateKey('aero');
  const { code, name, procedures } = airport;
  const isOnly = code !== null && (procedureAirports?.includes(code) ?? false);
  return (
    <li>
      <div className="airport-line">
        <button type="button" aria-expanded={open} onClick={() => onOpen(!open)}>
          <Icon name={open ? 'down' : 'right'} />
          {code !== null && <strong>{code}</strong>}
          <span className="name">{code === null ? 'Without an airport' : name}</span>
          <span className="count">{count(procedures)}</span>
        </button>
        {/* Procedures without an airport are always on the map. */}
        {code !== null && (
          <button
            type="button"
            className="only"
            aria-pressed={isOnly}
            aria-label={`Only ${code}`}
            title={isOnly ? `Do not limit the map to ${code}` : `Only procedures of ${code} on the map`}
            onClick={() => setAero(viewer, { procedureAirports: toggled(procedureAirports, code) })}
          >
            Only
          </button>
        )}
      </div>
      {open && <OfAirport airport={airport} chosen={chosen} />}
    </li>
  );
}

/** The runways of an airport to choose from, and its procedures by kind, also those that are not on the map. */
function OfAirport({ airport, chosen }: Pick<AirportProps, 'airport' | 'chosen'>) {
  const viewer = useViewer();
  const aero = useAero();
  const view = useStateKey('aero');
  const { code, runways } = airport;
  const pressed = code === null ? [] : chosenRunways(view, code);
  const all = aero.proceduresOf(code);
  const list = all.filter((procedure) => isForRunways(procedure, pressed));
  return (
    <div className="of-airport">
      {code !== null && runways.length > 1 && (
        <div className="runway-choice" role="group" aria-label={`Runways of ${code}`}>
          {runways.map(({ name, procedures }) => (
            <button
              key={name}
              type="button"
              aria-pressed={pressed.includes(name)}
              title={`Runway ${name}: ${plural(procedures, 'procedure')}`}
              onClick={() =>
                setAero(viewer, {
                  procedureRunways: toggled(view.procedureRunways, runwayKey(code, name)),
                })
              }
            >
              {name}
            </button>
          ))}
        </div>
      )}
      {PROCEDURES.map(({ kind, name }) => {
        const ofKind = list.filter((procedure) => procedure.kind === kind);
        return (
          ofKind.length > 0 && (
            <OfKind
              key={kind}
              {...{ kind, name }}
              procedures={ofKind}
              isHidden={!chosen.includes(kind)}
              initially={all.length <= FEW}
            />
          )
        );
      })}
    </div>
  );
}

interface OfKindProps {
  kind: ProcedureKind;
  name: string;
  procedures: Procedure[];
  /** The kind is not on the map. */
  isHidden: boolean;
  initially: boolean;
}

function OfKind({ kind, name, procedures, isHidden, initially }: OfKindProps) {
  const [open, setOpen] = useState(initially);
  return (
    <>
      <button type="button" className="of-kind" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={open ? 'down' : 'right'} />
        <ProcedureSwatch kind={kind} />
        <span className="name">{name}</span>
        {isHidden && <span className="hint">hidden</span>}
        <span className="count">{count(procedures.length)}</span>
      </button>
      {open && (
        <ul>
          {procedures.map((procedure) => (
            <Entry
              key={`${procedure.ref.set} ${procedure.ref.uid}`}
              procedure={procedure}
              hint={procedure.runways.join(', ')}
            />
          ))}
        </ul>
      )}
    </>
  );
}

/** Marks a procedure, and goes there if there is something to see. */
export function choose(viewer: ViewerApi, { ref, hasPath }: Procedure): void {
  showCard(viewer, { selected: null, selectedProcedure: ref, procedures: true });
  if (hasPath) viewer.aero.flyToProcedure(ref);
}

function Entry({ procedure, hint }: { procedure: Procedure; hint: string }) {
  const viewer = useViewer();
  const { aero } = viewer;
  const { selectedProcedure } = useStateKey('aero');
  const { ref, name, hasPath, description } = procedure;
  return (
    <li>
      <MarkButton
        className="procedure-entry"
        aria-current={sameProcedure(ref, selectedProcedure)}
        onClick={() => choose(viewer, procedure)}
        onMark={(on) => aero.highlightProcedure(on ? ref : null)}
      >
        <span className="name">{name}</span>
        <span className="hint">{hint}</span>
        {!hasPath && <span className="hint not-drawn">{description ? 'text only' : 'not drawn'}</span>}
      </MarkButton>
    </li>
  );
}
