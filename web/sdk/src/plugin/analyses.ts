import { isAbort } from '../api.ts';
import type { Box } from '../state.ts';
import { equal } from '../store.ts';
import type { FlightFilter, Moments, OpenDataset, ResolvedStyle, Store, ViewerState } from '../types.ts';
import { type CustomDrawer, defaultOpacity, resultLayer, type ResultLayerView } from './layers.ts';
import { readsLabels } from './readsLabels.ts';
import { LoadedResult } from './result.ts';
import { AnalysisError, runAnalysis, type ServerAnswers } from './run.ts';
import { hasScope, Scopes } from './scope.ts';
import type {
  AnalysesApi,
  AnalysisInfo,
  AttributeTable,
  Job,
  PageScope,
  PluginInfo,
  ResultLayer,
  ShownAnalysis,
  ShownResult,
} from './types.ts';
import { valueText } from './format.ts';

/** An analysis that follows the filters waits until they have rested for so long. */
const FOLLOW_MS = 400;

export interface AnalysesParts extends ServerAnswers {
  store: Store<ViewerState>;
  /** The open dataset, or null. */
  current(): OpenDataset | null;
  style(): ResolvedStyle;
  /** The table for a filter, or null. */
  attributes?(name: string): AttributeTable | null;
  /** The time limits for events, see `ViewerApi.moments`. */
  moments?(): Moments | null;
  /** The versions of all label sets as one text; null until they are known. */
  labels?(): string | null;
  plugins(): readonly PluginInfo[];
  custom: CustomDrawer;
  /** Why the layer of a plugin is not on the map, or null. */
  layerError(id: string): string | null;
  openDataset(id: string): Promise<void>;
  /** The map needs a new picture. */
  redraw(): void;
  /** Moves the map only as far as it takes to see this box. */
  reveal(box: Box): void;
  onError(error: unknown, summary: string): void;
}

/** What is known about an analysis on the page, beside the wish in the state. */
interface Entry {
  readonly analysis: string;
  params: Record<string, unknown>;
  running: { controller: AbortController; job: Job } | null;
  /** For what the last calculation was started, and for what the result was made. */
  asked: Basis | null;
  made: Basis | null;
  result: LoadedResult | null;
  layers: ResultLayerView[];
  /** The row that the map shows, of a table whose rows are places and have no flights. */
  chosen: ShownResult['chosen'];
  error: ShownResult['error'];
  timer: ReturnType<typeof setTimeout> | undefined;
  /** It came back with a view. There the user may have shown the tracks again that the first result had hidden. */
  isRestored: boolean;
}

/** What a result depends on: parameters and filters as text, and the version of the plugin. */
interface Basis {
  request: string;
  /** Null until the list of plugins has arrived. */
  version: string | null;
  /** Of the labels, if the analysis can read them. Null: not known, or it cannot. */
  labels: string | null;
  /** For people: the request has only the flights that pass it. */
  filter: FlightFilter | null;
}

/** Of a result that a notebook made with its own filters. No filters of the page give the same. */
const ELSEWHERE: Basis = { request: 'made elsewhere', version: null, labels: null, filter: null };

const isSame = (a: Basis | null, b: Basis | null): boolean =>
  a?.request === b?.request &&
  (['version', 'labels'] as const).every((key) => a?.[key] === b?.[key] || !a?.[key] || !b?.[key]);

/** A job that the server does not know yet. */
const soon = (title: string, text = ''): Job => ({
  ...{ id: '', kind: 'analysis', title, state: 'waiting', progress: 0, text, result: null, error: null },
  ...{ source: null, signIn: null },
});

/**
 * Starts, follows and ends the analyses that the state names, and keeps their results. The state is the wish; the entries
 * here follow it, whoever changes it: the page, a plugin or a saved view.
 */
export class Analyses implements AnalysesApi {
  private readonly parts: AnalysesParts;
  private readonly scopes: Scopes;
  private readonly entries = new Map<string, Entry>();
  private readonly listeners = new Set<() => void>();
  private shown: readonly ShownResult[] = [];
  private restoring = false;

  constructor(parts: AnalysesParts) {
    this.parts = parts;
    this.scopes = new Scopes(parts.attributes, parts.moments);
  }

