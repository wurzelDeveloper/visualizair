import type {
  AeroImportRequest,
  AeroInspection,
  AeroInspectRequest,
  DatasetSummary,
  DownloadRequest,
  EstimateRequest,
  ExportPreview,
  ExportRequest,
  FolderAnswer,
  ImportRequest,
  ImportSettings,
  InspectionAnswer,
  Job,
  LastOpened,
  LastView,
  SavedView,
  SourceEstimate,
  SourcesAnswer,
  ViewerApi,
  ViewerState,
} from '@visualizair/sdk';

/** What the page needs from outside. The real one talks to the server; tests bring their own. */
export interface Services {
  viewer: ViewerApi;
  datasets(): Promise<DatasetSummary[]>;
  views: SavedViews;
  last: LastViews;
  imports: Imports;
  sources: Sources;
  exports: Exports;
  aero: AeroFiles;
  downloads: Downloads;
}

/** Files on the computer of the server, and what becomes of them. */
export interface Imports {
  settings: ImportSettings;
  /** Without a path: where choosing files starts. */
  files(path?: string): Promise<FolderAnswer>;
  inspect(request: ImportRequest, signal: AbortSignal): Promise<InspectionAnswer>;
  start(request: ImportRequest): Promise<Job>;
  cancel(job: string): Promise<void>;
}

/** Recordings that the server downloads from others, by means of plugins. */
export interface Sources {
  list(signal: AbortSignal): Promise<SourcesAnswer>;
  estimate(source: string, request: EstimateRequest, signal?: AbortSignal): Promise<SourceEstimate>;
  start(source: string, request: DownloadRequest): Promise<Job>;
  /** All jobs of the server: a download goes on while the page is loaded again. */
  jobs(): Promise<Job[]>;
  cancel(job: string): Promise<void>;
  /** By variable. Null forgets the key. */
  saveKeys(keys: Record<string, string | null>): Promise<void>;
}

/** Flights and positions as files for other programs. */
export interface Exports {
  preview(dataset: string, request: ExportRequest, signal: AbortSignal): Promise<ExportPreview>;
  start(dataset: string, request: ExportRequest): Promise<Job>;
  job(id: string): Promise<Job>;
  cancel(job: string): Promise<void>;
  /** Size of the finished file in bytes. Fails if it is not there any more. */
  size(id: string): Promise<number>;
  /** Address of the finished file. */
  address(id: string): string;
}

/** Files with aeronautical data. Downloads go through `viewer.aero`. */
export interface AeroFiles {
  inspect(request: AeroInspectRequest, signal: AbortSignal): Promise<AeroInspection>;
  start(request: AeroImportRequest): Promise<Job>;
  cancel(job: string): Promise<void>;
}

/** Addresses of what belongs to a result. */
export interface Downloads {
  table(result: string, table: string, format: 'csv' | 'parquet'): string;
  chart(result: string, index: number): string;
}

export interface SavedViews {
  list(dataset: string): Promise<SavedView[]>;
  /** The part of the state that could be read. Views may be old or come from someone else. */
  load(dataset: string, name: string): Promise<Partial<ViewerState>>;
  save(dataset: string, name: string): Promise<void>;
  /** Resolves with what brings the view back, or null if it could not even be read. */
  remove(dataset: string, name: string): Promise<(() => Promise<void>) | null>;
}

/** What was open last, on the computer of the server. `dataset` null: the airspaces alone. */
export interface LastViews {
  opened(signal: AbortSignal): Promise<LastOpened>;
  state(dataset: string | null, signal: AbortSignal): Promise<LastView['state']>;
  /** `keepalive`: the page closes. */
  save(last: LastView, keepalive?: boolean): Promise<void>;
}
