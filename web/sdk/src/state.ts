import { DEFAULT_PLAYBACK } from './playback.ts';
import { DEFAULT_AERO } from './aero/kinds.ts';
import type {
  Camera,
  DatasetDetail,
  DatasetSummary,
  FlightFilter,
  FlightTable,
  ViewerState,
} from './types.ts';

export type Box = [west: number, south: number, east: number, north: number];

const DEFAULT_CAMERA: Camera = { longitude: 10, latitude: 50, zoom: 4, pitch: 0, bearing: 0 };
/** Tilt after switching to 3D. */
export const PITCH_3D = 50;
const NO_FILTER: FlightFilter = { text: '', columns: {}, attributes: {}, area: null, flights: null };
/** A single airport should not fill the screen with one runway. */
export const CLOSEST_FIT = 12;

/**
 * The state that belongs to a dataset. Theme, style, playback speed, 2D or 3D and the aeronautical data stay when another
 * one is opened.
 */
export function datasetDefaults(
  dataset: DatasetSummary,
  camera: Camera,
): Omit<ViewerState, 'dataset' | 'view' | 'theme' | 'style' | 'playback' | 'aero'> {
  return {
    timeWindow: [dataset.start, dataset.end],
    recurring: null,
    cursor: null,
    altitude: [null, null],
    filter: NO_FILTER,
    selection: [],
    camera,
    // A result belongs to its dataset, and tracks that somebody hid for it come back.
    analyses: [],
    showTracks: true,
  };
}

export function initialState(): ViewerState {
  return {
    dataset: null,
    timeWindow: [0, 0],
    recurring: null,
    cursor: null,
    playback: DEFAULT_PLAYBACK,
    altitude: [null, null],
    filter: NO_FILTER,
    selection: [],
    camera: DEFAULT_CAMERA,
    view: { mode: '2d', exaggeration: 10 },
    theme: 'auto',
    style: {},
    analyses: [],
    showTracks: true,
    aero: DEFAULT_AERO,
  };
}

/**
 * The parts of a saved view that fit a dataset. It may have been imported again since then, or the view may come from
 * another recording: its period is cut to that of the dataset, and flights that are gone are not selected. A list of flights
 * holds only for the files it was made from, because an import numbers the flights anew. `outside`: nothing of its period
 * is left, and the whole recording is shown instead.
 */
export function fitState(
  { dataset: _dataset, cursor = null, timeWindow, playback, selection, ...rest }: Partial<ViewerState>,
  { start, end, version }: Pick<DatasetDetail, 'start' | 'end' | 'version'>,
  flights: Pick<FlightTable, 'indexOf'>,
): { state: Partial<ViewerState>; outside: boolean } {
  const cut = (window: [number, number]): [number, number] | null =>
    window[0] <= end && window[1] >= start ? [Math.max(window[0], start), Math.min(window[1], end)] : null;
  const state: Partial<ViewerState> = { ...rest };
  if (selection) state.selection = selection.filter((flight) => flights.indexOf(flight) >= 0);
  if (rest.filter?.flights && rest.filter.flights.version !== version) {
    state.filter = { ...rest.filter, flights: null };
  }
  const inside = cursor === null ? timeWindow && cut(timeWindow) : cursor >= start && cursor <= end;
  const outside = inside === null || inside === false;
  if (timeWindow || cursor !== null) state.timeWindow = (timeWindow && cut(timeWindow)) ?? [start, end];
  if (timeWindow || cursor !== null) state.cursor = outside ? null : cursor;
  if (playback || state.cursor != null) {
    // Views from before the settings were saved: the window was the trail.
    const settings = playback ?? { ...DEFAULT_PLAYBACK, trail: cursor! - (timeWindow?.[0] ?? cursor!) };
    state.playback = {
      ...settings,
      window: state.cursor == null ? null : cut(settings.window ?? [start, end]),
    };
  }
  return { state, outside };
}

/** The map calculates with rounding, so a camera comes back from it a tiny bit different. */
export function sameCamera(a: Camera, b: Camera): boolean {
  return (Object.keys(a) as (keyof Camera)[]).every((key) => Math.abs(a[key] - b[key]) < 1e-9);
}

/** The camera that shows a box in a map of the given size in pixels, with a margin. */
export function cameraFor(box: Box | null, width: number, height: number, tilted = false): Camera {
  if (!box) return DEFAULT_CAMERA;
  const [west, south, eastRaw, north] = box;
  const east = eastRaw < west ? eastRaw + 360 : eastRaw;
  const top = mercator(north);
  const bottom = mercator(south);
  const margin = Math.min(width, height) * 0.06;
  // At zoom 0 the world, 360 degrees wide and about as high in Mercator, is 512 pixels wide.
  const zoomFor = (degrees: number, pixels: number): number =>
    Math.log2(((Math.max(pixels, 64) - 2 * margin) * 360) / (512 * Math.max(degrees, 1e-6)));
  const zoom = Math.min(zoomFor(east - west, width), zoomFor(top - bottom, height), CLOSEST_FIT);
  return {
    longitude: (((((west + east) / 2 + 180) % 360) + 360) % 360) - 180,
    latitude: fromMercator((top + bottom) / 2),
    zoom: Math.max(zoom, 0),
    pitch: tilted ? PITCH_3D : 0,
    bearing: 0,
  };
}

const LIMIT = 85.051129;
const RADIANS = Math.PI / 180;

function mercator(latitude: number): number {
  const angle = Math.min(Math.max(latitude, -LIMIT), LIMIT) * RADIANS;
  return Math.log(Math.tan(Math.PI / 4 + angle / 2)) / RADIANS;
}

function fromMercator(y: number): number {
  return (2 * Math.atan(Math.exp(y * RADIANS)) - Math.PI / 2) / RADIANS;
}
