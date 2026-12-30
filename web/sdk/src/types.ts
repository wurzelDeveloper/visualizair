/**
 * The types shared by the track layer, the SDK and the page.
 *
 * Units: SI everywhere (metres, metres per second), times in seconds since 1970 UTC. Only the text shown to the user
 * is in feet, knots and feet per minute.
 */
import type { Table } from 'apache-arrow';
import type { Level } from '@visualizair/tracks';
import type { AeroApi, AeroView, AirspaceRef, Procedure } from './aero/types.ts';
import type { FlightLabelsApi } from './flightLabels/types.ts';
import type {
  AnalysesApi,
  AttributesApi,
  Job,
  JobsApi,
  PluginsApi,
  ResultHover,
  ShownAnalysis,
} from './plugin/types.ts';

export type { Level, TrackChunk } from '@visualizair/tracks';

// ---------------------------------------------------------------- server answers

export interface DatasetSummary {
  /** Name in addresses: letters, digits, dash, underscore, dot. */
  id: string;
  title: string;
  /** First and last flight time, seconds since 1970. */
  start: number;
  end: number;
  flights: number;
  /** west, south, east, north; null if the dataset has no plausible position. */
  box: [number, number, number, number] | null;
  sources: SourceInfo[];
}

export interface SourceInfo {
  name: string | null;
  licence: string | null;
  attribution: string | null;
  url: string | null;
}

export interface DatasetDetail extends DatasetSummary {
  /** Changes whenever the files change. */
  version: string;
  points: Record<Level, number>;
  chunks: ChunkInfo[];
  /** Hours in which the source delivered nothing: [start, end) in seconds since 1970, merged. */
  gaps: [number, number][];
  /** Columns of the flight table that the source added, e.g. "classification". */
  extraFlightColumns: string[];
  manifest: Record<string, unknown>;
}

/** The unit of loading: all flights that start in one hour, or on one UTC day. */
export interface ChunkInfo {
  /** "2026-09-18/07" or "2026-09-18/all"; part of the address of the chunk. */
  key: string;
  /** Times relative to this are stored in the chunk. */
  epoch: number;
  /** First and last time of any flight in it. */
  start: number;
  end: number;
  /** Half-open range of flight indices. */
  firstFlight: number;
  endFlight: number;
  /** Upper bounds, because implausible rows are counted. */
  points: Record<Level, number>;
}

/** What was open on this computer when somebody used the program last. All but `run` is null if nothing is known. */
export interface LastOpened {
  /** Another one with every start of the server, which may then show other folders. */
  run: string;
  /** "airspace": the aeronautical data alone, without a recording. */
  place: 'recording' | 'airspace' | null;
  /** Null also for a recording that is not served now. */
  dataset: string | null;
  /** What `splitSession` gave, for `readGeneral`. */
  general: Record<string, unknown> | null;
}

/** What is kept for the next start. Null for `general` or `state`: nothing has changed, and what is kept of it stays. */
export interface LastView {
  /** Null for the aeronautical data alone. */
  dataset: string | null;
  general: Record<string, unknown> | null;
  state: Record<string, unknown> | null;
  /** Of the recording, as in its `DatasetDetail`. If its files are others by now, the server answers with 409. */
  version?: string | null;
}

// ---------------------------------------------------------------- state

export type Range = [min: number | null, max: number | null];

export type ColumnCondition =
  /** One of these values; null stands for "no value". */
  | { in: (string | number | boolean | null)[] }
  /** Numbers, and moments in seconds since 1970. Both ends belong to it. */
  | { min?: number; max?: number }
  /**
   * Texts that contain this one, whatever the case. With `*` it describes the whole value: "dlh*" are those that start with
   * "dlh". Spaces belong to it. Neither numbers nor "no value" ever match.
   */
  | { match: string };

export interface FlightFilter {
  /** Searched in callsign, registration, address, type. Words are combined with "and"; `*` stands for any text. */
  text: string;
  columns: Record<string, ColumnCondition>;
  /** Flights that cross this area. A closed ring is not repeated: the last corner connects to the first. */
  area: { polygon: [lon: number, lat: number][] } | { airspace: AirspaceRef } | null;
  /**
   * By name of the table: "airports.runways" of a plugin, "points.squawk" of the positions, "labels.<set>.<column>". A
   * flight passes if one of its rows meets all conditions: "landing"
   * and "25L" have to belong to the same movement. `none`: flights without any row.
   */
  attributes: Record<string, { columns: Record<string, ColumnCondition> } | { none: true }>;
  /**
   * Only these, for example the arrivals of one airport from a result. `version` is that of the dataset, because another
   * import numbers its flights anew. `from` is the analysis whose table they were chosen in ("airports.movements"): it
   * goes on counting all flights, or its other rows would disappear.
   */
  flights: { ids: number[]; label: string; version: string; from?: string } | null;
}

