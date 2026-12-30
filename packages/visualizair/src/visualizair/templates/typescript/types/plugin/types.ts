/**
 * The types of plugins, analyses, results and imports: what the server answers and what a plugin in the page gets.
 * Units as everywhere: SI, times in seconds since 1970 UTC.
 */
import type { Layer } from '@deck.gl/core';
import type { Table } from 'apache-arrow';
import type {
  Camera,
  ColumnCondition,
  FlightDetail,
  FlightFilter,
  Level,
  Moments,
  OpenDataset,
  RecurringTime,
  ResolvedStyle,
  Store,
  ViewerState,
} from '../types.ts';

// ---------------------------------------------------------------- server answers

export interface PluginsAnswer {
  plugins: PluginInfo[];
  problems: PluginProblem[];
}

export interface PluginInfo {
  id: string;
  title: string;
  description: string;
  /** Changes with every change of its files. */
  version: string;
  bundled: boolean;
  analyses: AnalysisInfo[];
  attributes: AttributesInfo[];
  /** Address of its web module, null if it has none. */
  web: string | null;
}

export interface AnalysisInfo {
  id: string;
  title: string;
  description: string;
  /** JSON schema of the parameters: an object with `properties`, each with a default. */
  parameters: Record<string, unknown>;
  /** It can read labels of flights, so a new label puts its result out of date. */
  labels: boolean;
}

/** A calculation that gives values to flights, for filtering. Always for the whole recording. */
export interface AttributesInfo {
  id: string;
  title: string;
  description: string;
  /** As for analyses. */
  labels: boolean;
}

export interface PluginProblem {
  /** Id of the plugin, or its folder if not even the id is known. */
  plugin: string;
  message: string;
  file: string | null;
  line: number | null;
  /** Traceback or stack. */
  detail: string | null;
  /** Nothing is broken; it only says what to do next. */
  hint: boolean;
}

/** The filters of the page, as an analysis sees them. */
export interface AnalysisScope {
  start: number | null;
  end: number | null;
  altitudeMin: number | null;
  altitudeMax: number | null;
  recurring: RecurringTime | null;
  /** One bit per flight index, lowest bit first, base64; null: all flights. */
  flightBits: string | null;
}

export interface AnalysisRequest {
  dataset: string;
  params: Record<string, unknown>;
  scope: AnalysisScope;
}

export interface Job {
  id: string;
  kind: 'analysis' | 'import' | 'attributes' | 'aero' | 'export';
  title: string;
  state: 'waiting' | 'running' | 'done' | 'failed' | 'cancelled';
  /** 0 to 1. */
  progress: number;
  /** What it does at the moment. Of a cancelled download: what the user still has to know, mostly empty. */
  text: string;
  /** When done: id of the result, of the imported dataset, of the last set of aeronautical data, or of the zip file. */
  result: string | null;
  error: { message: string; detail: string | null } | null;
  /** Title of the source that a recording is downloaded from; null for every other job. */
  source: string | null;
  /** The source waits until the user has signed in there. The address is for this user alone: keep it nowhere. */
  signIn: { url: string; text: string } | null;
}

export interface ResultInfo {
  id: string;
  /** "density.map" */
  analysis: string;
  title: string;
  dataset: string;
  datasetVersion: string;
  /** All parameters, with those that were left out. */
  params: Record<string, unknown>;
  /** `flights`: how many pass the filters, at whatever time. `where`: SQL that only a notebook can add. */
  scope: Omit<AnalysisScope, 'flightBits'> & { flights: number; where: string | null };
  /** How many of them have a position inside time window and altitude band. */
  flights: number;
  /** Seconds since 1970, and how long it took. */
  created: number;
  seconds: number;
  facts: { label: string; value: number | string }[];
  notes: string[];
  hideTracks: boolean;
  tables: TableInfo[];
  layers: LayerSpec[];
  charts: ChartSpec[];
}

export interface TableInfo {
  name: string;
  title: string;
  rows: number;
  /** The page got only the first rows. */
  truncated: boolean;
  columns: ColumnInfo[];
  /** Choosing a row shows the flights that `table` lists with the same value in `on`. */
  flights: { table: string; on: string; flight: string } | null;
}

