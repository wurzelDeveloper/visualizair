import { isInPeriods, type OpenDataset, type ViewerApi } from '@visualizair/sdk';
import { clearFilters } from '../filters/filterState';
import { useOnMap } from '../filters/FlightCount';
import { usePlayback, useSelect, useStateKey, useViewer } from '../hooks';
import { chosenWindow, isInGap, nextWindow } from '../timeline/window';

type Reason = 'recording' | 'filters' | 'gap' | 'time' | 'recurring' | 'altitude' | 'hidden';

/** Says why there is no flight on the map, and offers the way out. */
export function EmptyMap({ current, loading }: { current: OpenDataset; loading: boolean }) {
  const viewer = useViewer();
  const onMap = useOnMap();
  const { active } = usePlayback();
  // Renders again when they change; `whyEmpty` reads the values.
  useSelect('timeWindow', ({ timeWindow }) => (active ? '' : timeWindow.join()));
  useStateKey('recurring');
  if (onMap > 0 || active || loading || current.searching) return null;
  const reason = whyEmpty(current, viewer);
  const next = reason === 'time' || reason === 'gap' ? nextFlights(current, viewer) : null;
  const { start, end } = current.detail;
  return (
    <div className="empty-map" role="status">
      <p>{TEXTS[reason]}</p>
      {reason === 'filters' && (
        <button type="button" onClick={() => clearFilters(viewer)}>
          Clear the filters
        </button>
      )}
      {reason === 'altitude' && (
        <button type="button" onClick={() => viewer.store.set({ altitude: [null, null] })}>
          Remove the altitude band
        </button>
      )}
      {reason === 'recurring' && (
        <button type="button" onClick={() => viewer.store.set({ recurring: null })}>
          Remove weekday and time
        </button>
      )}
      {next && (
        <button type="button" onClick={() => viewer.store.set({ timeWindow: next })}>
          Go to the nearest flights
        </button>
      )}
      {(reason === 'time' || reason === 'gap') && (
        <button type="button" onClick={() => viewer.store.set({ timeWindow: [start, end] })}>
          Whole recording
        </button>
      )}
    </div>
  );
}

const TEXTS: Record<Reason, string> = {
  recording: 'This recording has no flights.',
  filters: 'No flight passes the filters.',
  gap: 'The source delivered no data at this time.',
  time: 'No flight is in the time window, or none that passes the filters.',
  recurring: 'No flight is there on these weekdays and at these times.',
  altitude: 'No flight is inside the altitude band at this time.',
  hidden: 'The flights of this time were not received in it, or rules of the style file hide them.',
};

function whyEmpty(current: OpenDataset, viewer: ViewerApi): Reason {
  const { flights, visible, visibleCount } = current;
  if (flights.length === 0) return 'recording';
  if (visibleCount === 0) return 'filters';
  const [from, to] = chosenWindow(viewer.store.get());
  const starts = flights.column('start') as Float64Array;
  const ends = flights.column('end') as Float64Array;
  if (!visible.some((passes, i) => passes === 1 && starts[i]! <= to && ends[i]! >= from))
    return isInGap(current, from) && isInGap(current, to - 1) ? 'gap' : 'time';
  const { altitude } = viewer.store.get();
  const isLeftOut = (passes: number, i: number) => {
    const [first, last] = [Math.max(from, starts[i]!), Math.min(to, ends[i]!)];
    return passes === 0 || first > last || !isInPeriods(viewer.periods, first, last);
  };
  if (viewer.periods && visible.every(isLeftOut)) return 'recurring';
  return altitude[0] !== null || altitude[1] !== null ? 'altitude' : 'hidden';
}

function nextFlights({ detail, flights, visible }: OpenDataset, viewer: ViewerApi) {
  return nextWindow(
    chosenWindow(viewer.store.get()),
    [detail.start, detail.end],
    flights.column('start') as Float64Array,
    flights.column('end') as Float64Array,
    visible,
  );
}
