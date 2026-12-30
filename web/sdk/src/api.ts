import { readAirborne, readChunk, readFlight, readFlights } from './arrow.ts';
import type {
  AeroAnswer,
  AeroImportRequest,
  AeroInspection,
  AeroInspectRequest,
  AeroIssue,
  AirspaceRef,
} from './aero/types.ts';
import type {
  ChangedLabelColumn,
  LabelChange,
  LabelsAnswer,
  LabelSetInfo,
  LabelsOfFlight,
  LabelSummary,
  NewLabel,
  NewLabelColumn,
} from './flightLabels/types.ts';
import type {
  AnalysisRequest,
  DownloadRequest,
  EstimateRequest,
  ExportPreview,
  ExportRequest,
  FolderAnswer,
  ImportRequest,
  ImportSettings,
  InspectionAnswer,
  Job,
  PluginsAnswer,
  ResultInfo,
  SourceEstimate,
  SourcesAnswer,
} from './plugin/types.ts';
import type {
  Airborne,
  DatasetDetail,
  DatasetSummary,
  FlightDetail,
  FlightTable,
  LastOpened,
  LastView,
  Level,
  RecurringTime,
  StyleAnswer,
  TrackChunk,
} from './types.ts';

export type AreaSearch = SearchedArea & {
  start?: number;
  end?: number;
  altitudeMin?: number;
  altitudeMax?: number;
  recurring?: RecurringTime;
};
/** `matchKey` finds an airspace again after its data was renewed. */
export type SearchedArea =
  { polygon: [number, number][] } | { airspace: Pick<AirspaceRef, 'set' | 'uid' | 'matchKey'> };

export interface SavedView {
  name: string;
  /** Exactly as the server delivers it: ISO 8601 text. */
  modified: string;
}

export interface ServerConfig {
  version: string;
  basemap: { style: string | null };
  imports: ImportSettings;
}

export type ServerEvent =
  | { type: 'style' }
  | { type: 'datasets' }
  | { type: 'plugins' }
  /** Sets of aeronautical data came, went or changed. */
  | { type: 'aero' }
  /** Labels of flights were written, by whomever. `columns` null: perhaps in all; `set` null: sets came or went. */
  | { type: 'labels'; set: string | null; columns: string[] | null; version: string }
  | { type: 'job'; job: Job }
  /** A notebook wants to show a stored result. */
  | { type: 'result'; id: string };

/** An answer that is not a success. `message` is a sentence for the user. */
export class ApiError extends Error {
  readonly status: number;
  /**
   * What it is about, if it is one thing: an option of a download, "area", "name" or "terms", or the "version" of a
   * recording that was replaced.
   */
  readonly field: string | null;

  constructor(message: string, status: number, field: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.field = field;
  }
}

/** True for the error that an aborted request ends with. */
export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

/** The server of visualizAIR. The session cookie does the authorisation, so there is no token here. */
export class Api {
  /** Address of the server without a slash at the end; empty for the server of the page. */
  readonly address: string;

  constructor(address = '') {
    this.address = address.replace(/\/$/, '');
  }

  datasets(signal?: AbortSignal): Promise<DatasetSummary[]> {
    return this.json('/api/datasets', { signal });
  }

  dataset(id: string, signal?: AbortSignal): Promise<DatasetDetail> {
    return this.json(`/api/datasets/${encodeURIComponent(id)}`, { signal });
  }

  async flights(id: string, signal?: AbortSignal): Promise<FlightTable> {
    return readFlights(await this.bytes(`/api/datasets/${encodeURIComponent(id)}/flights.arrow`, signal));
  }

  async airborne(id: string, signal?: AbortSignal): Promise<Airborne> {
    return readAirborne(await this.bytes(`/api/datasets/${encodeURIComponent(id)}/airborne.arrow`, signal));
  }

  async chunk(id: string, key: string, level: Level, signal?: AbortSignal): Promise<TrackChunk> {
    const [day, hour] = key.split('/') as [string, string];
    const path = `/api/datasets/${encodeURIComponent(id)}/tracks/${day}/${level}/${hour}.arrow`;
    return readChunk(await this.bytes(path, signal), key, level);
  }

  async flight(id: string, flightId: number, signal?: AbortSignal): Promise<FlightDetail> {
    const path = `/api/datasets/${encodeURIComponent(id)}/flights/${flightId}.arrow`;
    return readFlight(await this.bytes(path, signal), flightId);
  }

  async search(id: string, area: AreaSearch, signal?: AbortSignal): Promise<number[]> {
    const path = `/api/datasets/${encodeURIComponent(id)}/flights/search`;
    const answer = await this.json<{ flights: number[] }>(path, { ...send('POST', area), signal });
    return answer.flights;
  }