/** A column of the attributes of flights. */
export type AttributeColumn = ColumnInfo & {
  /** The values that people have defined for it, in their order, with their names. Others are shown as they are. */
  values?: { id: string; title: string; color: string | null; retired: boolean }[];
  /** What a row without a value means, in words, if it says more than "No value". */
  empty?: string;
};

export interface ColumnInfo {
  name: string;
  title: string;
  unit: string;
  decimals: number | null;
  hidden: boolean;
  /**
   * The moment of what the row is about, such as a landing; always of kind `time`, and at most one in a table. In a filter
   * the row then counts only if this moment lies in the time window and at the recurring times.
   */
  event: boolean;
  kind: 'number' | 'text' | 'boolean' | 'time' | 'list';
}

export type ChartSpec =
  { kind: 'vega-lite'; title: string; spec: Record<string, unknown> } | { kind: 'image'; title: string };

/** A fixed colour ("#rrggbb" or a name of the palette), or a column. */
export type ColorSpec =
  | { color: string }
  | {
      by: string;
      /** Name of a scale of the style or of a colour map; null for text columns. */
      scale: string | null;
      /** null: as in the scale. */
      type: 'linear' | 'log' | null;
      /** Range of the data, or as set by the author. For text columns null. */
      domain: [number, number] | null;
      /** For text columns: the values that get an own colour, the most frequent first. */
      values: string[] | null;
      /** The colours of a colour map ("viridis"), as "#rrggbb" from low to high. The page knows only the scales of the style. */
      colors?: string[] | null;
    };

interface LayerBase {
  /** Unique in its result. */
  id: string;
  title: string;
  table: string;
  /** Columns. */
  tooltip: string[];
  opacity: number | null;
  visible: boolean;
}

export type LayerSpec =
  | (LayerBase & { kind: 'hexagons'; cell: string; level: number; fill: ColorSpec })
  | (LayerBase & {
      kind: 'points';
      longitude: string;
      latitude: string;
      /** Pixels, or a column with the largest value in the data. */
      radius: number | { by: string; max: number; range: [number, number] };
      fill: ColorSpec;
      label: string | null;
    })
  | (LayerBase & {
      kind: 'lines';
      start: [longitude: string, latitude: string];
      end: [longitude: string, latitude: string];
      color: ColorSpec;
      width: number;
    })
  | (LayerBase & { kind: 'polygons'; ring: string; fill: ColorSpec; line: string | null })
  | (LayerBase & { kind: 'flights'; flight: string; color: ColorSpec })
  | (LayerBase & { kind: 'custom'; layer: string; options: Record<string, unknown> });

// ---------------------------------------------------------------- attributes of flights

export interface AttributesApi {
  /**
   * All that can be calculated: what the plugins offer ("airports.runways"), the columns of the open recording whose values
   * change during a flight ("points.squawk", with "points" as `plugin`), and what other sources have, such as labels.
   */
  readonly list: readonly ListedAttributes[];
  /** The same object until something changes. */
  state(name: string): AttributesState;
  /** Takes the stored table or has it calculated. A filter that needs one loads it by itself. */
  load(name: string): Promise<AttributeTable>;
  /** Ends the calculation. The conditions of a filter that needs it hide nothing until somebody loads it again. */
  cancel(name: string): void;
  onChange(listener: () => void): () => void;
}

export type ListedAttributes = AttributesInfo & { name: string; plugin: string };

export interface AttributesState {
  status: 'off' | 'loading' | 'ready' | 'failed';
  progress: number;
  text: string;
  error: { message: string; detail: string | null } | null;
  /** While it is calculated again, for a new version of the plugin or new labels, the table from before. */
  table: AttributeTable | null;
}