  get list(): readonly ShownResult[] {
    return this.shown;
  }

  scope(analysis?: string): PageScope | null {
    const open = this.parts.current();
    return open && this.scopes.page(analysis ?? null, open, this.parts.store.get());
  }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  // ---------------------------------------------------------------- what the page asks for

  run(analysis: string, params: Record<string, unknown> = {}, { follow }: { follow?: boolean } = {}): void {
    if (!this.parts.current()) return;
    const { analyses } = this.parts.store.get();
    const old = analyses.find((shown) => shown.analysis === analysis);
    const running = this.entries.get(analysis)?.running;
    const shown = { analysis, params, follow: follow ?? old?.follow ?? false, layers: old?.layers ?? {} };
    this.parts.store.set({ analyses: [shown, ...analyses.filter((other) => other !== old)] });
    const entry = this.entries.get(analysis);
    // For another analysis or other parameters, the change of the state has started it already.
    if (entry && entry.running === running) this.start(entry);
  }

  again(analysis: string): void {
    const entry = this.entries.get(analysis);
    if (entry) this.start(entry);
  }

  cancel(analysis: string): void {
    const entry = this.entries.get(analysis);
    if (!entry?.running) return;
    if (!entry.result) return this.close(analysis);
    this.stop(entry);
    // Or it would begin anew with the next change.
    this.setFollow(analysis, false);
    this.publish();
  }

  close(analysis: string): void {
    const { store } = this.parts;
    const { analyses, showTracks } = store.get();
    const hidTracks = this.entries.get(analysis)?.result?.info.hideTracks ?? false;
    const isNeeded = [...this.entries.values()].some(
      (entry) => entry.analysis !== analysis && entry.result?.info.hideTracks,
    );
    store.set({
      analyses: analyses.filter((shown) => shown.analysis !== analysis),
      showTracks: showTracks || (hidTracks && !isNeeded),
    });
  }

  setFollow(analysis: string, follow: boolean): void {
    this.change(analysis, (shown) => ({ ...shown, follow }));
  }

  setLayer(analysis: string, layer: string, change: { visible?: boolean; opacity?: number }): void {
    this.change(analysis, (shown) => ({
      ...shown,
      layers: { ...shown.layers, [layer]: { ...shown.layers[layer], ...change } },
    }));
  }

  async chooseRow(analysis: string, name: string, row: number): Promise<void> {
    const { store } = this.parts;
    const open = this.parts.current();
    const result = this.entries.get(analysis)?.result;
    if (!open || !result) return;
    const table = await result.table(name);
    const { info } = table;
    if (!info.flights) return this.choosePlace(analysis, name, row);
    const { on, table: otherName, flight } = info.flights;
    const other = await result.table(otherName);
    if (this.parts.current()?.detail !== open.detail) return;
    const wanted = table.get(on, row);
    const matches = other.asFlights().column(on)!;
    const flights = other.numbers(flight);
    const ids = new Set<number>();
    for (let i = 0; i < flights.length; i++) if (matches[i] === wanted) ids.add(flights[i]!);
    ids.delete(NaN);
    const column = info.columns.find((entry) => entry.name === on);
    const label = `${valueText(wanted, column ?? { name: on, kind: 'text', decimals: null })}: ${other.info.title}`;
    const { filter } = store.get();
    const chosen: FlightFilter['flights'] = {
      ...{ ids: [...ids].sort((a, b) => a - b), label },
      ...{ version: open.detail.version, from: analysis },
    };
    // Whoever asks for flights wants to see them, also if the result has hidden the tracks.
    if (equal(filter.flights, chosen)) store.set({ filter: { ...filter, flights: null } });
    else store.set({ filter: { ...filter, flights: chosen }, showTracks: true });
  }

