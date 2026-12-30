import { useEffect, useState } from 'react';
import type { SavedView } from '@visualizair/sdk';
import { useServices, useViewer } from '../hooks';
import { clock, shortDate } from '../time';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';

interface ViewsMenuProps {
  /** Views belong to a recording. Null: the airspaces are looked at alone. */
  dataset: string | null;
  onNotice: (text: string) => void;
}

/** Save what is shown now under a name, and come back to it, or to the beginning. */
export function ViewsMenu({ dataset, onNotice }: ViewsMenuProps) {
  return (
    <Popover
      label={dataset === null ? 'Views' : 'Saved views'}
      button={
        <>
          <Icon name="bookmark" />
          <span className="wide-only">Views</span>
        </>
      }
      buttonClass="quiet"
      align="end"
      className="views"
    >
      {(close) => (
        <>
          {dataset !== null && <Views dataset={dataset} onNotice={onNotice} close={close} />}
          <StartFresh hasFlights={dataset !== null} close={close} />
        </>
      )}
    </Popover>
  );
}

function StartFresh({ hasFlights, close }: { hasFlights: boolean; close: () => void }) {
  const viewer = useViewer();
  return (
    <div className="fresh">
      <button
        type="button"
        className="quiet"
        onClick={() => {
          viewer.startFresh();
          close();
        }}
      >
        <span className="title">Start fresh</span>
        <span className="hint">
          {hasFlights
            ? 'Shows the whole recording without filters. Saved views stay.'
            : 'Shows all altitudes, and the whole area of the airspaces.'}
        </span>
      </button>
    </div>
  );
}

interface ViewsProps {
  dataset: string;
  onNotice: (text: string) => void;
  close: () => void;
}

function Views({ dataset, onNotice, close }: ViewsProps) {
  const { viewer, views } = useServices();
  const [list, setList] = useState<SavedView[] | null>(null);
  const [name, setName] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [deleted, setDeleted] = useState<{ name: string; undo: (() => Promise<void>) | null } | null>(null);

  const attempt = async (action: () => Promise<void>) => {
    try {
      setProblem(null);
      await action();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    }
  };
  const refresh = async () => setList(await views.list(dataset));
  useEffect(() => void attempt(refresh), [dataset]);

  const wanted = name.trim();
  const exists = list?.some((view) => view.name === wanted) ?? false;
  const save = () =>
    attempt(async () => {
      // The name becomes part of an address.
      if (/[/\\]/.test(wanted)) throw new Error('A name cannot contain slashes.');
      await views.save(dataset, wanted);
      setName('');
      await refresh();
      onNotice(`Saved the view “${wanted}”.`);
    });
  const open = (view: string) =>
    attempt(async () => {
      const fits = viewer.restore(await views.load(dataset, view));
      if (!fits) onNotice('The time of this view lies outside the recording, so all of it is shown.');
      const { missing } = viewer.aero;
      if (missing.length > 0)
        onNotice(`This view also shows ${missing.join(' and ')}, which is not on this computer.`);
      close();
    });
  const remove = (view: string) =>
    attempt(async () => {
      setDeleted({ name: view, undo: await views.remove(dataset, view) });
      await refresh();
    });
  const undo = (action: () => Promise<void>) =>
    attempt(async () => {
      await action();
      setDeleted(null);
      await refresh();
    });

  return (
    <>
      <h3>Saved views</h3>
      {list !== null && list.length === 0 && (
        <p className="hint">
          A view keeps time window, filters, selection, colours and the position of the map.
        </p>
      )}
      {list !== null && list.length > 0 && (
        <ul>
          {list.map((view) => {
            const time = Date.parse(view.modified) / 1000;
            return (
              <li key={view.name}>
                <button type="button" onClick={() => void open(view.name)}>
                  <span className="title">{view.name}</span>
                  <span className="hint">
                    {shortDate(time, true)}, {clock(time, false)} UTC
                  </span>
                </button>
                <IconButton
                  icon="trash"
                  label={`Delete the view ${view.name}`}
                  onClick={() => void remove(view.name)}
                />
              </li>
            );
          })}
        </ul>
      )}
      {deleted && (
        <p className="deleted" role="status">
          Deleted “{deleted.name}”.{' '}
          {deleted.undo && (
            <button type="button" className="quiet" onClick={() => void undo(deleted.undo!)}>
              Undo
            </button>
          )}
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (wanted) void save();
        }}
      >
        <input
          type="text"
          aria-label="Name of the new view"
          placeholder="Name"
          maxLength={80}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <button type="submit" disabled={!wanted}>
          {exists ? 'Replace' : 'Save'}
        </button>
      </form>
      {problem && (
        <p className="mistake" role="alert">
          {problem}
        </p>
      )}
    </>
  );
}
