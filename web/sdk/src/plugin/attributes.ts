import type { Api } from '../api.ts';
import { isAbort } from '../api.ts';
import type { OpenDataset } from '../types.ts';
import { LoadedAttributes } from './attributeTable.ts';
import { attributesOfPoints } from './points.ts';
import { readsLabels } from './readsLabels.ts';
import { AnalysisError, type JobAnswers, runJob } from './run.ts';
import type { AttributesApi, AttributesState, ListedAttributes, PluginInfo } from './types.ts';

/** One label often follows another. What reads labels is calculated again after a rest of so long. */
const REST_MS = 1500;

export interface AttributesParts extends JobAnswers {
  api: JobAnswers['api'] & Pick<Api, 'startAttributes'>;
  /** The open dataset, or null. */
  current(): Pick<OpenDataset, 'detail' | 'flights'> | null;
  plugins(): readonly PluginInfo[];
  /** The versions of all label sets as one text; null until they are known. */
  labels?(): string | null;
  /** A table that the filter uses has come, will not come, or is out of date. */
  onSettled(): void;
  onError(error: unknown, summary: string): void;
}

interface Entry {
  state: AttributesState & { table: LoadedAttributes | null };
  running: { controller: AbortController; table: Promise<LoadedAttributes> } | null;
  /** Of the plugin when the calculation began; null if the list of plugins was not there yet. */
  version: string | null;
  /** Of the labels at that moment, in the same way. */
  labels: string | null;
}

/** Tables that neither a plugin nor the server calculates, such as labels. */
export interface AttributesSource {
  /** What stands before the first dot of the names. */
  readonly owner: string;
  /** For the open recording. The same array until `sourceChanged`. */
  list(): readonly ListedAttributes[];
  load(name: string, signal: AbortSignal): Promise<LoadedAttributes>;
}

const OFF: Entry['state'] = { status: 'off', progress: 0, text: '', error: null, table: null };

/** The tables of attributes for the open recording: each is calculated once, when a filter or the page needs it. */
export class Attributes implements AttributesApi {
  private readonly parts: AttributesParts;
  private readonly entries = new Map<string, Entry>();
  private readonly listeners = new Set<() => void>();
  /** Names that the filter uses. */
  private needed: readonly string[] = [];
  private readonly sources = new Map<string, AttributesSource>();
  /** Until nobody has labelled for a moment. */
  private rest: ReturnType<typeof setTimeout> | undefined;
  /** The list, and from what it was made. */
  private listed: { parts: readonly unknown[]; list: readonly ListedAttributes[] } = { parts: [], list: [] };

  constructor(parts: AttributesParts) {
    this.parts = parts;
  }

  get list(): readonly ListedAttributes[] {
    const plugins = this.parts.plugins();
    const detail = this.parts.current()?.detail ?? null;
    const others = [...this.sources.values()].map((source) => source.list());
    const parts = [plugins, detail, ...others];
    if (parts.length !== this.listed.parts.length || parts.some((part, i) => part !== this.listed.parts[i])) {
      const ofPlugins = plugins.flatMap((plugin) =>
        plugin.attributes.map((info) => ({ ...info, name: `${plugin.id}.${info.id}`, plugin: plugin.id })),
      );
      const list = [...ofPlugins, ...(detail ? attributesOfPoints(detail) : []), ...others.flat()];
      this.listed = { parts, list };
    }
    return this.listed.list;
  }

  addSource(source: AttributesSource): void {
    this.sources.set(source.owner, source);
    this.sourceChanged(source.owner);
  }

  /** Its list is another one. What the filter needs and could not be found before is looked for again. */
  sourceChanged(owner: string): void {
    for (const name of this.needed) {
      const isListed = ownerPart(name) === owner && this.list.some((entry) => entry.name === name);
      if (isListed && this.state(name).status === 'failed') this.loadForFilter(name);
    }
    this.publish();
  }

  /** Puts a changed table in the place of the old one, without a moment in between in which nothing is there. */
  replace(name: string, table: LoadedAttributes): void {
    const entry = this.entryOf(name);
    stop(entry);
    this.settle(name, entry, { ...OFF, status: 'ready', progress: 1, table });
  }

  state(name: string): Entry['state'] {
    return this.entries.get(name)?.state ?? OFF;
  }

  /** The table for a filter, null as long as there is none. */
  readonly table = (name: string): LoadedAttributes | null => this.state(name).table;

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  load(name: string): Promise<LoadedAttributes> {
    const { state, running } = this.entries.get(name) ?? {};
    if (running) return running.table;
    if (state?.status === 'ready') return Promise.resolve(state.table!);
    return this.start(name);
  }

  cancel(name: string): void {
    const entry = this.entries.get(name);
    if (!entry?.running) return;
    stop(entry);
    this.tell(entry, { ...OFF, table: entry.state.table });
    if (this.needed.includes(name)) this.parts.onSettled();
  }

  /**
   * The names that the filter uses now. What is missing is loaded, but not again after a failure or a cancel: then
   * somebody has to ask for it.
   */
  need(names: readonly string[]): void {
    const before = this.needed;
    this.needed = names;
    for (const name of names) {
      const isAsked = before.includes(name) && this.entries.has(name);
      if (!isAsked && this.state(name).status !== 'ready') this.loadForFilter(name);
    }
  }

  /** Names that the filter uses and whose table is on its way, also in the place of one that is out of date. */
  waiting(): string[] {
    return this.needed.filter((name) => this.state(name).status === 'loading');
  }