/** Hours and weekdays that count, again and again: weekday mornings, nights. */
export interface RecurringTime {
  /** 0 = Monday to 6 = Sunday, the day on which the span begins; null: every day. */
  days: number[] | null;
  /**
   * Seconds since midnight on the clock of `zone`. `from` belongs to the span, `to` does not. With `from` after `to` it
   * goes over midnight. Both null: the whole day.
   */
  from: number | null;
  to: number | null;
  /** "UTC" or a name such as "Europe/Berlin", with its summer time. */
  zone: string;
}

/** The time limits for things that happen in one moment, such as a landing. */
export interface Moments {
  /** Seconds since 1970, both included; infinite where nothing is cut off. */
  start: number;
  end: number;
  /** As `ViewerApi.periods`. */
  periods: Float64Array | null;
}

export interface Camera {
  longitude: number;
  latitude: number;
  zoom: number;
  pitch: number;
  bearing: number;
}

/** What `color` in the style can be: one colour, a value along the track, or a column of the flight table. */
export type TrackColor =
  | string
  | { by: TrackVariable; scale?: string }
  | { by: string; scale?: string; values?: Record<string, string>; other?: string };
export type TrackVariable = 'altitude' | 'speed' | 'vertical_rate' | 'time';

/** Changes made with the controls of the page. They beat the plain values of the style file, but not its rules. */
export interface StyleOverrides {
  color?: TrackColor;
  width?: number;
  opacity?: TrackOpacity;
}

/** "auto": fainter the more flights are on the map, see `autoOpacity`. */
export type TrackOpacity = number | 'auto';

export interface PlaybackSettings {
  /** Recorded seconds per real second. */
  speed: number;
  /** Length of the visible trail in recorded seconds. */
  trail: number;
  /** The time window from before playback, which comes back at its end; null outside playback. */
  window: [number, number] | null;
}

/** Everything that makes up a view. Plain JSON: saving it gives a session. */
export interface ViewerState {
  dataset: string | null;
  /** Only points inside are drawn. */
  timeWindow: [number, number];
  /** Only points at these times are drawn, inside the time window. null: all. */
  recurring: RecurringTime | null;
  /** The moment at which aircraft are drawn as markers; null outside playback. */
  cursor: number | null;
  playback: PlaybackSettings;
  /** Metres. Points without altitude are hidden as soon as one end is set. */
  altitude: Range;
  filter: FlightFilter;
  /** flight_id of the selected flights, the most recent last. */
  selection: number[];
  camera: Camera;
  view: { mode: '2d' | '3d'; exaggeration: number };
  theme: 'auto' | 'dark' | 'light';
  style: StyleOverrides;
  /** Analyses whose results are shown, the newest first. */
  analyses: ShownAnalysis[];
  /** False hides all tracks but the selected ones, for example to see a density map. The filters stay as they are. */
  showTracks: boolean;
  aero: AeroView;
}

// ---------------------------------------------------------------- style

export type Rgb = [number, number, number];

/** The style after Python has checked and merged it, for one mode (dark or light). Colours are "#rrggbb". */
export interface ResolvedStyle {
  palette: Record<string, string>;
  page: Record<string, string | number>;
  scales: Record<string, ResolvedScale>;
  tracks: {
    color: TrackColor;
    width: number;
    opacity: TrackOpacity;
    /** All other flights while something is selected; multiplied with the opacity. */
    dimmed: { opacity: number };
    selected: { color: string; width: number; opacity: number; casing: string; casing_width: number };
    marker: { size: number; opacity: number; outline: string };
    rules: TrackRule[];
  };
  basemap: Record<string, string | number>;
  /** By group of kinds ("controlled"), and `line_width`, `fill_opacity`, `label_size` for all. */
  airspaces: { groups: Record<string, string>; line_width: number; fill_opacity: number; label_size: number };
  /** By kind ("sid"), and the rest for all. */
  procedures: { kinds: Record<string, string>; line_width: number; opacity: number; label_size: number };
  /** Settings of the plugins, by plugin id. */
  plugins: Record<string, Record<string, string | number | boolean>>;
}