  style(signal?: AbortSignal): Promise<StyleAnswer> {
    return this.json('/api/style', { signal });
  }

  config(signal?: AbortSignal): Promise<ServerConfig> {
    return this.json('/api/config', { signal });
  }

  plugins(signal?: AbortSignal): Promise<PluginsAnswer> {
    return this.json('/api/plugins', { signal });
  }

  /** `analysis` is "density.map". The job is done at once if the server has stored the result. */
  startAnalysis(analysis: string, request: AnalysisRequest, signal?: AbortSignal): Promise<Job> {
    const [plugin, name] = analysis.split('.', 2).map(encodeURIComponent);
    return this.json(`/api/analyses/${plugin}/${name}`, { ...send('POST', request), signal });
  }

  /** `name` is "airports.runways" or "points.squawk". Its result has one table, for the whole recording. */
  startAttributes(name: string, dataset: string, signal?: AbortSignal): Promise<Job> {
    return this.json('/api/attributes', { ...send('POST', { dataset, name }), signal });
  }

  jobs(signal?: AbortSignal): Promise<Job[]> {
    return this.json('/api/jobs', { signal });
  }

  job(id: string, signal?: AbortSignal): Promise<Job> {
    return this.json(`/api/jobs/${encodeURIComponent(id)}`, { signal });
  }

