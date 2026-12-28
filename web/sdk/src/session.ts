import type { ShownAnalysis } from './plugin/types.ts';
import type {
  Camera,
  ColumnCondition,
  FlightFilter,
  PlaybackSettings,
  Range,
  TrackColor,
  ViewerState,
} from './types.ts';

const VERSION = 1;
/** Enough for every hand-drawn area and selection; a file with more is broken or hostile. */
const MAX_CORNERS = 200; // as in the server
const MAX_SELECTED = 1000;
const MAX_TEXT = 300;
const MAX_COLUMNS = 50;
const MAX_VALUES = 1000;
/** All flights of a large airport in a year. */
const MAX_FLIGHTS = 1_000_000;
const MAX_ANALYSES = 20;
/** Of the parameters of an analysis as JSON. */
const MAX_PARAMETERS = 20_000;
const MAX_LAYERS = 100;

/** The state as a saved view. */
export function sessionOf(state: ViewerState): object {
  return { version: VERSION, ...state };
}

/**
 * Reads a saved view, which may be old or from another person: every part is checked, and a part that makes no sense
 * is left out, so that the viewer uses its default there. Throws if it is no saved view at all.
 */
export function readSession(value: unknown): Partial<ViewerState> {
  if (!isObject(value)) throw new Error('This is not a saved view');
  if (typeof value.version === 'number' && value.version > VERSION) {
    throw new Error('This view was saved with a newer version of visualizAIR');
  }
  const parts: { [K in keyof ViewerState]: ViewerState[K] | undefined } = {
    dataset: typeof value.dataset === 'string' || value.dataset === null ? value.dataset : undefined,
    timeWindow: timeWindow(value.timeWindow),
    cursor: isNumber(value.cursor) || value.cursor === null ? value.cursor : undefined,
    playback: playback(value.playback),
    altitude: range(value.altitude),
    filter: filter(value.filter),
    selection: numbers(value.selection, MAX_SELECTED),
    camera: camera(value.camera),
    view: view(value.view),
    theme: oneOf(value.theme, ['auto', 'dark', 'light']),
    style: style(value.style),
    analyses: analyses(value.analyses),
    showTracks: typeof value.showTracks === 'boolean' ? value.showTracks : undefined,
  };
  const known = Object.entries(parts).filter(([, part]) => part !== undefined);
  if (known.length === 0) throw new Error('This is not a saved view');
  return Object.fromEntries(known);
}

type Json = Record<string, unknown>;

const isObject = (value: unknown): value is Json =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const isScalar = (value: unknown): value is string | number | boolean | null =>
  value === null || typeof value === 'string' || typeof value === 'boolean' || isNumber(value);
const isWithin = (value: unknown, min: number, max: number): value is number =>
  isNumber(value) && value >= min && value <= max;

function oneOf<T extends string>(value: unknown, allowed: readonly T[]): T | undefined {
  return allowed.find((entry) => entry === value);
}

function numbers(value: unknown, most: number): number[] | undefined {
  return Array.isArray(value) && value.length <= most && value.every(isNumber) ? value : undefined;
}

function timeWindow(value: unknown): [number, number] | undefined {
  const window = numbers(value, 2);
  return window?.length === 2 && window[0]! <= window[1]! ? [window[0]!, window[1]!] : undefined;
}

function playback(value: unknown): PlaybackSettings | undefined {
  if (!isObject(value)) return undefined;
  const { speed, trail } = value;
  return isWithin(speed, 0.01, 1e6) && isWithin(trail, 0, 1e9)
    ? { speed, trail, window: timeWindow(value.window) ?? null }
    : undefined;
}

function range(value: unknown): Range | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined;
  const [min, max] = value as unknown[];
  if (!(min === null || isNumber(min)) || !(max === null || isNumber(max))) return undefined;
  return min !== null && max !== null && min > max ? undefined : [min, max];
}

function camera(value: unknown): Camera | undefined {
  if (!isObject(value)) return undefined;
  const { longitude, latitude, zoom, pitch, bearing } = value;
  return isWithin(longitude, -180, 180) &&
    isWithin(latitude, -90, 90) &&
    isWithin(zoom, 0, 24) &&
    isWithin(pitch, 0, 85) &&
    isWithin(bearing, -360, 360)
    ? { longitude, latitude, zoom, pitch, bearing }
    : undefined;
}