export interface ResolvedScale {
  type: 'linear' | 'log';
  /** In the SI unit of the variable; null: the range of the data. */
  domain: [number, number] | null;
  /** What the legend shows: value in SI × factor = value in this unit. */
  unit: string;
  factor: number;
  /** 256 colours. */
  colors: string[];
  missing: string;
}

/** What the legend has to show. All texts are plain text; never insert them as HTML. */
export interface LegendModel {
  /** The variable or column that gives the colour; null if all tracks have one colour. */
  by: string | null;
  title: string;
  /** Unit of the tick labels; empty if there is none. */
  unit: string;
  /** A bar of 256 colours, for numbers. */
  ramp: { colors: string[]; ticks: LegendTick[] } | null;
  /** One line per colour, for values of a column or a single colour. */
  entries: LegendEntry[];
  /** For flights or points without a value. */
  missing: LegendEntry | null;
  /** The rules that apply to at least one flight of the recording, in the order of the file. */
  rules: LegendEntry[];
}

/** Colours that come from something else than the flights themselves, such as labels. */
export interface FlightPaint {
  /** What `StyleOverrides` name as the source of the colour. */
  by: string;
  /** 0xrrggbb by flight index. */
  colors: Int32Array;
  legend(visible: Uint8Array | null): Omit<LegendModel, 'rules'>;
}

export interface LegendEntry {
  label: string;
  /** Null if a rule changes only the opacity or hides flights. */
  color: string | null;
  /** Of the flights that were passed to `legend` as visible; null if not counted. */
  count: number | null;
  hidden: boolean;
}

export interface LegendTick {
  /** 0 is the first colour, 1 the last. */
  at: number;
  label: string;
}

export interface TrackRule {
  when: Record<string, RuleCondition>;
  color?: string;
  opacity?: number;
  show?: false;
}
export type RuleScalar = string | number | boolean;
export type RuleCondition = RuleScalar | RuleScalar[] | { min?: number; max?: number };

export interface StyleProblem {
  line: number | null;
  /** "tracks.rules.2.when.callsing" */
  path: string;
  message: string;
  severity: 'error' | 'note';
  /** Set if the message is about a flight column the engine does not know; the open dataset may have it. */
  column?: string;
}

export interface StyleAnswer {
  /** Path of the user's file, null if there is none. */
  file: string | null;
  version: string;
  dark: ResolvedStyle;
  light: ResolvedStyle;
  /** With errors, `dark` and `light` are the last working style, or the built-in one. */
  problems: StyleProblem[];
}

// ---------------------------------------------------------------- loaded data

/**
 * The flight table. Row number = flight index, as used in the track chunks. Every number is a JavaScript number,
 * `start` and `end` are seconds since 1970, `callsigns` is how many callsigns the flight used.
 */
export interface FlightTable {
  readonly length: number;
  readonly table: Table;
  /** Column names in display order. */
  readonly columns: string[];
  indexOf(flightId: number): number;
  idOf(index: number): number;
  value(column: string, index: number): string | number | boolean | null;
  /** Fast access for whole-table loops. Numbers as typed array with NaN for missing; other types as plain array. */
  column(name: string): Float64Array | Float32Array | Int32Array | (string | boolean | null)[] | null;
  /** For numbers that are moments in seconds since 1970: "date" if the source gave only the day. */
  kind(name: string): 'time' | 'date' | null;
}

/** When flights are in the air and received: neither time on the ground nor holes. One row per stretch, by flight. */
export interface Airborne {
  /** Flight index. */
  flight: Int32Array;
  /** Seconds since 1970. */
  start: Float64Array;
  end: Float64Array;
  /** Metres at the end of the stretch, NaN if unknown. */
  altitudeEnd: Float32Array;
}

/** One flight with all points and all columns of the raw level, column by column. Times are seconds since 1970. */
export interface FlightDetail {
  id: number;
  length: number;
  columns: Record<string, ArrayLike<number | string | boolean | null>>;
  /** Columns of numbers that are moments, as in `FlightTable.kind`. */
  kinds: Record<string, 'time' | 'date'>;
}

export interface LoadProgress {
  /** Chunks on the map, by level, and points drawn at most. */
  loaded: Record<Level, number>;
  points: number;
  /** 0 to 1; 1 when everything that fits the budget is there. */
  fraction: number;
  /** True if part of the period had to be left out or stays coarse because of the budget. */
  limited: boolean;
  error: string | null;
}

