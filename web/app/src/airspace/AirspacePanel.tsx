import { useMemo, useState } from 'react';
import { DEFAULT_KINDS, type AeroSetInfo, type AirspaceGroup, type OpenDataset } from '@visualizair/sdk';
import { BandFields } from '../filters/AltitudeBand';
import { bandText } from '../filters/filterState';
import { count, plural } from '../format';
import { useKept, useStateKey, useViewer } from '../hooks';
import { Section } from '../ui/controls';
import { KeptFold } from '../ui/Fold';
import { Icon } from '../ui/Icon';
import { Find } from './Find';
import { GetData } from './GetData';
import { Classes, Kinds } from './Kinds';
import { POINTS, shownPoints, withPoints } from './procedures';
import { ProcedureSection } from './ProcedureSection';
import { SetRow } from './SetRow';
import { doubled, hasAirspaces, shownSets, withProcedures } from './sets';
import type { AeroWork } from './useAeroWork';
import { setAero, useAero } from './useAero';
import './airspace.css';

interface AirspacePanelProps {
  /** Null: the airspaces are looked at alone. */
  current: OpenDataset | null;
  work: AeroWork;
  /** Null if no files can be chosen on this server. */
  onAddFile: ((replace?: AeroSetInfo) => void) | null;
}

/** Airspaces, airports and points: what is on this computer, how to get more, and what of it is on the map. */
export function AirspacePanel({ current, work, onAddFile }: AirspacePanelProps) {
  const aero = useAero();
  const view = useStateKey('aero');
  const [getting, setGetting] = useKept('airspace getting', false);
  const { answer } = aero;
  if (!answer)
    return (
      <div className="airspace scroll">
        <p className="hint nothing-yet">
          {aero.loading ? 'Looking for stored data…' : 'No answer from the server yet.'}
        </p>
      </div>
    );
  const { damaged } = answer;
  const missing = aero.missing.filter((id) => !damaged.some((set) => set.id === id));
  const empty = answer.sets.length + damaged.length + missing.length === 0;
  if (getting && !empty)
    return (
      <div className="airspace scroll" key="get">
        <GetData answer={answer} work={work} onAddFile={onAddFile} onBack={() => setGetting(false)} />
      </div>
    );
  const shown = shownSets(answer, view);
  const withAreas = shown.filter(hasAirspaces);
  const withWays = shown.filter(withProcedures);
  return (
    <div className="airspace scroll" key="main">
      <Find
        hasSets={withAreas.length > 0}
        hasProcedures={withWays.length > 0}
        hasPoints={view.points && shown.some(({ counts }) => counts.points > 0)}
      />
      {empty ? (
        <GetData answer={answer} work={work} onAddFile={onAddFile} onBack={null} />
      ) : (
        <>
          <Section title="Data on this computer">
            <ul className="aero-sets">
              {answer.sets.map((set) => (
                <SetRow
                  key={set.id}
                  {...{ set, answer, work }}
                  recording={current?.detail ?? null}
                  onReplace={onAddFile}
                />
              ))}
              {damaged.map(({ id, reason }) => (
                <DamagedSet key={id} id={id} reason={reason} />
              ))}
              {missing.map((id) => (
                <MissingSet key={id} id={id} />
              ))}
            </ul>
            {doubled(shown).map((country) => (
              <p key={country} className="hint">
                Two sets of {country} are shown, so airspaces can lie on each other twice.
              </p>
            ))}
            <Work work={work} />
            <div className="set-actions">
              <button type="button" onClick={() => setGetting(true)}>
                <Icon name="download" />
                Get data
              </button>
              {onAddFile && (
                <button type="button" onClick={() => onAddFile()}>
                  <Icon name="plus" />
                  Add a file
                </button>
              )}
            </div>
          </Section>
        </>
      )}
      <OnMap sets={shown} />
      {withWays.length > 0 && <ProcedureSection sets={withWays} />}
      {withAreas.length > 0 && (
        <>
          {!current && <Altitudes />}
          <KindSection sets={withAreas} isAlone={!current} />
          <KeptFold
            name="aero.classes"
            title="Class"
            initially={false}
            summary={
              view.classes && `Only ${view.classes.map((entry) => entry ?? 'without a class').join(', ')}`
            }
          >
            <Classes />
          </KeptFold>
        </>
      )}
    </div>
  );
}