/** One row per event, for example a landing. A flight has no row, one, or several. */
export interface AttributeTable {
  readonly title: string;
  /** What the author says about it. */
  readonly notes: readonly string[];
  /** How a plugin has calculated it; null for what people have entered. */
  readonly info: ResultInfo | null;
  readonly rows: number;
  /** How many flights have a row. */
  readonly flights: number;
  /** Without the column of the flight. */
  readonly columns: AttributeColumn[];
  /** Flight index of each row, ascending. */
  readonly flight: Int32Array;
  /** Texts and truth values as numbers into `values`; numbers and times as they are. */
  column(
    name: string,
  ): { values: (string | boolean | null)[]; codes: Int32Array } | { numbers: Float64Array };
  /** The different values of any column, also of numbers and times, and the number of its value for each row. */
  coded(name: string): { values: (string | number | boolean | null)[]; codes: Int32Array };
  /**
   * How many flights of `passing` (all if null) have each value, by the codes of `coded`, counting only rows that meet
   * `conditions` and, with `moments`, that happened then. A flight with two landings on one runway counts once.
   */
  counts(
    column: string,
    conditions: Record<string, ColumnCondition>,
    passing: Uint8Array | null,
    moments?: Moments | null,
  ): Uint32Array;
  /** Whether a column says when each row happened, see `ColumnInfo.event`. */
  readonly hasMoments: boolean;
  /** 1 for each flight with a row that happened then and meets all `conditions`; without them, with any row. */
  flightsWithRow(moments?: Moments | null, conditions?: Record<string, ColumnCondition>): Uint8Array;
}

// ---------------------------------------------------------------- export

export interface ExportRequest {
  /** `DatasetDetail.version` of the recording for which the flights were chosen. */
  version: string;
  scope: AnalysisScope;
  /** `traffic`: one table with the names and units of the Python library traffic. */
  format: 'parquet' | 'csv' | 'geojson' | 'traffic';
  level: Level;
  /** false: only the table of flights. GeoJSON and traffic are always with positions. */
  points: boolean;
  /** All positions of the flights that pass, also those outside time window, recurring times and altitude band. */
  wholeFlights: boolean;
  /** Why these flights were chosen, in words, for whoever reads the files. */
  filters: string[];
  /** Only flights with a value in all these label columns, and the values as columns of the files. */
  labels?: ExportedLabels;
}

export interface ExportedLabels {
  /** Name of the label set, and ids of its columns; null for all that are not hidden. */
  set: string;
  columns: string[] | null;
  /** Only values on which two people or a decision agree. */
  checked: boolean;
  /** Also values from a label for a longer or shorter flight. */
  carried: boolean;
  /** Without the names of the people. */
  anonymous: boolean;
}

export interface ExportPreview {
  flights: number;
  /** Positions. */
  rows: number;
  /** About the size of the zip file, and of the files in it. */
  bytes: number;
  unpacked: number;
  /** false also if it is not known. */
  redistributable: boolean;
  /** Sources, licences and what follows from them. The first one says whether the data may be passed on. */
  licence: string[];
  /** Flights that pass the filters and are left out for their labels; null without labels. */
  withoutLabels: number | null;
  /**
   * For each label column of the export, how many of the flights that pass the filters have no value that counts, by reason:
   * `none` (nobody has given a label), `rule` (only a rule has), `differ`, `unclear`, `carried` (it is about a longer or
   * shorter flight), `one` (only one person), `together` (several agree, but at most one of them has labelled exactly this
   * flight) and `other` (a value here, but not in another column). Null without labels.
   */
  labelColumns: { column: string; withoutValue: Record<string, number> }[] | null;
}

// ---------------------------------------------------------------- import from the page

export interface FolderAnswer {
  path: string;
  /** null if it must not be left upwards. */
  parent: string | null;
  folders: { name: string; path: string }[];
  files: { name: string; path: string; bytes: number }[];
  /** There are more entries than are listed. */
  truncated: boolean;
}

export interface ImportRequest {
  paths: string[];
  /** Fields of `ImportOptions`, for example units: {altitude: "ft"}. */
  options: Record<string, unknown>;
  /** Name of the new dataset; not needed to inspect. */
  name?: string;
  overwrite?: boolean;
}

export interface InspectionAnswer {
  reader: string;
  variant: string;
  files: number;
  rows: number | null;
  sourceName: string | null;
  licence: string | null;
  columns: { role: string; name: string; unit: string | null; evidence: string }[];
  extras: string[];
  /** Columns without a role, and the roles that they can still get with `options.columns` and `options.units`. */
  freeColumns: string[];
  freeRoles: { role: string; units: string[] }[];
  notes: string[];
  /** The answer belongs into `options[option]`, or into `options[option][key]`. */
  questions: { option: string; key: string | null; text: string; choices: string[] }[];
}