// ---------------------------------------------------------------- interfaces between SDK and page

export interface Store<S extends object> {
  get(): Readonly<S>;
  /** Merges `patch`. Subscribers are called once, after all changes, and only for keys whose value really differs. */
  set(patch: Partial<S>): void;
  /** Without keys: every change. Returns the function that ends the subscription. */
  subscribe(
    keys: (keyof S)[] | null,
    listener: (state: Readonly<S>, changed: ReadonlySet<keyof S>) => void,
  ): () => void;
}

export interface Playback {
  readonly playing: boolean;
  /** Both are also in the state, as `playback`. */
  speed: number;
  trail: number;
  /** Starts at the beginning of the time window; after the end of the recording, there again. */
  play(): void;
  pause(): void;
  /** Ends playback mode: no cursor, the time window from before returns. */
  stop(): void;
  /** Called for every drawn frame, so it must be cheap: no React state here. */
  onTick(listener: (cursor: number) => void): () => void;
  /** Called when playing, speed or trail change. */
  onChange(listener: () => void): () => void;
}

/** What is loaded for the open dataset. A new object whenever one of the fields changes. */
export interface OpenDataset {
  detail: DatasetDetail;
  flights: FlightTable;
  /**
   * 1 = passes the filters (text, columns, attributes, area, altitude band), per flight index. Time window and recurring
   * times play a part only for the area, which keeps the flights that cross it within them and the band, and for
   * attributes with a moment, see `ColumnInfo.event`.
   */
  visible: Uint8Array;
  visibleCount: number;
  /** flight_id of the flights that cross the area of the filter, null without one. Lets the page count facets. */
  areaIds: ArrayLike<number> | null;
  /**
   * Why nobody knows which flights cross the area, for example because its airspace is gone; else null. The area then hides
   * nothing, and no analysis starts.
   */
  areaProblem: string | null;
  /** The server still looks for the flights in the area. Until then `areaIds` is the answer to an older question. */
  searching: boolean;
  /**
   * Names of the attributes that the filter needs and that are still on their way. Until then their conditions hide
   * nothing, or what they hid before the table went out of date, and no analysis starts. Why one could not be loaded says `viewer.attributes.state`.
   */
  loadingAttributes: readonly string[];
  /** Null until it has been loaded, which happens after the dataset is shown. */
  airborne: Airborne | null;
}

export interface ViewerEvents {
  /** Another recording is open; null: it was closed, and none is open now. */
  dataset: OpenDataset | null;
  /** What the map shows has become this, see `ViewerApi.place`. After `dataset`. */
  place: 'recording' | 'airspace';
  /** After the filter changed: `visible` is new. */
  filtered: OpenDataset;
  progress: LoadProgress;
  /** How many flights are on the map, after others came to it or left it. */
  onMap: number;
  /**
   * Somebody asks what is at a place: a click on the map that hit no flight, no result and nothing of a plugin, or a click
   * with the right button anywhere, because in dense traffic there is a flight everywhere. Procedures at the place come
   * from `aero.proceduresAt`, and airspaces from `aero.at`.
   */
  click: { x: number; y: number; longitude: number; latitude: number };
  /** Flight index under the pointer, in pixels of the map element. */
  hover: { index: number; x: number; y: number } | null;
  /** Row of a result under the pointer. Never at the same time as a flight. */
  resultHover: ResultHover | null;
  /** Published procedures under the pointer, the nearest first, also below a flight. Never at the same time as a row. */
  procedureHover: { procedures: Procedure[]; x: number; y: number } | null;
  /** Colours or mode changed, or the bundled map took the place of another one. */
  style: StyleAnswer;
  /** Somebody wanted to close an area that has only so many corners. */
  tooFewCorners: number;
  /** The list of datasets on disk changed. */
  datasets: DatasetSummary[];
  /** Aeronautical data was loaded, shown, hidden or changed. */
  aero: AeroApi;
  /** An analysis or import made progress or ended, whoever started it. */
  job: Job;
  /** A notebook has sent this result. It is shown as soon as it is loaded. */
  notebook: string;
  /** A plugin has a short message for the user. */
  notice: string;
  /** Something failed that the user has to know. */
  error: { message: string; detail?: string };
}