/** It cannot be read, so nothing of it is on the map. */
function DamagedSet({ id, reason }: { id: string; reason: string }) {
  const { aero } = useViewer();
  const [problem, setProblem] = useState<string | null>(null);
  const remove = () =>
    aero
      .remove(id)
      .catch((error: unknown) => setProblem(error instanceof Error ? error.message : String(error)));
  return (
    <li className="aero-set">
      <p className="set-warning">
        <Icon name="warning" />
        <span>
          <strong>{id}</strong> cannot be read. {reason}
        </span>
      </p>
      {problem && (
        <p className="mistake" role="alert">
          {problem}
        </p>
      )}
      <div className="set-actions">
        <button type="button" onClick={() => void remove()}>
          Remove<span className="visually-hidden"> {id}</span>
        </button>
      </div>
    </li>
  );
}

/** A saved view, or this browser, remembers data that is not on this computer. */
function MissingSet({ id }: { id: string }) {
  const viewer = useViewer();
  const { sets } = useStateKey('aero');
  return (
    <li className="aero-set">
      <p className="set-warning">
        <Icon name="warning" />
        <span>
          <strong>{id}</strong> belongs to this view, but is not on this computer.
        </span>
      </p>
      <div className="set-actions">
        <button type="button" onClick={() => setAero(viewer, { sets: sets.filter((entry) => entry !== id) })}>
          Forget<span className="visually-hidden"> {id}</span>
        </button>
      </div>
    </li>
  );
}

/** Highest altitude of the slider in feet. Hardly any airspace begins above it, and the fields take more. */
const TOP_FT = 50_000;

/** With a recording, the band stands beside the other filters of the flights. */
function Altitudes() {
  const altitude = useStateKey('altitude');
  const text = bandText(altitude);
  return (
    <KeptFold name="aero.altitude" title="Altitude band" summary={text}>
      <div className="band-alone">
        <BandFields top={TOP_FT} />
        {text && (
          <p className="hint">
            Only airspaces that reach into the band are shown. Procedures and points stay.
          </p>
        )}
      </div>
    </KeptFold>
  );
}

function KindSection({ sets, isAlone }: { sets: AeroSetInfo[]; isAlone: boolean }) {
  const viewer = useViewer();
  const aero = useAero();
  const { kinds, airspaces } = useStateKey('aero');
  const altitude = useStateKey('altitude');
  const isLimited = altitude[0] !== null || altitude[1] !== null;
  const groups = useMemo(() => groupsOf(sets), [sets]);
  return (
    <Section
      title="Airspaces"
      action={
        kinds && (
          <button type="button" className="quiet" onClick={() => setAero(viewer, { kinds: null })}>
            Usual kinds
          </button>
        )
      }
    >
      <p className="hint" role="status">
        {airspaces ? `${plural(aero.shownCount, 'airspace')} on the map` : 'All airspaces are hidden'}
        {airspaces && isLimited && ', in the altitude band'}
      </p>
      {aero.shownCount > 0 && (
        <p className="hint">{isAlone ? 'Click' : 'Right-click'} the map to see which ones are at a place.</p>
      )}
      <Kinds
        groups={groups}
        hasUncontrolled={sets.some((set) => set.kinds.some(({ group }) => group === 'uncontrolled'))}
        chosen={kinds ?? DEFAULT_KINDS}
      />
    </Section>
  );
}

/**
 * The kinds that occur in the sets, by group. An area of class F or G has its own colour, but the kind of the controlled
 * ones: it stands there with them, because kinds are what is chosen here. The class is chosen below.
 */
function groupsOf(sets: AeroSetInfo[]): Map<AirspaceGroup, string[]> {
  const groups = new Map<AirspaceGroup, Map<string, number>>();
  for (const { kinds } of sets)
    for (const { kind, group: coloured, airspaces } of kinds) {
      const group = coloured === 'uncontrolled' ? 'controlled' : coloured;
      const inGroup = groups.get(group) ?? new Map<string, number>();
      groups.set(group, inGroup.set(kind, (inGroup.get(kind) ?? 0) + airspaces));
    }
  return new Map(
    [...groups].map(([group, kinds]) => [
      group,
      [...kinds].sort((a, b) => b[1] - a[1]).map(([kind]) => kind),
    ]),
  );
}