  /** Marks the place of a row on the map and goes there. The same row again takes the mark away. */
  private choosePlace(analysis: string, table: string, row: number): void {
    const entry = this.entries.get(analysis);
    const layers = entry?.layers.filter(({ spec, hasPlaces }) => hasPlaces && spec.table === table) ?? [];
    if (!entry || layers.length === 0) return;
    const chosen = { table, row };
    entry.chosen = equal(entry.chosen, chosen) ? null : chosen;
    const place = entry.chosen && layers[0]!.placeOf(row);
    if (place) {
      const change = this.wish(entry)?.layers ?? {};
      const isSeen = layers.some(({ spec }) => change[spec.id]?.visible ?? spec.visible);
      if (!isSeen) this.setLayer(analysis, layers[0]!.spec.id, { visible: true });
      this.parts.reveal(place);
    }
    this.publish();
    this.parts.redraw();
  }

  /** A notebook has made a result and wants to see it here. */
  async showStored(id: string): Promise<void> {
    const { api, store } = this.parts;
    try {
      const info = await api.result(id);
      if (this.parts.current()?.detail.id !== info.dataset) await this.parts.openDataset(info.dataset);
      const open = this.parts.current();
      if (open?.detail.id !== info.dataset) return;
      const result = new LoadedResult(info, api);
      const { analysis, params } = info;
      const old = this.entries.get(analysis);
      if (old) this.stop(old);
      const entry = old ?? this.create(analysis, params);
      entry.params = params;
      this.entries.set(analysis, entry);
      const running = { controller: new AbortController(), job: soon(info.title) };
      const isOfPage = hasScope(info, this.scope(analysis)!, open.detail.version, open.flights.length);
      const basis = isOfPage ? this.basisOf(entry) : ELSEWHERE;
      Object.assign(entry, { running, asked: basis });
      const rest = store.get().analyses.filter((shown) => shown.analysis !== analysis);
      store.set({ analyses: [{ analysis, params, follow: false, layers: {} }, ...rest] });
      await this.take(entry, result, basis, running);
    } catch (error) {
      this.parts.onError(error, 'The result from the notebook could not be shown');
    }
  }

  private change(analysis: string, make: (shown: ShownAnalysis) => ShownAnalysis): void {
    const { store } = this.parts;
    const { analyses } = store.get();
    store.set({ analyses: analyses.map((shown) => (shown.analysis === analysis ? make(shown) : shown)) });
  }

  // ---------------------------------------------------------------- what the viewer reports

  /** Filters, time window or a plugin have changed. */
  scopeChanged(): void {
    if (this.entries.size === 0) return;
    let isNew = false;
    const { areaProblem = null } = this.parts.current() ?? {};
    for (const entry of this.entries.values()) {
      const basis = this.basisOf(entry);
      const shown = this.shown.find(({ analysis }) => analysis === entry.analysis);
      isNew ||= shown !== undefined && shown.stale !== this.isStale(entry, basis);
      // It waited for the flights in the area of the filter, or for attributes.
      if (entry.running && entry.asked === null && (basis !== null || areaProblem !== null))
        this.start(entry);
      else this.followLater(entry, basis);
    }
    if (isNew) this.publish();
  }

  /** Style or mode changed, or a layer of a plugin failed or was replaced. */
  refresh(): void {
    if (this.entries.size > 0) this.publish();
  }

  /** `change` replaces the state by that of a saved view or of a dataset that was opened. Everything then runs once. */
  restore(change: () => void): void {
    this.restoring = true;
    try {
      change();
      this.sync();
    } finally {
      this.restoring = false;
    }
    for (const entry of this.entries.values()) {
      if (!entry.running && this.isStale(entry, this.basisOf(entry))) this.start(entry);
    }
  }

  /** The dataset closes, and with it everything that was calculated from it. */
  clear(): void {
    for (const entry of this.entries.values()) this.remove(entry);
    this.publish();
  }

  /** The map was made anew, and the old one has thrown away all layers. */
  forgetLayers(): void {
    for (const { layers } of this.entries.values()) for (const layer of layers) layer.forget();
  }

  /** The layers of all results, the newest analysis on top, with what the user has set. */
  *views(): Generator<{ layer: ResultLayerView; visible: boolean; opacity: number; chosen: number | null }> {
    if (this.entries.size === 0) return;
    for (const shown of this.parts.store.get().analyses.toReversed()) {
      const entry = this.entries.get(shown.analysis);
      for (const layer of entry?.layers ?? []) {
        const { id, visible } = layer.spec;
        const change = shown.layers[id];
        const { chosen } = entry!;
        yield {
          ...{ layer, visible: change?.visible ?? visible },
          opacity: change?.opacity ?? defaultOpacity(layer.spec),
          chosen: chosen?.table === layer.spec.table ? chosen.row : null,
        };
      }
    }
  }

