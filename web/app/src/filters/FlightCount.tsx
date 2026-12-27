import { useEffect, useRef, useState } from 'react';
import type { OpenDataset, ViewerApi } from '@visualizair/sdk';
import { count } from '../format';
import { usePlayback, useStateKey, useViewer } from '../hooks';
import { chips, clearFilters } from './filterState';

/** While the recording plays, the numbers change only this often. */
const CALM_MS = 1000;

/** "733 of 19,895 flights on the map", and how many pass the filters at any time. */
export function FlightCount({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const { playing } = usePlayback();
  const onMap = useOnMap();
  const filters = chips(useStateKey('filter'), useStateKey('altitude'), current.flights);
  const total = current.flights.length;
  const { visibleCount } = current;
  return (
    <div className="flight-count">
      <p role="status" aria-live={playing ? 'off' : undefined}>
        <strong>{count(onMap)}</strong>
        {onMap < total ? ` of ${count(total)}` : ''} flights on the map
        {filters.length > 0 && visibleCount !== onMap && (
          <span className="hint">{count(visibleCount)} pass the filters</span>
        )}
      </p>
      {filters.length > 1 && (
        <button type="button" className="quiet" onClick={() => clearFilters(viewer)}>
          Clear all
        </button>
      )}
    </div>
  );
}

export const useOnMap = () => useCount((viewer) => viewer.onMap);

/** Which flights are on the map, see `ViewerApi.shown`. */
export const useShown = () => useCount((viewer) => viewer.shown);

function useCount<T>(read: (viewer: ViewerApi) => T): T {
  const viewer = useViewer();
  const { playing } = usePlayback();
  const [value, setValue] = useState(() => read(viewer));
  const latest = useRef(read);
  useEffect(() => {
    const show = () => setValue(latest.current(viewer));
    show();
    if (!playing) return viewer.on('onMap', show);
    const timer = setInterval(show, CALM_MS);
    return () => clearInterval(timer);
  }, [viewer, playing]);
  return value;
}