export interface ImportSettings {
  enabled: boolean;
  /** Why not, for the user. */
  reason: string | null;
  /** Where choosing files starts. */
  folders: string[];
  /** The server runs in a container, where /import holds the files of the user and /data the recordings. */
  container: boolean;
  /** Command that makes a recording to try the page with, null if that is not installed. */
  example: string | null;
}

// ---------------------------------------------------------------- downloads

/** From where recordings can be downloaded. The sources are plugins, so the list may be empty. */
export interface SourcesAnswer {
  /** False if the server was started with --offline. */
  online: boolean;
  /** Whether a download can be started, and why not, for the user. */
  enabled: boolean;
  reason: string | null;
  /** Whether this page may save and forget keys: only on the computer of the server. */
  keysHere: boolean;
  /** What to type where it may not, with VARIABLE in the place of the key. */
  keyCommand: string;
  /** Why the keys that were saved cannot be read. */
  keysProblem: string | null;
  sources: RecordingSource[];
}

export interface RecordingSource {
  id: string;
  title: string;
  note: string;
  licence: { name: string; attribution: string | null; url: string | null };
  /** Page of the source, for people. */
  url: string;
  /** Names of the servers that are asked. */
  hosts: string[];
  area: 'required' | 'optional' | 'none';
  /** What the user has to agree to before each download; empty: nothing. */
  terms: string;
  keys: SourceKey[];
  /** Where the user gets the keys; empty: not known. */
  keysUrl: string;
  /** JSON schema of the options, whose `properties` have defaults. */
  schema: Record<string, unknown>;
  plugin: string;
}

/** What the page knows of a key: never its value. */
export interface SourceKey {
  /** The environment variable that can hold it. Two sources with the same one share the key. */
  variable: string;
  title: string;
  hint: string;
  /** False: what is typed may be seen. */
  secret: boolean;
  /** Where it is; null: it is not set. */
  state: 'environment' | 'file' | null;
}