  destroy(): void {
    this.clear();
    this.listeners.clear();
  }

  // ---------------------------------------------------------------- calculating

  /** Brings the entries in line with the state. The viewer calls this after it has applied the filters. */
  sync(): void {
    if (!this.parts.current()) return;
    const { analyses } = this.parts.store.get();
    for (const entry of this.entries.values()) {
      if (analyses.some(({ analysis }) => analysis === entry.analysis)) continue;
      this.remove(entry);
    }
    for (const { analysis, params } of analyses) {
      const entry = this.entries.get(analysis);
      if (entry && equal(entry.params, params)) {
        this.followLater(entry, this.basisOf(entry));
        continue;
      }
      const next = entry ?? this.create(analysis, params);
      next.params = params;
      this.entries.set(analysis, next);
      this.start(next);
    }
    this.publish();
    this.parts.redraw();
  }

  private create(analysis: string, params: Record<string, unknown>): Entry {
    return {
      ...{ analysis, params, running: null, asked: null, made: null, result: null, layers: [], error: null },
      ...{ timer: undefined, chosen: null, isRestored: this.restoring },
    };
  }

  private remove(entry: Entry): void {
    this.stop(entry);
    for (const layer of entry.layers) this.parts.custom.end(layer);
    this.entries.delete(entry.analysis);
  }

  private followLater(entry: Entry, basis: Basis | null): void {
    clearTimeout(entry.timer);
    entry.timer = undefined;
    const isWanted = this.wish(entry)?.follow && basis !== null && !isSame(basis, entry.asked);
    if (isWanted && (entry.asked !== null || !entry.running)) {
      entry.timer = setTimeout(() => this.start(entry), FOLLOW_MS);
    }
  }

  private stop(entry: Entry): void {
    clearTimeout(entry.timer);
    entry.timer = undefined;
    entry.running?.controller.abort();
    entry.running = null;
  }

  private start(entry: Entry): void {
    const open = this.parts.current();
    if (!open) return;
    this.stop(entry);
    const { analysis } = entry;
    const scope = this.scopes.of(analysis, open, this.parts.store.get());
    const title = this.titleOf(entry);
    const waiting = scope
      ? ''
      : `Waiting for the ${open.searching ? 'flights in the area' : 'values of a filter'}`;
    const running = { controller: new AbortController(), job: soon(title, waiting) };
    entry.running = running;
    entry.error = null;
    entry.asked = null;
    if (!scope && open.areaProblem !== null) {
      entry.running = null;
      entry.error = {
        message:
          'It cannot run, because the flights in the area of the filter are not known. Remove that filter.',
        detail: open.areaProblem,
      };
    }
    this.publish();
    if (!scope) return; // `scopeChanged` comes when the filters are complete
    const basis = this.basisOf(entry)!;
    entry.asked = basis;
    const request = { dataset: open.detail.id, params: this.paramsOf(entry), scope };
    runAnalysis(this.parts, analysis, request, running.controller.signal, (job) => {
      if (entry.running !== running) return;
      running.job = job;
      this.publish();
    })
      .then((result) => this.take(entry, result, basis, running))
      .catch((error: unknown) => {
        if (entry.running !== running) return;
        entry.running = null;
        entry.error = isAbort(error) ? null : explained(error);
        this.publish();
      });
  }

  /** Puts a result in the place of the old one, as soon as everything that is drawn is there. */
  private async take(
    entry: Entry,
    result: LoadedResult,
    basis: Basis | null,
    running: Entry['running'],
  ): Promise<void> {
    const { info } = result;
    const tables = await Promise.all(info.layers.map(({ table }) => result.table(table)));
    if (entry.running !== running) return;
    const layers = info.layers.map((spec, i) =>
      resultLayer(entry.analysis, spec, tables[i]!, this.parts.custom),
    );
    const isFirst = entry.result === null;
    for (const layer of entry.layers) this.parts.custom.end(layer);
    Object.assign(entry, {
      running: null,
      error: null,
      result,
      layers,
      made: basis,
      asked: basis,
      chosen: null,
    });
    const { store } = this.parts;
    if (isFirst && info.hideTracks && !entry.isRestored) store.set({ showTracks: false });
    this.publish();
    this.parts.redraw();
    this.followLater(entry, this.basisOf(entry));
  }

