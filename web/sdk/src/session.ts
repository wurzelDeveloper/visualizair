import { DEFAULT_AERO, POINT_KINDS, PROCEDURE_KINDS } from './aero/kinds.ts';
import type { AeroView, AirspaceRef, ProcedureRef } from './aero/types.ts';
import { ownerOf } from './plugin/names.ts';
import type { ShownAnalysis } from './plugin/types.ts';
import type {
  Camera,
  ColumnCondition,
  FlightFilter,
  PlaybackSettings,
  Range,
  RecurringTime,
  TrackColor,
  ViewerState,
} from './types.ts';
import type { GeneralKey } from './state.ts';
import { effective, zoneName } from './recurring.ts';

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
/** Of aeronautical data: countries, kinds of airspaces. */
const MAX_SETS = 200;
const DAY = 86400;

/** The state as a saved view. */
export function sessionOf(state: Partial<ViewerState>): Record<string, unknown> {
  return { version: VERSION, ...state };
}

/**
 * The state in two saved views: `general` stays when another recording is opened, and `state` belongs to the open one. Speed
 * and trail of the playback are general, and its window is not.
 */
export function splitSession(
  state: Readonly<ViewerState>,
): Record<'general' | 'state', Record<string, unknown>> {
  const { dataset: _dataset, view, theme, style, aero, ...own } = state;
  const general: Pick<ViewerState, GeneralKey | 'playback'> = {
    ...{ view, theme, style, aero, playback: { ...own.playback, window: null } },
  };
  return { general: sessionOf(general), state: sessionOf(own) };
}

/** `general` of `splitSession`. Unlike `readSession` it never throws: what cannot be read was not kept. */
export function readGeneral(value: unknown): Partial<Pick<ViewerState, GeneralKey | 'playback'>> {
  const { view, theme, style, aero, playback } = readIfPossible(value);
  return {
    ...(view && { view }),
    ...(theme && { theme }),
    ...(style && { style }),
    ...(aero && { aero }),
    ...(playback && { playback: { ...playback, window: null } }),
  };
}

/** `state` of `splitSession`, for `openDataset` or `exploreAirspace`. `now`: speed and trail, which are not taken from it. */
export function readState(
  value: unknown,
  now: Pick<PlaybackSettings, 'speed' | 'trail'>,
): Partial<Omit<ViewerState, 'dataset' | GeneralKey>> {
  const kept = readIfPossible(value);
  const { dataset: _dataset, view: _view, theme: _theme, style: _style, aero: _aero, ...own } = kept;
  const { speed, trail } = now;
  return { ...own, ...(own.playback && { playback: { speed, trail, window: own.playback.window } }) };
}