/** West > east: across 180 degrees. */
export interface SourceArea {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface EstimateRequest {
  /** By the names in the schema of the source. */
  options: Record<string, unknown>;
  area: SourceArea | null;
}

export interface SourceEstimate {
  /** A sentence or two on what the download costs. */
  text: string;
  /** Bytes on the disk while it runs, if that is known. */
  size: number | null;
  /** Proposed for the recording. */
  name: string;
}

export interface DownloadRequest extends EstimateRequest {
  name: string;
  overwrite: boolean;
  /** The user agrees to the terms of the source. */
  terms: boolean;
}

// ---------------------------------------------------------------- state

/** An analysis whose result is on the page. Part of the state, so it comes back with a saved view. */
export interface ShownAnalysis {
  /** "density.map" */
  analysis: string;
  params: Record<string, unknown>;
  /** Run again whenever the filters change. */
  follow: boolean;
  /** Changes against the result, by layer id. */
  layers: Record<string, { visible?: boolean; opacity?: number }>;
}

// ---------------------------------------------------------------- a plugin in the page

/** The default export of `web/index.js`. */
export interface PluginDefinition {
  api: 1;
  id: string;
  /** Drawn when a result of the plugin names them with `vz.layers.Custom("name", table)`. */
  layers?: Record<string, (input: LayerInput) => Layer | Layer[] | null>;
  /** Shown beside the map, one at a time or several. */
  panels?: Record<string, PanelDefinition>;
}

export interface LayerInput {
  /** Use it as the id of the layer, or as the beginning of several. */
  id: string;
  table: ResultTable;
  options: Record<string, unknown>;
  opacity: number;
  /** Id of the map layer to draw below, for `beforeId`. */
  beforeId: string | undefined;
  host: PluginHost;
}

export interface PanelDefinition {
  title: string;
  description?: string;
  /** Fills the element. May return a function that is called when the panel closes. */
  mount(element: HTMLElement, host: PluginHost): void | (() => void) | Promise<void | (() => void)>;
}

export interface ResultTable {
  readonly info: TableInfo;
  readonly arrow: Table;
  readonly numRows: number;
  /** A number, text, boolean or null; lists as arrays. */
  get(column: string, row: number): unknown;
  /** Whole column of numbers, NaN for missing. */
  numbers(column: string): Float64Array;
  /** Data for a deck.gl layer without a JavaScript object per row, for example {getPosition: ['lon', 'lat'], getRadius: 'minutes'}. */
  binary(attributes: Record<string, string | string[]>): {
    length: number;
    attributes: Record<string, { value: Float32Array; size: number }>;
  };
}

export interface AnalysisResult {
  readonly info: ResultInfo;
  table(name: string): Promise<ResultTable>;
}

/** Everything a plugin may use of the page. It ends with the panel or layer that got it. */
export interface PluginHost {
  /** Aborted when the panel or the recording closes, or a new version of the plugin takes over. */
  readonly signal: AbortSignal;
  /** Time window, filters, selection, camera, ... Read, change, subscribe. Subscriptions end by themselves. */
  readonly state: Store<ViewerState>;
  readonly data: {
    readonly current: OpenDataset | null;
    /** By flight index: 1 = something of it is on the map now. */
    readonly shown: Uint8Array | null;
    detail(flightId: number): Promise<FlightDetail>;
    /** Called after another dataset was opened or the filters changed. */
    onChange(listener: () => void): () => void;
  };
  /**
   * Runs an analysis of any plugin and resolves with its result. Without `scope: 'all'` it uses the filters of the page.
   * Does not show the result; `show` does.
   */
  run(
    analysis: string,
    params?: Record<string, unknown>,
    options?: {
      scope?: 'page' | 'all';
      signal?: AbortSignal;
      onProgress?: (progress: number, text: string) => void;
    },
  ): Promise<AnalysisResult>;
  /** Shows an analysis with its layers and tables, as if the user had started it. */
  show(analysis: string, params?: Record<string, unknown>): void;
  readonly tracks: {
    /** Colours or hides flights; by flight index. One per plugin, null takes it away. */
    style(look: { colors?: (string | null)[]; hidden?: Uint8Array } | null): void;
  };
  readonly style: {
    readonly current: ResolvedStyle;
    readonly mode: 'dark' | 'light';
    /** The settings of this plugin. */
    readonly settings: Record<string, string | number | boolean>;
    /** Colour of a value on a scale of the style, "#rrggbb". */
    color(scale: string, value: number, domain?: [number, number]): string;
    onChange(listener: () => void): () => void;
  };
  /** Marks flights, by flight_id. */
  select(flights: number[]): void;
  /** Shows only these flights; null shows all again. */
  filterFlights(filter: { ids: number[]; label: string } | null): void;
  readonly map: {
    /** Layers of this plugin beside those of results. Replaces the ones from before. */
    setLayers(layers: Layer[]): void;
    /** west, south, east, north */
    flyTo(box: [number, number, number, number]): void;
    moveTo(camera: Partial<Camera>): void;
    screenshot(): Promise<Blob>;
  };
  /** A short message for the user. */
  notify(message: string): void;
}

// ---------------------------------------------------------------- what the page uses: viewer.analyses, .plugins, .jobs

/** The scale or the colours of a result layer. The same fields as the legend of the tracks. */
export interface LayerLegend {
  /** Column that gives the colour; null if the whole layer has one. */
  by: string | null;
  title: string;
  unit: string;
  /** 256 colours; `at` 0 is the first, 1 the last. */
  ramp: { colors: string[]; ticks: { at: number; label: string }[] } | null;
  entries: LayerLegendEntry[];
  missing: LayerLegendEntry | null;
  /** Always empty. */
  rules: LayerLegendEntry[];
  /** Equal steps on the scale are equal factors, not equal differences. */
  isLog: boolean;
  /** Title of the column that gives the area of the circles; null for equal ones and other layers. */
  size: string | null;
}

export interface LayerLegendEntry {
  label: string;
  color: string | null;
  count: number | null;
  hidden: boolean;
}

export interface ResultLayer {
  spec: LayerSpec;
  visible: boolean;
  /** 0 to 1. Without `spec.opacity` or a change of the user, a default for the kind of layer. */
  opacity: number;
  /** Null for layers of a plugin (`custom`), and until the table has arrived. */
  legend: LayerLegend | null;
  /** Why it is not on the map, for example a mistake in the plugin. */
  error: string | null;
}

/** An analysis on the page with what is known about it now. A new object after every change. */
export interface ShownResult {
  /** "density.map". An analysis is shown once: running it with other parameters replaces its result. */
  readonly analysis: string;
  readonly title: string;
  readonly params: Record<string, unknown>;
  readonly follow: boolean;
  /** While it is waiting or running; else null. */
  readonly job: Job | null;
  /** The last result. It stays while a new one is calculated, and after an error. */
  readonly result: AnalysisResult | null;
  /** The filters of the page or the plugin are no longer those of the result. */
  readonly stale: boolean;
  /** A notebook has made the result, with filters that are not those of the page. It is `stale` too. */
  readonly isFromElsewhere: boolean;
  /** The filter with which the result was calculated; null for one from elsewhere. Times and altitudes are in its scope. */
  readonly filter: FlightFilter | null;
  /** The row whose place the map shows, see `chooseRow`. */
  readonly chosen: { table: string; row: number } | null;
  readonly error: { message: string; detail: string | null } | null;
  readonly layers: readonly ResultLayer[];
}

/** What the next analysis will use: the filters of the page in words and numbers. */
export interface PageScope {
  /** Seconds since 1970; null: from the beginning, or to the end. In playback the time window from before. */
  start: number | null;
  end: number | null;
  altitudeMin: number | null;
  altitudeMax: number | null;
  recurring: RecurringTime | null;
  flights: number;
  /** Nothing is left out. */
  everything: boolean;
}

export interface AnalysesApi {
  /** In the order of `ViewerState.analyses`. A new array after every change, for `useSyncExternalStore`. */
  readonly list: readonly ShownResult[];
  /** Null without a dataset. Without a name: for an analysis that is not shown yet. */
  scope(analysis?: string): PageScope | null;
  /** Shows the analysis on top and calculates it with the filters of now. Parameters that are left out have defaults. */
  run(analysis: string, params?: Record<string, unknown>, options?: { follow?: boolean }): void;
  /** Once more, with the same parameters and the filters of now. */
  again(analysis: string): void;
  /** Ends the calculation; an older result stays. Without one, the analysis closes. */
  cancel(analysis: string): void;
  close(analysis: string): void;
  setFollow(analysis: string, follow: boolean): void;
  setLayer(analysis: string, layer: string, change: { visible?: boolean; opacity?: number }): void;
  /**
   * What choosing a row does. If its table has `flights`, the map shows only those that belong to it. If a layer draws the
   * table, the map marks the place of the row and goes there. Choosing the same row again takes this back.
   */
  chooseRow(analysis: string, table: string, row: number): Promise<void>;
  onChange(listener: () => void): () => void;
}

export interface PanelInfo {
  plugin: string;
  /** Name in `panels` of the plugin. */
  panel: string;
  title: string;
  description: string;
}

export interface PluginsApi {
  /** Empty until the server has answered. */
  readonly list: readonly PluginInfo[];
  /** Problems on the server and in the page. */
  readonly problems: readonly PluginProblem[];
  /** Known after `loadPanels`. */
  readonly panels: readonly PanelInfo[];
  /** Loads the web modules of all plugins. Never rejects; a mistake in a module is in `problems`. */
  loadPanels(): Promise<void>;
  /**
   * Lets a plugin fill an element, until the returned function is called. After a change of the plugin its new version
   * takes the place of the old one by itself.
   */
  mountPanel(plugin: string, panel: string, element: HTMLElement): () => void;
  /** After a change of list, problems or panels. */
  onChange(listener: () => void): () => void;
}

export interface JobsApi {
  /**
   * Resolves when the job is done, also if it failed or was cancelled: see `state`. Rejects after an abort or if the
   * server has lost the job.
   */
  follow(job: Job, onProgress?: (job: Job) => void, signal?: AbortSignal): Promise<Job>;
}

/** The row of a result under the pointer. */
export interface ResultHover {
  analysis: string;
  /** Title of the layer. */
  title: string;
  /** Texts as in the table, with unit. Plain text; never insert it as HTML. */
  rows: { label: string; text: string }[];
  /** A click shows its flights. */
  clickable: boolean;
  x: number;
  y: number;
}
