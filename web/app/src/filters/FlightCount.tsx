import { useEffect, useState } from 'react';
import type { OpenDataset, ViewerApi } from '@visualizair/sdk';
import { count } from '../format';
import { useMoments, usePlayback, useStateKey, useViewer } from '../hooks';
import { asksForTime, clearFilters } from './filterState';
import { useChips } from './useChips';

/** While the recording plays, the numbers change only this often. */
const CALM_MS = 1000;

/** "733 of 19,895 flights on the map", and how many pass the filters at any time. */
export function FlightCount({ current, onExport }: { current: OpenDataset; onExport: () => void }) {
  const viewer = useViewer();
  const { playing } = usePlayback();
  const shownCount = useOnMap();
  const filters = useChips(current);
  const total = current.flights.length;
  const { visibleCount } = current;
  // Time limits hide parts of flights. Beside them, only some filters ask when something happened.
  const moments = useMoments();
  const filter = useStateKey('filter');
  const isAnyTime = moments !== null && !asksForTime(filter, viewer.attributes);
  return (
    <div className="flight-count">
      <p role="status" aria-live={playing ? 'off' : undefined}>
        <strong>{count(shownCount)}</strong>
        {shownCount < total ? ` of ${count(total)}` : ''} flights on the map
        {filters.length > 0 && visibleCount !== shownCount && (
          <span className="hint">
            {count(visibleCount)} pass the filters{isAnyTime && ' at any time'}
          </span>
        )}
        {filters.map(
          ({ key, idle }) =>
            idle && (
              <span key={key} className="hint">
                {idle}
              </span>
            ),
        )}
      </p>
      <span className="actions">
        {filters.length > 1 && (
          <button type="button" className="quiet" onClick={() => clearFilters(viewer)}>
            Clear all
          </button>
        )}
        <button
          type="button"
          className="quiet"
          title="Save these flights as files for other programs"
          onClick={onExport}
        >
          Export
        </button>
      </span>
    </div>
  );
}

export const useOnMap = () => useCount(onMap);
const onMap = (viewer: ViewerApi) => viewer.onMap;

/** Which flights are on the map, see `ViewerApi.shown`. If it is not `wanted`, it is null and causes no new picture. */
export const useShown = (wanted = true) => useCount(wanted ? shown : nothing);
const shown = (viewer: ViewerApi) => viewer.shown;
const nothing = () => null;

/** `read` has to be the same function as long as it reads the same. */
function useCount<T>(read: (viewer: ViewerApi) => T): T {
  const viewer = useViewer();
  const { playing } = usePlayback();
  const [value, setValue] = useState(() => read(viewer));
  useEffect(() => {
    const show = () => setValue(read(viewer));
    show();
    if (!playing) return viewer.on('onMap', show);
    const timer = setInterval(show, CALM_MS);
    return () => clearInterval(timer);
  }, [viewer, playing, read]);
  return value;
}