function readIfPossible(value: unknown): Partial<ViewerState> {
  try {
    return readSession(value);
  } catch {
    return {};
  }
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
    recurring: value.recurring === null ? null : recurring(value.recurring),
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
    aero: aero(value.aero),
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

function recurring(value: unknown): RecurringTime | null | undefined {
  if (!isObject(value)) return undefined;
  const zone = isText(value.zone) ? zoneName(value.zone) : null;
  if (zone === null) return undefined;
  const days = value.days === null ? null : numbers(value.days, 7);
  // Without any day nothing would be left of the recording.
  if (days === undefined || days?.length === 0) return undefined;
  if (days?.some((day) => !Number.isInteger(day) || day < 0 || day > 6)) return undefined;
  const [from, to] = [value.from, value.to];
  if (!(from === null || (isWithin(from, 0, DAY) && from < DAY)) || !(to === null || isWithin(to, 0, DAY)))
    return undefined;
  return effective({ days: days && [...new Set(days)].sort(), from, to, zone });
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
  return {
    text: typeof value.text === 'string' ? value.text.slice(0, MAX_TEXT) : '',
    columns: conditions(value.columns),
    attributes: attributes(value.attributes),
    area: area(value.area),
    flights: flights(value.flights),
  };
}

function conditions(value: unknown): Record<string, ColumnCondition> {
  const columns = isObject(value) ? Object.entries(value).slice(0, MAX_COLUMNS) : [];
  return Object.fromEntries(
    columns.flatMap(([name, entry]) => {
      const checked = condition(entry);
      return checked ? [[name, checked]] : [];
    }),
  );
}

function attributes(value: unknown): FlightFilter['attributes'] {
  const tables = isObject(value) ? Object.entries(value).slice(0, MAX_COLUMNS) : [];
  return Object.fromEntries(
    tables.flatMap(([name, entry]): [string, FlightFilter['attributes'][string]][] => {
      if (ownerOf(name) === null || !isObject(entry)) return [];
      if (entry.none === true) return [[name, { none: true }]];
      const columns = conditions(entry.columns);
      // If none of its conditions can be read, the filter is a different one and better left out.
      const isBroken =
        Object.keys(columns).length === 0 && isObject(entry.columns) && Object.keys(entry.columns).length > 0;
      return isBroken || !isObject(entry.columns) ? [] : [[name, { columns }]];
    }),
  );
}

function condition(value: unknown): ColumnCondition | undefined {
  if (!isObject(value)) return undefined;
  if (Array.isArray(value.in))
    return value.in.length <= MAX_VALUES && value.in.every(isScalar) ? { in: value.in } : undefined;
  // Cut off, a text would find something else.
  if (typeof value.match === 'string')
    return value.match !== '' && value.match.length <= MAX_TEXT ? { match: value.match } : undefined;
  const { min, max } = value;
  if (!isNumber(min) && !isNumber(max)) return undefined;
  return { ...(isNumber(min) && { min }), ...(isNumber(max) && { max }) };
}

function area(value: unknown): FlightFilter['area'] {
  if (!isObject(value)) return null;
  if (value.airspace !== undefined) {
    const ref = airspace(value.airspace);
    return ref && { airspace: ref };
  }
  if (!Array.isArray(value.polygon)) return null;
  const polygon = value.polygon as unknown[];
  const corners = polygon.map((corner) => numbers(corner, 2)).filter((corner) => corner?.length === 2);
  if (corners.length !== polygon.length || corners.length < 3 || corners.length > MAX_CORNERS) return null;
  return { polygon: corners as [number, number][] };
}

function airspace(value: unknown): AirspaceRef | null {
  if (!isObject(value) || !isText(value.set) || !isText(value.uid)) return null;
  return {
    ...{ set: value.set, uid: value.uid, name: isText(value.name) ? value.name : value.uid },
    ...(isText(value.matchKey) && { matchKey: value.matchKey }),
  };
}

function aero(value: unknown): AeroView | undefined {
  if (!isObject(value)) return undefined;
  const switches = ['airspaces', 'labels', 'airports', 'runways', 'navaids', 'points'] as const;
  if (switches.some((name) => typeof value[name] !== 'boolean')) return undefined;
  const texts = (list: unknown, most = MAX_SETS): string[] | null =>
    Array.isArray(list) && list.length <= most && list.every(isText) ? list : null;
  /** The known ones of a list. null: there is no list, or nothing in it is known. */
  const known = <T extends string>(list: unknown, all: readonly T[]): T[] | null => {
    const found = all.filter((entry) => texts(list)?.includes(entry));
    return found.length > 0 || (Array.isArray(list) && list.length === 0) ? found : null;
  };
  const { classes, selected } = value;
  const isClasses =
    Array.isArray(classes) && classes.every((entry) => entry === null || /^[A-G]$/.test(String(entry)));
  return {
    ...(Object.fromEntries(switches.map((name) => [name, value[name]])) as Pick<
      AeroView,
      (typeof switches)[number]
    >),
    ...{ sets: texts(value.sets) ?? [], kinds: texts(value.kinds) },
    ...{ classes: isClasses ? (classes as (string | null)[]) : null, selected: airspace(selected) },
    // Views from before there were procedures do not have the rest.
    pointKinds: known(value.pointKinds, POINT_KINDS),
    procedures: typeof value.procedures === 'boolean' ? value.procedures : DEFAULT_AERO.procedures,
    procedureKinds: known(value.procedureKinds, PROCEDURE_KINDS),
    procedureAirports: texts(value.procedureAirports, MAX_VALUES),
    procedureRunways: texts(value.procedureRunways, MAX_VALUES),
    selectedProcedure: procedure(value.selectedProcedure),
  };
}

function procedure(value: unknown): ProcedureRef | null {
  if (!isObject(value) || !isText(value.set) || !isText(value.uid)) return null;
  return { set: value.set, uid: value.uid, name: isText(value.name) ? value.name : value.uid };
}

function flights(value: unknown): FlightFilter['flights'] {
  if (!isObject(value) || typeof value.version !== 'string') return null;
  const ids = numbers(value.ids, MAX_FLIGHTS);
  if (!ids) return null;
  return {
    ids,
    label: typeof value.label === 'string' ? value.label.slice(0, MAX_TEXT) : '',
    version: value.version,
    ...(isPluginPart(value.from) && { from: value.from }),
  };
}

const isText = (value: unknown): value is string => typeof value === 'string' && value.length <= MAX_TEXT;

/** "density.map" */
const isPluginPart = (value: unknown): value is string =>
  typeof value === 'string' && ownerOf(value) === 'plugin';

function analyses(value: unknown): ShownAnalysis[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const known = value.slice(0, MAX_ANALYSES).flatMap((entry): ShownAnalysis[] => {
    if (!isObject(entry) || !isPluginPart(entry.analysis)) return [];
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