export interface ViewerApi {
  readonly store: Store<ViewerState>;
  readonly playback: Playback;
  readonly current: OpenDataset | null;
  /**
   * What the map shows: a recording, or only aeronautical data after `exploreAirspace`. Null until one of them is there;
   * nothing is drawn before.
   */
  readonly place: 'recording' | 'airspace' | null;
  readonly style: StyleAnswer | null;
  /** Flights of which something is drawn: they pass filters and rules, and are inside time window and altitude band. */
  readonly onMap: number;
  /** The same by flight index, 1 = on the map; null until it has been counted. Every change brings a new array. */
  readonly shown: Uint8Array | null;
  /** Opacity of the tracks now; it follows `onMap` if the style says "auto". */
  readonly opacity: number;
  /**
   * The spans of `state.recurring` that touch the recording, as start, end, start, end, ... in seconds since 1970; the
   * end does not belong to a span. Null if nothing is left out. The same object until the state changes.
   */
  readonly periods: Float64Array | null;
  /**
   * Time window and recurring times for events, see `ColumnInfo.event`; null if nothing is left out. In playback the window
   * from before counts. The same object until something changes.
   */
  readonly moments: Moments | null;
  /** The mode that is shown now, after resolving "auto". */
  readonly mode: 'dark' | 'light';
  readonly analyses: AnalysesApi;
  readonly plugins: PluginsApi;
  readonly jobs: JobsApi;
  readonly attributes: AttributesApi;
  readonly flightLabels: FlightLabelsApi;
  /** For `legend`: the colours that labels give to the flights; null if the colours come from something else. */
  readonly paint: FlightPaint | null;
  readonly aero: AeroApi;
  on<K extends keyof ViewerEvents>(event: K, listener: (value: ViewerEvents[K]) => void): () => void;
  /**
   * Sets the state of the dataset to its defaults, unless `state` brings some. A function is called when everything is
   * loaded, so that it can bring what somebody has changed meanwhile.
   */
  openDataset(id: string, state?: Partial<ViewerState> | (() => Partial<ViewerState>)): Promise<void>;
  /**
   * Called instead of `openDataset` when the viewer itself wants to open a recording: for a result from a notebook, or
   * because the files of the open one have changed. So the page can bring the state in which it was left.
   */
  openWith: ((id: string) => Promise<void>) | null;
  /**
   * Closes the recording, also one that is just opening, and shows only aeronautical data. Of `state`, what belongs to
   * flights is left out. Without a camera the map stays where it is if some of the data is there, and else goes to it.
   */
  exploreAirspace(state?: Partial<ViewerState>): void;
  /**
   * Applies a saved view to the open dataset. Resolves false if its time lies outside the recording, which is then
   * shown as a whole.
   */
  restore(state: Partial<ViewerState>): boolean;
  /**
   * The whole recording as if it was opened for the first time. Without one: all heights, and the map goes to the data.
   * What stays when another recording is opened stays here too: 2D or 3D, colours, aeronautical data.
   */
  startFresh(): void;
  /** From the page, for example the row under the pointer. */
  highlight(index: number | null): void;
  /** A moment on the selected flight, linked to the chart; null removes the marker. */
  highlightMoment(flightId: number | null, time?: number): void;
  detail(flightId: number): Promise<FlightDetail>;
  /** The place in the middle of what the panels leave free of the map; null while an area is drawn. */
  middle(): [longitude: number, latitude: number] | null;
  /**
   * What can be seen of the map, as west, south, east, north in degrees; west > east if it lies across 180 degrees. Null
   * before there is a map, and while an area is drawn.
   */
  visibleBox(): [west: number, south: number, east: number, north: number] | null;
  flyToFlight(flightId: number): void;
  /** Shows all of the recording; without one all aeronautical data that is switched on, if there is any. */
  fitDataset(): void;
  /** Resolves with the corners, or null if cancelled. The caller puts it into the filter. */
  drawPolygon(): Promise<[number, number][] | null>;
  cancelDrawing(): void;
  /** The map without the panels, as PNG with twice the pixels of the screen. */
  screenshot(): Promise<Blob>;
  /** Null for the bundled map; otherwise what the background map says about its source, as plain text. */
  readonly foreignMap: string | null;
  /** Points on the graphics card at most. */
  budget: number;
  /** Pixels at the edges of the map that panels of the page cover. What the camera goes to is centred in the rest. */
  insets?: {
    top: number;
    right: number;
    bottom: number;
    left: number;
    /** At the lower right of that rest, such as legends. A procedure is shown beside or above it. */
    corner?: { width: number; height: number };
  };
  destroy(): void;
}
