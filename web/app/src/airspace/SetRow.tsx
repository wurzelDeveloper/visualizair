import { useId, useState } from 'react';
import {
  withSet,
  type AeroAnswer,
  type AeroSetInfo,
  type AeroView,
  type DatasetDetail,
} from '@visualizair/sdk';
import { setFilter } from '../filters/filterState';
import { count, plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Report } from './Report';
import {
  dateOf,
  dateText,
  dateWarning,
  isElsewhere,
  isSameData,
  licenceWarning,
  shortLicence,
  sourceName,
} from './sets';
import { NOTHING_MARKED, setAero } from './useAero';
import type { AeroWork } from './useAeroWork';

interface SetRowProps {
  set: AeroSetInfo;
  answer: AeroAnswer;
  work: AeroWork;
  /** Null: the airspaces are looked at alone, and there is nothing to compare them with. */
  recording: DatasetDetail | null;
  /** Puts new files in the place of a set of the user. Null if no files can be chosen on this server. */
  onReplace: ((set: AeroSetInfo) => void) | null;
}

/** One country or file: shown or not, from where and when, and what to be careful about. */
export function SetRow({ set, answer, work, recording, onReplace }: SetRowProps) {
  const viewer = useViewer();
  const view = useStateKey('aero');
  const { sets } = view;
  const [open, setOpen] = useState(false);
  const id = useId();
  const shown = sets.includes(set.id);
  const date = dateOf(set);
  const facts = [
    sourceName(set, answer),
    date === null ? 'no date' : dateText(date),
    set.licence && shortLicence(set.licence),
  ];
  const toggle = () => {
    // Of one country and source, only one date is meant to be on the map.
    const isOther = (other: string) => other !== set.id && !isSameData(other, set.id);
    setAero(viewer, {
      // Of an own file all of it is meant, as right after it was added.
      ...(!shown && (set.added ? withSet(view, set) : onlyPlaces(set))),
      sets: shown ? sets.filter((entry) => entry !== set.id) : [...sets.filter(isOther), set.id],
      ...NOTHING_MARKED,
    });
    // The first one would otherwise appear where nobody looks.
    if (!recording && !shown && sets.length === 0) viewer.aero.flyToSet(set.id);
  };
  return (
    <li className="aero-set">
      <div className="set-line">
        <label className="check">
          <input type="checkbox" checked={shown} onChange={toggle} aria-describedby={`${id}facts`} />
          <span className="name" title={set.title}>
            {set.title}
          </span>
        </label>
        <Amount counts={set.counts} />
        <IconButton
          icon={open ? 'up' : 'down'}
          label={`More about ${set.title}`}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        />
      </div>
      <p className="hint" id={`${id}facts`}>
        {facts.filter(Boolean).join(' · ')}
      </p>
      {shown &&
        [recording && dateWarning(set, recording), licenceWarning(set)].map(
          (text) =>
            text && (
              <p key={text} className="set-warning">
                <Icon name="warning" />
                <span>{text}</span>
              </p>
            ),
        )}
      {shown && recording && isElsewhere(set.box, recording.box) && (
        <p className="hint">Outside the area of this recording.</p>
      )}
      {open && <More {...{ set, answer, work, onReplace }} />}
    </li>
  );
}

/** What has to be switched on to see anything of a set without airspaces and procedures. */
function onlyPlaces({ counts }: AeroSetInfo): Partial<AeroView> {
  if (counts.airspaces + counts.procedures > 0) return {};
  return { ...(counts.points > 0 && { points: true }), ...(counts.navaids > 0 && { navaids: true }) };
}

/** How many airspaces and procedures are in a set, or points if it has nothing else. */
function Amount({ counts }: { counts: AeroSetInfo['counts'] }) {
  const { airspaces, procedures, navaids, points } = counts;
  return (
    <span className="count" title={contentText(counts)}>
      {count(airspaces + procedures || navaids + points)}
    </span>
  );
}

function More({ set, answer, work, onReplace }: Pick<SetRowProps, 'set' | 'answer' | 'work' | 'onReplace'>) {
  const viewer = useViewer();
  const { aero } = viewer;
  const { area } = useStateKey('filter');
  // Another date of the same data takes its place. Without one, nobody could say which flights are in the airspace.
  const filterGoes =
    area !== null &&
    'airspace' in area &&
    isSameData(area.airspace.set, set.id) &&
    !answer.sets.some(({ id }) => id !== set.id && isSameData(id, set.id));
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { counts } = set;
  const valid = [
    set.effectiveFrom && `from ${dateText(set.effectiveFrom)}`,
    set.effectiveTo && `to ${dateText(set.effectiveTo)}`,
  ].filter(Boolean);
  const facts: [string, string | null][] = [
    ['Content', contentText(counts)],
    ['Valid', valid.join(' ') || null],
    [set.added ? 'Added' : 'Downloaded', dateText(set.retrieved)],
    ['Publisher', set.added ? set.publisher : null],
    ['Licence', set.licence],
    ['Terms of use', set.terms],
    ['Attribution', set.attribution],
  ];
  const remove = async () => {
    try {
      await aero.remove(set.id);
      if (filterGoes) setFilter(viewer, { area: null });
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
      setAsking(false);
    }
  };
  const canUpdate = !set.added && set.country !== null && answer.sources.some(({ id }) => id === set.source);
  return (
    <div className="set-more">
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
      {counts.rejected + counts.warnings > 0 && <Report set={set} />}
      {problem && (
        <p className="mistake" role="alert">
          {problem}
        </p>
      )}
      {asking ? (
        <div className="set-actions" role="group" aria-label={`Remove ${set.title}?`}>
          <span>
            Remove it from this computer?
            {filterGoes && ' The filter by one of its airspaces ends, too.'}
          </span>
          <button type="button" autoFocus onClick={() => void remove()}>
            Remove
          </button>
          <button type="button" className="quiet" onClick={() => setAsking(false)}>
            Keep
          </button>
        </div>
      ) : (
        <div className="set-actions">
          {set.box && (
            <button type="button" onClick={() => aero.flyToSet(set.id)}>
              <Icon name="target" />
              Go to
            </button>
          )}
          {canUpdate && (
            <button
              type="button"
              disabled={!answer.online || work.job !== null}
              title={answer.online ? 'Download the data of today' : 'The server was started with --offline'}
              onClick={() => work.fetch(set.source, [set.country!])}
            >
              Update
            </button>
          )}
          {set.added && onReplace && (
            <button type="button" onClick={() => onReplace(set)}>
              Replace with a new file…
            </button>
          )}
          <button type="button" onClick={() => setAsking(true)}>
            Remove…
          </button>
        </div>
      )}
    </div>
  );
}

function contentText({ airspaces, procedures, navaids, points }: AeroSetInfo['counts']): string {
  const isEmpty = airspaces + procedures + navaids + points === 0;
  return [
    (airspaces > 0 || isEmpty) && plural(airspaces, 'airspace'),
    procedures > 0 && plural(procedures, 'procedure'),
    navaids > 0 && plural(navaids, 'navaid'),
    points > 0 && plural(points, 'point'),
  ]
    .filter(Boolean)
    .join(', ');
}