const PLACES = [
  { key: 'airports', label: 'Airports' },
  { key: 'runways', label: 'Runways' },
  { key: 'navaids', label: 'Navaids' },
] as const;

/** What is drawn beside the areas. Airports and runways come with visualizAIR and need no download. */
function OnMap({ sets }: { sets: AeroSetInfo[] }) {
  const viewer = useViewer();
  const view = useStateKey('aero');
  const amount = (key: 'airspaces' | 'procedures' | 'navaids' | 'points') =>
    sets.reduce((sum, { counts }) => sum + counts[key], 0);
  return (
    <Section title="On the map">
      <div className="switches">
        {/* Without any there is nothing to switch, except to take back an earlier choice. */}
        {sets.length > 0 && (amount('airspaces') > 0 || !view.airspaces) && (
          <Switch
            label="Airspaces"
            on={view.airspaces}
            onChange={(airspaces) => setAero(viewer, { airspaces })}
          />
        )}
        {amount('procedures') > 0 && (
          <Switch
            label="Procedures"
            on={view.procedures}
            onChange={(procedures) => setAero(viewer, { procedures })}
          />
        )}
        {sets.length > 0 && (
          <Switch
            label="Names and limits"
            on={view.labels}
            onChange={(labels) => setAero(viewer, { labels })}
          />
        )}
        {PLACES.map(({ key, label }) => {
          const isBundled = key === 'airports' || key === 'runways';
          const some = isBundled || amount(key) > 0;
          if (!some && !view[key]) return null;
          return (
            <Switch
              key={key}
              label={label}
              hint={isBundled ? '' : count(amount(key))}
              on={view[key]}
              onChange={(on) => setAero(viewer, { [key]: on })}
            />
          );
        })}
        <PointSwitches sets={sets} />
      </div>
    </Section>
  );
}

/** One switch for all points, or one for each kind if there are several. */
function PointSwitches({ sets }: { sets: AeroSetInfo[] }) {
  const viewer = useViewer();
  const view = useStateKey('aero');
  const amounts = POINTS.map(({ kind, name }) => ({
    ...{ kind, name },
    amount: sets
      .flatMap(({ pointKinds }) => pointKinds)
      .reduce((sum, entry) => sum + (entry.kind === kind ? entry.points : 0), 0),
  })).filter(({ amount }) => amount > 0);
  if (amounts.length === 0) {
    // Sets that an older version has stored do not say of which kinds their points are.
    const all = sets.reduce((sum, { counts }) => sum + counts.points, 0);
    if (all === 0 && !view.points) return null;
    const set = (points: boolean) => setAero(viewer, { points, pointKinds: null });
    return <Switch label="Points" hint={count(all)} on={view.points} onChange={set} />;
  }
  const there = amounts.map(({ kind }) => kind);
  const on = shownPoints(view, there);
  return amounts.map(({ kind, name, amount }) => (
    <Switch
      key={kind}
      label={there.length > 1 ? name : 'Points'}
      hint={count(amount)}
      wide={there.length > 1}
      on={on.includes(kind)}
      onChange={(next) => setAero(viewer, withPoints(view, there, kind, next))}
    />
  ));
}

interface SwitchProps {
  label: string;
  hint?: string;
  on: boolean;
  /** Its words need the whole line. */
  wide?: boolean;
  onChange: (on: boolean) => void;
}

function Switch({ label, hint, on, wide = false, onChange }: SwitchProps) {
  return (
    <label className={wide ? 'check wide' : 'check'}>
      <input type="checkbox" checked={on} onChange={(event) => onChange(event.target.checked)} />
      {label}
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}

/** A download or an import: how far it is, or why it failed. */
export function Work({ work }: { work: AeroWork }) {
  const { job, problem } = work;
  if (job)
    return (
      <div className="job" role="status">
        <progress max={1} value={job.progress > 0 ? job.progress : undefined} aria-label="Progress" />
        <span className="hint">
          {job.state === 'waiting' ? 'Waiting for another import…' : job.text || `${job.title}…`}
        </span>
        <button type="button" onClick={work.cancel}>
          Cancel
        </button>
      </div>
    );
  if (!problem) return null;
  return (
    <div className="failure" role="alert">
      <Icon name="warning" />
      <div>
        <p>{problem}</p>
        <button type="button" onClick={work.forget}>
          Close
        </button>
      </div>
    </div>
  );
}