  /** Another list of plugins: a new version may calculate something else. */
  pluginsChanged(): void {
    const plugins = this.parts.plugins();
    let isWaiting = false;
    for (const [name, entry] of [...this.entries]) {
      const version = plugins.find(({ id }) => id === ownerPart(name))?.version ?? null;
      // A plugin that has disappeared leaves the table that it made: that is still right for this recording.
      if (version === null || version === entry.version) continue;
      if (entry.version === null) {
        entry.version = version;
        continue;
      }
      const isWanted = entry.running !== null || this.needed.includes(name);
      stop(entry);
      isWaiting ||= isWanted;
      if (isWanted) this.loadForFilter(name);
      else this.entries.delete(name);
    }
    this.publish();
    // Whoever exports or calculates now has to wait for them.
    if (isWaiting) this.parts.onSettled();
  }

  /** Somebody has labelled: tables that read labels are out of date. Until the new ones come, the filter uses the old ones. */
  labelsChanged(): void {
    const labels = this.parts.labels?.() ?? null;
    if (labels === null) return;
    const plugins = this.parts.plugins();
    let isChanged = false;
    for (const [name, entry] of [...this.entries]) {
      const before = entry.labels;
      if (before === labels || !readsLabels(plugins, ownerPart(name))) continue;
      entry.labels = labels;
      if (before === null) continue;
      isChanged = true;
      const isWanted = entry.state.status === 'loading' || this.needed.includes(name);
      stop(entry);
      if (isWanted) entry.state = { ...OFF, status: 'loading', table: entry.state.table };
      else this.entries.delete(name);
    }
    if (!isChanged) return;
    this.publish();
    this.parts.onSettled();
    clearTimeout(this.rest);
    this.rest = setTimeout(() => {
      for (const [name, { state, running }] of [...this.entries])
        if (state.status === 'loading' && !running) this.loadForFilter(name);
    }, REST_MS);
  }

  /** The dataset closes. The tables number the flights of that one. */
  clear(): void {
    clearTimeout(this.rest);
    for (const entry of this.entries.values()) stop(entry);
    this.entries.clear();
    this.needed = [];
    this.publish();
  }

  destroy(): void {
    this.listeners.clear();
    this.clear();
  }

  private loadForFilter(name: string): void {
    this.start(name).catch((error: unknown) => {
      if (isAbort(error)) return;
      if (!this.needed.includes(name)) return;
      const message = `The filter "${this.titleOf(name)}" hides nothing, because its values could not be calculated`;
      this.parts.onError(error, message);
    });
  }

  private start(name: string): Promise<LoadedAttributes> {
    const open = this.parts.current();
    if (!open) return Promise.reject(new Error('No dataset is open'));
    const entry = this.entryOf(name);
    entry.labels = this.parts.labels?.() ?? null;
    entry.version = this.parts.plugins().find(({ id }) => id === ownerPart(name))?.version ?? null;
    const controller = new AbortController();
    const running = { controller, table: this.calculate(name, entry, open, controller.signal) };
    entry.running = running;
    this.tell(entry, { ...OFF, status: 'loading', table: entry.state.table });
    running.table.then(
      (table) => {
        if (entry.running === running)
          this.settle(name, entry, { ...OFF, status: 'ready', progress: 1, table });
      },
      (error: unknown) => {
        if (entry.running === running)
          this.settle(name, entry, { ...OFF, status: 'failed', error: explained(error) });
      },
    );
    return running.table;
  }

  private async calculate(
    name: string,
    entry: Entry,
    { detail, flights }: Pick<OpenDataset, 'detail' | 'flights'>,
    signal: AbortSignal,
  ): Promise<LoadedAttributes> {
    const source = this.sources.get(ownerPart(name));
    if (source) {
      const table = await source.load(name, signal);
      signal.throwIfAborted();
      return table;
    }
    const { api } = this.parts;
    const result = await runJob(
      this.parts,
      () => api.startAttributes(name, detail.id),
      signal,
      ({ progress, text }) => {
        if (!signal.aborted) this.tell(entry, { ...entry.state, status: 'loading', progress, text });
      },
    );
    const { info } = result;
    const [first] = info.tables;
    if (!first) throw new AnalysisError('The plugin returned no table', null);
    // The numbers of the flights would belong to other ones.
    if (info.datasetVersion !== detail.version) {
      throw new AnalysisError('The recording has changed. Open it again', null);
    }
    const rows = await result.table(first.name);
    signal.throwIfAborted();
    if (first.truncated) throw new AnalysisError('The table has too many rows for the page', null);
    const { title, notes } = info;
    return new LoadedAttributes({ title, notes, columns: first.columns, info }, rows, flights);
  }

  private entryOf(name: string): Entry {
    let entry = this.entries.get(name);
    if (!entry) this.entries.set(name, (entry = { state: OFF, running: null, version: null, labels: null }));
    return entry;
  }

  private settle(name: string, entry: Entry, state: Entry['state']): void {
    entry.running = null;
    this.tell(entry, state);
    if (this.needed.includes(name)) this.parts.onSettled();
  }

  private titleOf(name: string): string {
    return this.list.find((entry) => entry.name === name)?.title ?? name;
  }

  private tell(entry: Entry, state: Entry['state']): void {
    entry.state = state;
    this.publish();
  }

  private publish(): void {
    for (const listener of [...this.listeners]) listener();
  }
}

/** Whatever comes of it then belongs to nobody any more. */
function stop(entry: Entry): void {
  entry.running?.controller.abort();
  entry.running = null;
}

/** The id of the plugin, "points", or the owner of a source. */
const ownerPart = (name: string): string => name.split('.')[0]!;

function explained(error: unknown): NonNullable<AttributesState['error']> {
  const message = error instanceof Error ? error.message : String(error);
  return { message, detail: error instanceof AnalysisError ? error.detail : null };
}