function view(value: unknown): ViewerState['view'] | undefined {
  if (!isObject(value)) return undefined;
  const mode = oneOf(value.mode, ['2d', '3d']);
  return mode && isWithin(value.exaggeration, 0, 100)
    ? { mode, exaggeration: value.exaggeration }
    : undefined;
}

function filter(value: unknown): FlightFilter | undefined {
  if (!isObject(value)) return undefined;
  const columns = isObject(value.columns) ? Object.entries(value.columns).slice(0, MAX_COLUMNS) : [];
  return {
    text: typeof value.text === 'string' ? value.text.slice(0, MAX_TEXT) : '',
    columns: Object.fromEntries(
      columns.flatMap(([name, entry]) => {
        const checked = condition(entry);
        return checked ? [[name, checked]] : [];
      }),
    ),
    area: area(value.area),
    flights: flights(value.flights),
  };
}

function condition(value: unknown): ColumnCondition | undefined {
  if (!isObject(value)) return undefined;
  if (Array.isArray(value.in))
    return value.in.length <= MAX_VALUES && value.in.every(isScalar) ? { in: value.in } : undefined;
  const { min, max } = value;
  if (!isNumber(min) && !isNumber(max)) return undefined;
  return { ...(isNumber(min) && { min }), ...(isNumber(max) && { max }) };
}

function area(value: unknown): FlightFilter['area'] {
  if (!isObject(value) || !Array.isArray(value.polygon)) return null;
  const polygon = value.polygon as unknown[];
  const corners = polygon.map((corner) => numbers(corner, 2)).filter((corner) => corner?.length === 2);
  if (corners.length !== polygon.length || corners.length < 3 || corners.length > MAX_CORNERS) return null;
  return { polygon: corners as [number, number][] };
}

function flights(value: unknown): FlightFilter['flights'] {
  if (!isObject(value) || typeof value.version !== 'string') return null;
  const ids = numbers(value.ids, MAX_FLIGHTS);
  if (!ids) return null;
  return {
    ids,
    label: typeof value.label === 'string' ? value.label.slice(0, MAX_TEXT) : '',
    version: value.version,
    ...(isAnalysisName(value.from) && { from: value.from }),
  };
}

/** "density.map" */
const isAnalysisName = (value: unknown): value is string =>
  typeof value === 'string' && value.length <= MAX_TEXT && /^[\w-]+\.[\w-]+$/.test(value);

function analyses(value: unknown): ShownAnalysis[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const known = value.slice(0, MAX_ANALYSES).flatMap((entry): ShownAnalysis[] => {
    if (!isObject(entry) || !isAnalysisName(entry.analysis)) return [];
    // The server checks the parameters themselves.
    const { params } = entry;
    if (!isObject(params) || JSON.stringify(params).length > MAX_PARAMETERS) return [];
    const { analysis, follow } = entry;
    return [{ analysis, params, follow: follow === true, layers: layerChanges(entry.layers) }];
  });
  // Each one is shown once.
  return known.filter((entry, i) => known.findIndex(({ analysis }) => analysis === entry.analysis) === i);
}

function layerChanges(value: unknown): ShownAnalysis['layers'] {
  const layers = isObject(value) ? Object.entries(value).slice(0, MAX_LAYERS) : [];
  return Object.fromEntries(
    layers.flatMap(([id, change]) => {
      if (!isObject(change)) return [];
      const { visible, opacity } = change;
      const checked = {
        ...(typeof visible === 'boolean' && { visible }),
        ...(isWithin(opacity, 0, 1) && { opacity }),
      };
      return [[id, checked]];
    }),
  );
}

function style(value: unknown): ViewerState['style'] | undefined {
  if (!isObject(value)) return undefined;
  const color = trackColor(value.color);
  return {
    ...(color !== undefined && { color }),
    ...(isWithin(value.width, 0, 100) && { width: value.width }),
    ...((value.opacity === 'auto' || isWithin(value.opacity, 0, 1)) && { opacity: value.opacity }),
  };
}

function trackColor(value: unknown): TrackColor | undefined {
  if (typeof value === 'string') return value;
  if (!isObject(value) || typeof value.by !== 'string') return undefined;
  const { by, scale, values, other } = value;
  const texts = isObject(values)
    ? Object.fromEntries(
        Object.entries(values).filter((entry): entry is [string, string] => typeof entry[1] === 'string'),
      )
    : undefined;
  return {
    by,
    ...(typeof scale === 'string' && { scale }),
    ...(texts && { values: texts }),
    ...(typeof other === 'string' && { other }),
  };
}