  /** What a calculation of now would depend on. Null while the filters are not complete. */
  private basisOf(entry: Entry): Basis | null {
    const { analysis } = entry;
    const open = this.parts.current();
    const state = this.parts.store.get();
    const scope = open && this.scopes.of(analysis, open, state);
    if (!scope) return null;
    const plugin = this.parts.plugins().find(({ id }) => id === analysis.split('.')[0]);
    const { filter } = state;
    return {
      request: JSON.stringify([this.paramsOf(entry), scope]),
      version: plugin?.version ?? null,
      labels: this.readsLabels(analysis) ? (this.parts.labels?.() ?? null) : null,
      // The analysis from whose table flights were chosen goes on counting all of them.
      filter: filter.flights?.from === analysis ? { ...filter, flights: null } : filter,
    };
  }

  private readsLabels(analysis: string): boolean {
    const [plugin, name] = analysis.split('.');
    return readsLabels(this.parts.plugins(), plugin!, name);
  }

  private infoOf(analysis: string): AnalysisInfo | undefined {
    const [plugin, name] = analysis.split('.');
    const { analyses } = this.parts.plugins().find(({ id }) => id === plugin) ?? {};
    return analyses?.find(({ id }) => id === name);
  }

  /** Without those that the plugin does not have any more, for example in a saved view. The server would refuse them. */
  private paramsOf({ analysis, params }: Entry): Record<string, unknown> {
    const known = this.infoOf(analysis)?.parameters.properties;
    if (!known) return params;
    return Object.fromEntries(Object.entries(params).filter(([name]) => Object.hasOwn(known, name)));
  }

  private isStale(entry: Entry, basis: Basis | null): boolean {
    if (entry.result === null) return false;
    // Whatever it was made from, it is not what the page shows while an area hides nothing.
    if (basis === null) return this.parts.current()?.areaProblem != null;
    return !isSame(basis, entry.made);
  }

  // ---------------------------------------------------------------- telling

  private wish({ analysis }: Entry): ShownAnalysis | undefined {
    return this.parts.store.get().analyses.find((shown) => shown.analysis === analysis);
  }

  private titleOf({ analysis, result }: Entry): string {
    return this.infoOf(analysis)?.title ?? result?.info.title ?? analysis;
  }

  private publish(): void {
    const { analyses } = this.parts.store.get();
    this.shown = analyses.flatMap((wish) => {
      const entry = this.entries.get(wish.analysis);
      if (!entry) return [];
      return [
        {
          ...{
            analysis: wish.analysis,
            title: this.titleOf(entry),
            params: entry.params,
            follow: wish.follow,
          },
          ...{ job: entry.running?.job ?? null, result: entry.result, error: entry.error },
          stale: this.isStale(entry, this.basisOf(entry)),
          ...{ isFromElsewhere: entry.made === ELSEWHERE, filter: entry.made?.filter ?? null },
          chosen: entry.chosen,
          layers: entry.layers.map((layer) => this.describe(layer, wish)),
        },
      ];
    });
    for (const listener of [...this.listeners]) listener();
  }

  private describe(layer: ResultLayerView, wish: ShownAnalysis): ResultLayer {
    const { spec } = layer;
    const change = wish.layers[spec.id];
    return {
      spec,
      visible: change?.visible ?? spec.visible,
      opacity: change?.opacity ?? defaultOpacity(spec),
      legend: layer.legend(this.parts.style()),
      error: this.parts.layerError(layer.id),
    };
  }
}

function explained(error: unknown): NonNullable<ShownResult['error']> {
  const message = error instanceof Error ? error.message : String(error);
  return { message, detail: error instanceof AnalysisError ? error.detail : null };
}
