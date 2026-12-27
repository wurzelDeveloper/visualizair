import type { DatasetSummary, SavedView, ViewerApi, ViewerState } from '@visualizair/sdk';

/** What the page needs from outside. The real one talks to the server; tests bring their own. */
export interface Services {
  viewer: ViewerApi;
  datasets(): Promise<DatasetSummary[]>;
  views: SavedViews;
}

export interface SavedViews {
  list(dataset: string): Promise<SavedView[]>;
  /** The part of the state that could be read. Views may be old or come from someone else. */
  load(dataset: string, name: string): Promise<Partial<ViewerState>>;
  save(dataset: string, name: string): Promise<void>;
  /** Resolves with what brings the view back, or null if it could not even be read. */
  remove(dataset: string, name: string): Promise<(() => Promise<void>) | null>;
}