  async cancelJob(id: string): Promise<void> {
    await this.request(`/api/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' });
  }

  result(id: string, signal?: AbortSignal): Promise<ResultInfo> {
    return this.json(`/api/results/${encodeURIComponent(id)}`, { signal });
  }

  table(result: string, table: string, signal?: AbortSignal): Promise<Uint8Array> {
    return this.bytes(tablePath(result, table, 'arrow'), signal);
  }

  /** For a link that saves the whole table. */
  tableAddress(result: string, table: string, format: 'arrow' | 'csv' | 'parquet'): string {
    return this.address + tablePath(result, table, format);
  }

  /** The picture of a chart, `index` counted from 0 in `ResultInfo.charts`. */
  chartAddress(result: string, index: number): string {
    return `${this.address}/api/results/${encodeURIComponent(result)}/charts/${index}.png`;
  }

  /** How much an export would contain, and what may be done with it. */
  previewExport(dataset: string, request: ExportRequest, signal?: AbortSignal): Promise<ExportPreview> {
    const path = `/api/datasets/${encodeURIComponent(dataset)}/exports/preview`;
    return this.json(path, { ...send('POST', request), signal });
  }

  /** The result of the job is the id of a zip file. */
  startExport(dataset: string, request: ExportRequest): Promise<Job> {
    return this.json(`/api/datasets/${encodeURIComponent(dataset)}/exports`, send('POST', request));
  }

  /** For a link that saves the file. */
  exportAddress(id: string): string {
    return `${this.address}/api/exports/${encodeURIComponent(id)}.zip`;
  }

  /** Its size in bytes. Fails if the server has removed it in the meantime. */
  async exportSize(id: string): Promise<number> {
    try {
      const answer = await this.request(`/api/exports/${encodeURIComponent(id)}.zip`, { method: 'HEAD' });
      return Number(answer.headers.get('Content-Length'));
    } catch (error) {
      // An answer to HEAD has no text that would say so.
      if (error instanceof ApiError && error.status === 404)
        throw new ApiError('The file is no longer stored. Export it again.', 404);
      throw error;
    }
  }

  /** Without a path: where choosing files starts. */
  files(path?: string, signal?: AbortSignal): Promise<FolderAnswer> {
    return this.json(`/api/files${path === undefined ? '' : `?path=${encodeURIComponent(path)}`}`, {
      signal,
    });
  }

  inspectImport(request: ImportRequest, signal?: AbortSignal): Promise<InspectionAnswer> {
    return this.json('/api/imports/inspect', { ...send('POST', request), signal });
  }

  startImport(request: ImportRequest, signal?: AbortSignal): Promise<Job> {
    return this.json('/api/imports', { ...send('POST', request), signal });
  }

  /** From where recordings can be downloaded, and which keys are set. */
  sources(signal?: AbortSignal): Promise<SourcesAnswer> {
    return this.json('/api/sources', { signal });
  }

  /** What a download would cost. The server asks nobody for that. */
  estimateDownload(source: string, request: EstimateRequest, signal?: AbortSignal): Promise<SourceEstimate> {
    const path = `/api/sources/${encodeURIComponent(source)}/estimate`;
    return this.json(path, { ...send('POST', request), signal });
  }

  startDownload(source: string, request: DownloadRequest): Promise<Job> {
    return this.json(`/api/sources/${encodeURIComponent(source)}/download`, send('POST', request));
  }

  /** Saves keys on the computer of the server, or forgets those that are null. There is no way to read them. */
  async saveKeys(keys: Record<string, string | null>): Promise<void> {
    await this.request('/api/keys', send('PUT', keys));
  }

  aero(signal?: AbortSignal): Promise<AeroAnswer> {
    return this.json('/api/aero', { signal });
  }

  aeroFetch(source: string, countries: string[], signal?: AbortSignal): Promise<Job> {
    return this.json('/api/aero/fetch', { ...send('POST', { source, countries }), signal });
  }

  aeroInspect(request: AeroInspectRequest, signal?: AbortSignal): Promise<AeroInspection> {
    return this.json('/api/aero/inspect', { ...send('POST', request), signal });
  }

  aeroImport(request: AeroImportRequest, signal?: AbortSignal): Promise<Job> {
    return this.json('/api/aero/import', { ...send('POST', request), signal });
  }

  /** `set` is "openaip/DE/2026-12-28", here and below. */
  async aeroRemove(set: string): Promise<void> {
    await this.request(setPath(set), { method: 'DELETE' });
  }

  aeroIssues(set: string, signal?: AbortSignal): Promise<AeroIssue[]> {
    return this.json(`${setPath(set)}/issues`, { signal });
  }

  /** With the version of the set, the browser may keep the table. */
  aeroTable(
    set: string,
    table: 'airspaces' | 'navaids' | 'points' | 'procedures' | 'procedure_legs' | 'procedure_lines',
    version: string,
    signal?: AbortSignal,
  ): Promise<Uint8Array> {
    return this.bytes(`${setPath(set)}/${table}.arrow?v=${encodeURIComponent(version)}`, signal);
  }

  /** The bundled lists, which need no set. */
  aeroPlaces(table: 'airports' | 'runways', signal?: AbortSignal): Promise<Uint8Array> {
    return this.bytes(`/api/aero/${table}.arrow`, signal);
  }

  /** The label sets of this computer. */
  labels(signal?: AbortSignal): Promise<LabelsAnswer> {
    return this.json('/api/labels', { signal });
  }

  createLabelSet(title: string, by: string): Promise<LabelSetInfo> {
    return this.json('/api/labels', send('POST', { title, by }));
  }

  /** Proposes a short name to pages that are opened later on. */
  async saveLabelName(name: string): Promise<void> {
    await this.request('/api/labels/me', send('PUT', { name }));
  }

  addLabelColumn(set: string, column: NewLabelColumn): Promise<LabelSetInfo> {
    return this.json(`${labelPath(set)}/columns`, send('POST', column));
  }

  changeLabelColumn(set: string, column: string, change: ChangedLabelColumn): Promise<LabelSetInfo> {
    return this.json(`${labelPath(set)}/columns/${encodeURIComponent(column)}`, send('PUT', change));
  }

  /** What counts for the flights of a recording, with the versions of recording and set of which it was made. */
  async labelTable(
    dataset: string,
    set: string,
    column: string,
    signal?: AbortSignal,
  ): Promise<{ bytes: Uint8Array; datasetVersion: string; version: string }> {
    const path = `/api/datasets/${encodeURIComponent(dataset)}/labels/${encodeURIComponent(set)}`;
    const answer = await this.request(`${path}/${encodeURIComponent(column)}.arrow`, { signal });
    return {
      bytes: new Uint8Array(await answer.arrayBuffer()),
      datasetVersion: answer.headers.get('x-dataset-version') ?? '',
      version: answer.headers.get('x-labels-version') ?? '',
    };
  }

  /** When it resolves, the label is on the disk. */
  saveLabel(dataset: string, set: string, label: NewLabel): Promise<LabelChange> {
    const path = `/api/datasets/${encodeURIComponent(dataset)}/labels/${encodeURIComponent(set)}`;
    return this.json(path, send('POST', label));
  }

  labelsOfFlight(
    dataset: string,
    version: string,
    flight: number,
    set: string,
    signal?: AbortSignal,
  ): Promise<LabelsOfFlight> {
    const path = `/api/datasets/${encodeURIComponent(dataset)}/flights/${flight}/labels/${encodeURIComponent(set)}`;
    return this.json(`${path}?version=${encodeURIComponent(version)}`, { signal });
  }

  labelSummary(dataset: string, set: string, signal?: AbortSignal): Promise<LabelSummary> {
    const path = `/api/datasets/${encodeURIComponent(dataset)}/labels/${encodeURIComponent(set)}/summary`;
    return this.json(path, { signal });
  }

  sessions(dataset: string): Promise<SavedView[]> {
    return this.json(`/api/sessions?dataset=${encodeURIComponent(dataset)}`);
  }

  session(dataset: string, name: string): Promise<unknown> {
    return this.json(sessionPath(dataset, name));
  }

  async saveSession(dataset: string, name: string, state: object): Promise<void> {
    await this.request(sessionPath(dataset, name), send('PUT', state));
  }

  async deleteSession(dataset: string, name: string): Promise<void> {
    await this.request(sessionPath(dataset, name), { method: 'DELETE' });
  }

  last(signal?: AbortSignal): Promise<LastOpened> {
    return this.json('/api/last', { signal });
  }

  /** For `readState`; null if nothing was kept. `dataset` null: of the airspaces without a recording, here and below. */
  lastState(dataset: string | null, signal?: AbortSignal): Promise<LastView['state']> {
    const query = dataset === null ? '' : `?dataset=${encodeURIComponent(dataset)}`;
    return this.json(`/api/last/state${query}`, { signal });
  }

  /**
   * Keeps what `splitSession` gives. With `keepalive` it arrives although the page closes; browsers refuse that for more than
   * 64 KB.
   */
  async saveLast(last: LastView, keepalive = false): Promise<void> {
    await this.request('/api/last', { ...send('PUT', last), keepalive });
  }

  /**
   * Listens to the server until the returned function is called. After a lost connection it tries again, and
   * `onReconnect` tells the caller that it may have missed something.
   */
  events(onEvent: (event: ServerEvent) => void, onReconnect: () => void): () => void {
    const url = new URL(`${this.address}/api/events`, location.href);
    url.protocol = url.protocol.replace('http', 'ws');
    let socket: WebSocket;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    let closed = false;

    const connect = (): void => {
      socket = new WebSocket(url);
      socket.onopen = () => {
        if (failures > 0) onReconnect();
        failures = 0;
      };
      socket.onmessage = (message) => {
        const event = parse(message.data);
        if (event) onEvent(event);
      };
      socket.onclose = () => {
        if (closed) return;
        failures += 1;
        timer = setTimeout(connect, Math.min(1000 * 2 ** (failures - 1), 30_000));
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket.close();
    };
  }

  private async json<T>(path: string, init?: RequestInit): Promise<T> {
    return (await this.request(path, init)).json() as Promise<T>;
  }

  private async bytes(path: string, signal?: AbortSignal): Promise<Uint8Array> {
    return new Uint8Array(await (await this.request(path, { signal })).arrayBuffer());
  }

  private async request(path: string, init?: RequestInit): Promise<Response> {
    let response: Response;
    try {
      response = await fetch(this.address + path, init);
    } catch (error) {
      if (isAbort(error)) throw error;
      throw new ApiError('The server does not answer. Is "visualizair serve" still running?', 0);
    }
    if (!response.ok) {
      const { text, field } = await explain(response);
      throw new ApiError(text, response.status, field);
    }
    return response;
  }
}

function sessionPath(dataset: string, name: string): string {
  return `/api/sessions/${encodeURIComponent(dataset)}/${encodeURIComponent(name)}`;
}

const labelPath = (set: string): string => `/api/labels/${encodeURIComponent(set)}`;

function setPath(set: string): string {
  return `/api/aero/sets/${set.split('/').map(encodeURIComponent).join('/')}`;
}

function tablePath(result: string, table: string, format: string): string {
  return `/api/results/${encodeURIComponent(result)}/tables/${encodeURIComponent(table)}.${format}`;
}

function send(method: string, body: object): RequestInit {
  return { method, body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } };
}

async function explain(response: Response): Promise<{ text: string; field: string | null }> {
  const answer = (await response.json().catch(() => null)) as { detail?: unknown; field?: unknown } | null;
  return {
    text:
      typeof answer?.detail === 'string'
        ? answer.detail
        : `The server answered with an error (${response.status}).`,
    field: typeof answer?.field === 'string' ? answer.field : null,
  };
}

function parse(data: unknown): ServerEvent | null {
  try {
    const event = JSON.parse(String(data)) as ServerEvent | null;
    return event && KNOWN_EVENTS.includes(event.type) ? event : null;
  } catch {
    return null;
  }
}

/** A newer server may send others. */
const KNOWN_EVENTS: readonly string[] = [
  'style',
  'datasets',
  'plugins',
  'aero',
  'labels',
  'job',
  'result',
] satisfies ServerEvent['type'][];
