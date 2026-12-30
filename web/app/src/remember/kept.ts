import {
  equal,
  leavesOut,
  readSession,
  splitSession,
  type DatasetDetail,
  type DatasetSummary,
  type LastOpened,
  type OpenDataset,
  type ViewerState,
} from '@visualizair/sdk';
import { AIRSPACE, placeInAddress } from '../reload';
import { clock, shortDate } from '../time';

/** The server takes 1 MB. */
const MOST_BYTES = 1024 * 1024;
/** More flights than this need more than that, so nobody has to write them down to find out. */
const MOST_FLIGHTS = 200_000;
/** In the kept state: the list of chosen flights is missing because it was too long. */
const LONG_LIST = 'longListOfFlights';
/** In the kept state: first and last moment of the recording. Another one of the same name may take its place. */
const PERIOD = 'period';

type Period = Pick<DatasetDetail, 'start' | 'end'>;
type Json = Record<string, unknown>;

/** Lists of flights that are known to be too long: measuring one again with every change would take time from the map. */
const tooLong = new WeakSet<object>();

/** What the server is to keep. A list of flights that does not fit is left out and noted. */
export function toKeep(
  view: Readonly<ViewerState>,
  recording: Period | null,
): { general: Json; state: Json } {
  const { filter } = view;
  const { flights } = filter;
  const whole = () => split(view, recording);
  if (!flights) return whole();
  if (flights.ids.length <= MOST_FLIGHTS && !tooLong.has(flights)) {
    const parts = whole();
    if (bytesOf({ dataset: view.dataset, ...parts }) <= MOST_BYTES) return parts;
    tooLong.add(flights);
  }
  const { general, state } = split({ ...view, filter: { ...filter, flights: null } }, recording);
  return { general, state: { ...state, [LONG_LIST]: true } };
}

/** All times of a recording are not written down as numbers, because it may have more the next time. */
function split(view: Readonly<ViewerState>, recording: Period | null): { general: Json; state: Json } {
  const { general, state } = splitSession(view);
  if (!recording) return { general, state };
  const { timeWindow, playback } = forNewFiles(view, recording);
  const { timeWindow: _numbers, ...rest } = state;
  return {
    general,
    state: {
      ...rest,
      ...(timeWindow && { timeWindow }),
      playback,
      [PERIOD]: [recording.start, recording.end],
    },
  };
}

/** The view for the same recording with new files. If it showed all times, it shows all of them again. */
export function forNewFiles(view: Readonly<ViewerState>, { start, end }: Period): Partial<ViewerState> {
  const isAll = (window: unknown) => equal(window, [start, end]);
  const { timeWindow, ...rest } = view;
  const { cursor, playback } = view;
  return {
    ...rest,
    // In playback it is the trail.
    ...((cursor !== null || !isAll(timeWindow)) && { timeWindow }),
    playback: isAll(playback.window) ? { ...playback, window: null } : playback,
  };
}

export const bytesOf = (value: unknown): number => new TextEncoder().encode(JSON.stringify(value)).length;

/** Which of the two parts has changed. Speed and trail of the playback are in both, and count for `general`. */
export function changesOf(
  before: Readonly<ViewerState>,
  now: Readonly<ViewerState>,
): { general: boolean; state: boolean } {
  const [old, next] = [splitSession(before), splitSession(now)];
  const own = ({ state }: { state: Json }, { playback }: Readonly<ViewerState>) => ({
    ...state,
    playback: playback.window,
  });
  return {
    general: !equal(old.general, next.general),
    state: !equal(own(old, before), own(next, now)),
  };
}

export const hadLongList = (kept: Json | null): boolean => kept?.[LONG_LIST] === true;

/** Whether the recording has other times than when this was kept. Its place on the map may be another one, too. */
export function hasOtherTimes(kept: Json | null, { start, end }: Period): boolean {
  return Array.isArray(kept?.[PERIOD]) && !equal(kept[PERIOD], [start, end]);
}

/** Tells what of the last time is in the way of seeing everything. Null if nothing is. */
export function noteOnKept(
  now: Readonly<ViewerState>,
  recording: Pick<OpenDataset, 'detail'> | null,
  kept: { state: Partial<ViewerState>; hadLongList: boolean },
): { text: string; leavesOut: boolean } | null {
  const { cursor, showTracks, analyses } = now;
  const isLimited = leavesOut({ ...now, showTracks: true }, recording?.detail ?? { start: 0, end: 0 });
  // A result such as the density hides the tracks by itself, and its legend says so.
  const isHidden = recording !== null && !showTracks && analyses.length === 0;
  const isListOld = kept.state.filter?.flights && !now.filter.flights;
  const text = [
    isLimited && `Continued with the ${recording ? 'filters' : 'altitude band'} of last time.`,
    cursor !== null &&
      `The playback stands where you left it, on ${shortDate(cursor)} at ${clock(cursor, false)} UTC.`,
    isHidden && 'The tracks are hidden, as you left them.',
    recording && kept.hadLongList && 'The list of chosen flights was too long to keep.',
    recording &&
      isListOld &&
      'The list of chosen flights is gone, because the recording was imported again since then.',
  ]
    .filter(Boolean)
    .join(' ');
  return text ? { text, leavesOut: isLimited || cursor !== null || isHidden } : null;
}

/**
 * What `noteOnKept` has said about `then`. As soon as somebody changes any of it, the message is out of date. The clock
 * and hidden tracks count only if it was about them: playing on, or a result that hides tracks, changes no filter.
 */
export function spokenOf(state: Readonly<ViewerState>, then: Readonly<ViewerState>): unknown {
  const { playback, timeWindow, recurring, altitude, filter, showTracks, cursor } = state;
  return [
    ...[playback.window ?? timeWindow, recurring, altitude, filter],
    ...[then.cursor !== null && cursor, then.showTracks || showTracks],
  ];
}

export type Goal = { dataset: string | null };

/**
 * What the page opens first: what its address names, then what was open last, then the first recording. `dataset` null:
 * the airspaces alone. Null: there is nothing to open.
 */
export function firstGoal(
  hash: string,
  list: readonly DatasetSummary[],
  last: Pick<LastOpened, 'place' | 'dataset'> | null,
): Goal | null {
  const wanted = placeInAddress(hash);
  if (wanted === AIRSPACE) return { dataset: null };
  const found = list.find(({ id }) => id === wanted);
  if (found) return { dataset: found.id };
  if (last?.place === 'airspace') return { dataset: null };
  const first = list.find(({ id }) => id === last?.dataset) ?? list[0];
  return first ? { dataset: first.id } : null;
}

const OLD_AERO = 'visualizair.aero';

/** What of the aeronautical data is shown was kept in the browser before the server did it. */
export function aeroOfOldVersion(): Partial<ViewerState> {
  try {
    const { aero } = readSession({ aero: JSON.parse(localStorage.getItem(OLD_AERO) ?? 'null') });
    return aero ? { aero } : {};
  } catch {
    return {}; // nothing kept, or nothing that can be read
  }
}

export function forgetOldVersion(): void {
  try {
    localStorage.removeItem(OLD_AERO);
  } catch {
    // Private windows may refuse. Then there was nothing.
  }
}
