import type { Layer } from '@deck.gl/core';
import type { TrackRamp } from '@visualizair/tracks';
import { Aero } from './aero/aero.ts';
import {
  Api,
  ApiError,
  type AreaSearch,
  type SearchedArea,
  isAbort,
  type ServerConfig,
  type ServerEvent,
} from './api.ts';
import { Emitter } from './emitter.ts';
import { visibleFlights } from './filter.ts';
import { labelsPart } from './flightLabels/columns.ts';
import { FlightLabels } from './flightLabels/flightLabels.ts';
import { FlightLayers } from './flightLayers.ts';
import { Hover } from './hover.ts';
import { DEFAULT_BUDGET, Loader } from './loader.ts';
import { flightsOnMap } from './onMap.ts';
import { PlaybackClock } from './playback.ts';
import { Analyses } from './plugin/analyses.ts';
import { Attributes } from './plugin/attributes.ts';
import { Jobs } from './plugin/jobs.ts';
import { FlightTint } from './plugin/layers.ts';
import { Plugins } from './plugin/plugins.ts';
import { tintFlights } from './plugin/tint.ts';
import { type Hit, Pointer } from './pointer.ts';
import { effective, recurringPeriods } from './recurring.ts';
import type { Insets } from './fit.ts';
import { Stage } from './stage.ts';
import {
  type Box,
  cameraFor,
  datasetDefaults,
  fitState,
  initialState,
  isSameFlight,
  PITCH_3D,
  sameCamera,
} from './state.ts';
import { createStore, equal } from './store.ts';
import { autoOpacity, flightColors, trackLook, trackRamp } from './style/index.ts';
import type {
  DatasetDetail,
  FlightDetail,
  FlightFilter,
  FlightPaint,
  FlightTable,
  Moments,
  OpenDataset,
  ResolvedStyle,
  Store,
  StyleAnswer,
  TrackChunk,
  ViewerApi,
  ViewerEvents,
  ViewerState,
} from './types.ts';

export interface ViewerParts {
  api: Api;
  style: StyleAnswer;
  config: ServerConfig;
}

/** Smaller than this, not even one airport day fits. */
const SMALLEST_BUDGET = 500_000;
/** Selected flights beyond this many are drawn from the loaded chunks and not at the finest level. */
const MOST_DETAILS = 20;
/** Details of flights that stay in memory. */
const KEPT_DETAILS = 50;
const TILT_MS = 700;
/** An area is searched only when time window and altitude band have rested for so long. */
const SEARCH_DELAY_MS = 150;
/** What somebody has drawn and just added should be seen well, and then about half as large as the map. */
const OWN_FILE = { smallest: 150, farther: 1 };
/** The flights on the map are counted this often while something moves. */
const COUNT_INTERVAL_MS = 100;
/** The automatic opacity comes this much closer to its goal: about two thirds of the way in this time. */
const FADE_MS = 250;
/** A difference in opacity that nobody sees. */
const SAME_OPACITY = 0.002;
/** Losing the graphics card twice within this time means that starting again does not help. */
const CONTEXT_LOSS_MS = 20_000;

/** A change of these changes what is shown of the aeronautical data. */
const AERO_KEYS = ['aero', 'altitude', 'view', 'filter'] as const;

/** Asks the server for style and settings and puts the map into an element. Rejects if either is impossible. */
export async function createViewer(container: HTMLElement, api = new Api()): Promise<Viewer> {
  const [style, config] = await Promise.all([api.style(), api.config()]);
  return new Viewer(container, { api, style, config });
}

export class Viewer implements ViewerApi {
  readonly store: Store<ViewerState> = createStore(initialState());
  readonly playback: PlaybackClock;
  readonly jobs: Jobs;
  readonly analyses: Analyses;
  readonly plugins: Plugins;
  readonly attributes: Attributes;
  readonly flightLabels: FlightLabels;
  readonly aero: Aero;
  openWith: ViewerApi['openWith'] = null;
  insets: Insets = { top: 0, right: 0, bottom: 0, left: 0 };

  private readonly container: HTMLElement;
  private readonly api: Api;
  private readonly config: ServerConfig;
  private readonly emitter = new Emitter<ViewerEvents>();
  private readonly hover: Hover;
  private readonly pointer: Pointer;
  private readonly prefersDark = window.matchMedia('(prefers-color-scheme: dark)');
  /** Follows only the event. Whoever reads `matches` in between could make the browser leave out the event. */
  private systemIsDark = this.prefersDark.matches;
  private readonly prefersStill = window.matchMedia('(prefers-reduced-motion: reduce)');
  private readonly stopEvents: () => void;
  private stage: Stage | null = null;
  private lostContextAt = -Infinity;
  private readonly toldErrors = new Set<string>();
  /** Errors from the time before anybody listened. */
  private untoldErrors: ViewerEvents['error'][] = [];
  private destroyed = false;

  private answer: StyleAnswer;
  private stylesAsked: AbortController | null = null;
  private open: OpenDataset | null = null;
  private placeNow: ViewerApi['place'] = null;
  /** The airspaces were opened without a camera, and nobody knows yet where the data is. */
  private unplaced: 'anywhere' | 'as before' | null = null;
  private opening: AbortController | null = null;
  private loader: Loader | null = null;
  private layers: FlightLayers | null = null;
  private maxPoints = DEFAULT_BUDGET;

  private chunks: TrackChunk[] = [];
  private colors: Uint8Array = new Uint8Array();
  private ramp: TrackRamp | null = null;
  /** What gave the tracks their colours, if that were labels. */
  private painted: FlightPaint | null = null;
  /** The layers of results that give the tracks their colours now. */
  private tints: FlightTint[] = [];
  /** What the map shows. During playback the state follows this a few times per second. */
  private live: { window: [number, number]; cursor: number | null };
  private spans: Float64Array | null = null;
  /** The last answer of `moments`, and that with which the filter was applied. */
  private limits: Moments | null = null;
  private appliedMoments: Moments | null = null;
  private altitudeScale = 0;
  private tilt: { from: number; to: number; begin: number } | null = null;
  private hovered: number | null = null;
  private hoveredRow: Extract<Hit, { kind: 'row' }> | null = null;
  private hoversProcedure = false;
  private highlighted: number | null = null;
  private moment: { flight: number; time: number } | null = null;
  private details = new Map<number, Promise<FlightDetail>>();
  /** Ends with the open dataset. */
  private closing = new AbortController();
  private search: { area: AreaSearch; controller: AbortController } | null = null;

  private onMapNow = 0;
  private shownNow: Uint8Array | null = null;
  private countTimer: ReturnType<typeof setTimeout> | undefined;
  private countedAt = -Infinity;
  /** After one that took long, the next count waits longer. */
  private countPause = COUNT_INTERVAL_MS;
  private opacityNow = autoOpacity(0);
  private fadedAt: number | null = null;

  private frame: number | null = null;
  private dirty = false;
  /** True while the state of a new dataset is set. */
  private switching = false;

  constructor(container: HTMLElement, { api, style, config }: ViewerParts) {
    this.container = container;
    this.api = api;
    this.answer = style;
    this.config = config;
    this.live = { window: this.store.get().timeWindow, cursor: null };
    this.playback = new PlaybackClock({
      period: () => (this.open ? [this.open.detail.start, this.open.detail.end] : [0, 0]),
      periods: () => this.spans,
      window: () => this.store.get().timeWindow,
      show: (window, cursor, settled) => {
        this.live = { window, cursor };
        this.followWindow();
        if (settled) this.store.set({ timeWindow: window, cursor });
      },
      onSettings: (playback) => this.store.set({ playback }),
      requestFrame: () => this.requestFrame(),
    });
    this.jobs = new Jobs(api);
    const shared = {
      ...{ api, jobs: this.jobs, store: this.store },
      // While a dataset opens, the state is already the new one and the filters are not yet applied.
      current: () => (this.switching ? null : this.open),
    };
    this.attributes = new Attributes({
      ...{ api, jobs: this.jobs },
      // Also while a dataset opens: its filter asks for the tables at once.
      current: () => this.open,
      plugins: () => this.plugins.list,
      labels: () => this.flightLabels.version,
      onSettled: () => this.open && this.applyFilter(),
      onError: (error, summary) => this.tell(error, summary),
    });
    this.flightLabels = new FlightLabels({
      ...{ api, attributes: this.attributes },
      current: () => this.open,
      onChange: () => {
        this.attributes.labelsChanged();
        this.analyses.scopeChanged();
      },
    });
    this.attributes.onChange(() => {
      if (this.painted !== this.paint) this.color();
    });
    this.plugins = new Plugins({
      ...shared,
      analyses: { run: (analysis, params) => this.analyses.run(analysis, params) },
      shown: () => this.shownNow,
      detail: (flightId) => this.detail(flightId),
      look: () => this.look,
      mode: () => this.mode,
      onData: (listener) => {
        const stops = [this.emitter.on('dataset', listener), this.emitter.on('filtered', listener)];
        return () => stops.forEach((stop) => stop());
      },
      onStyle: (listener) => this.emitter.on('style', listener),
      flyTo: (box) => this.stage?.flyTo(box, this.insets),
      moveTo: (moved) => this.stage?.easeTo(moved),
      screenshot: () => this.screenshot(),
      notify: (message) => this.emitter.emit('notice', message),
      onChange: (what) => this.onPlugins(what),
    });
    this.analyses = new Analyses({
      ...shared,
      style: () => this.look,
      attributes: this.attributes.table,
      moments: () => this.moments,
      labels: () => this.flightLabels.version,
      plugins: () => this.plugins.list,
      custom: this.plugins,
      layerError: (id) => this.plugins.layerError(id),
      openDataset: (id) => this.openItself(id),
      redraw: () => this.showResults(),
      reveal: (box) => this.stage?.reveal(box, this.insets),
      onError: (error, summary) => this.tell(error, summary),
    });
    this.aero = new Aero({
      ...{ api, store: this.store },
      style: () => this.look,
      flyTo: (box, places) => {
        const { mode, exaggeration } = this.store.get().view;
        const scale = mode === '3d' ? exaggeration : 0;
        const drawn = places?.map(([x, y, metres]) => [x, y, metres * scale] as const);
        this.stage?.flyTo(box, this.insets, drawn);
      },
      reveal: (box) => this.stage?.reveal(box, this.insets, OWN_FILE),
      // Beside flights, the map is where somebody wants to see the flights.
      arrived: (box) => {
        if (this.placeNow === 'airspace' && !this.stage?.shows(box)) this.stage?.flyTo(box, this.insets);
      },
      redraw: () => this.redraw(),
      onChange: () => {
        this.findPlace();
        this.emitter.emit('aero', this.aero);
      },
      onError: (error, summary) => this.tell(error, summary),
    });
    this.pointer = new Pointer({
      stage: () => this.stage,
      analyses: this.analyses,
      plugins: this.plugins,
      proceduresAt: (x, y) => this.aero.proceduresAt(x, y),
    });
    this.hover = new Hover({
      pick: (x, y) => this.pointer.at(x, y),
      isBusy: () => this.playback.playing || (this.stage?.isMoving ?? false),
      onHover: (hover) => this.onHover(hover),
    });
    this.stage = this.createStage();
    this.store.subscribe(null, (state, changed) => this.onState(state, changed));
    this.prefersDark.addEventListener('change', this.onPrefersDark);
    this.stopEvents = api.events(
      (event) => this.onServer(event),
      () => {
        void this.reloadStyle();
        void this.reloadDatasets();
        void this.reloadPlugins();
        void this.aero.reload();
        this.flightLabels.reconnected();
        if (this.open?.areaProblem) this.searchAgain();
      },
    );
    void this.reloadPlugins();
    void this.aero.reload();
    void this.flightLabels.reload();
  }

  private onServer(event: ServerEvent): void {
    switch (event.type) {
      case 'style':
        return void this.reloadStyle();
      case 'datasets':
        return void this.reloadDatasets();
      case 'plugins':
        return void this.reloadPlugins();
      case 'aero':
        void this.aero.reload();
        // Other data may have other borders under the same name.
        if (this.search && 'airspace' in this.search.area) this.searchAgain();
        return;
      case 'labels':
        return this.flightLabels.receive(event);
      case 'job':
        this.jobs.receive(event.job);
        return this.emitter.emit('job', event.job);
      case 'result':
        this.emitter.emit('notebook', event.id);
        return void this.analyses.showStored(event.id);
    }
  }

  get current(): OpenDataset | null {
    return this.open;
  }

  get place(): ViewerApi['place'] {
    return this.placeNow;
  }

  get style(): StyleAnswer {
    return this.answer;
  }

  get mode(): 'dark' | 'light' {
    const { theme } = this.store.get();
    if (theme !== 'auto') return theme;
    return this.systemIsDark ? 'dark' : 'light';
  }

  get onMap(): number {
    return this.onMapNow;
  }

  get shown(): Uint8Array | null {
    return this.shownNow;
  }

  get periods(): Float64Array | null {
    return this.spans;
  }

  get moments(): Moments | null {
    const { timeWindow, playback } = this.store.get();
    const [from, to] = playback.window ?? timeWindow;
    const { start: first, end: last } = this.open?.detail ?? { start: from, end: to };
    const { spans: periods } = this;
    const next: Moments = { start: from > first ? from : -Infinity, end: to < last ? to : Infinity, periods };
    if (from <= first && to >= last && !periods) this.limits = null;
    else if (
      this.limits?.start !== next.start ||
      this.limits.end !== next.end ||
      this.limits.periods !== periods
    )
      this.limits = next;
    return this.limits;
  }

  get opacity(): number {
    return this.opacityNow;
  }

  get foreignMap(): string | null {
    return this.stage?.foreignMap ?? null;
  }

  get budget(): number {
    return this.maxPoints;
  }

  set budget(points: number) {
    this.maxPoints = Math.max(points, SMALLEST_BUDGET);
    this.loader?.setBudget(this.maxPoints);
  }

  on<K extends keyof ViewerEvents>(event: K, listener: (value: ViewerEvents[K]) => void): () => void {
    const stop = this.emitter.on(event, listener);
    if (event === 'error') {
      const untold = this.untoldErrors;
      this.untoldErrors = [];
      for (const error of untold) this.emitter.emit('error', error);
    }
    return stop;
  }

  // ---------------------------------------------------------------- dataset

  /** The old dataset stays on the map until the new one can replace it. A later call ends an earlier one silently. */
  async openDataset(
    id: string,
    state: Partial<ViewerState> | (() => Partial<ViewerState>) = {},
  ): Promise<void> {
    this.opening?.abort();
    const controller = new AbortController();
    this.opening = controller;
    try {
      const { signal } = controller;
      const [detail, flights] = await Promise.all([
        this.api.dataset(id, signal),
        this.api.flights(id, signal),
      ]);
      if (this.opening === controller)
        this.showDataset(detail, flights, typeof state === 'function' ? state() : state);
    } catch (error) {
      if (this.opening === controller) throw error;
    } finally {
      if (this.opening === controller) this.opening = null;
    }
  }

  private openItself(id: string, state?: () => Partial<ViewerState>): Promise<void> {
    return this.openWith ? this.openWith(id) : this.openDataset(id, state);
  }

  restore(state: Partial<ViewerState>): boolean {
    if (!this.open) return false;
    const { state: fitting, outside } = fitState(state, this.open.detail, this.open.flights);
    this.playback.pause();
    // A view from before there were recurring times shows all of them.
    this.analyses.restore(() => this.store.set({ recurring: null, ...fitting }));
    return !outside;
  }

  startFresh(): void {
    if (this.open) {
      const { detail } = this.open;
      const isTilted = this.store.get().view.mode === '3d';
      this.restore(datasetDefaults(detail, cameraFor(detail.box, ...this.size(), isTilted)));
    } else if (this.placeNow) {
      this.store.set({ altitude: [null, null] });
      this.fitDataset();
    }
  }

  exploreAirspace({ altitude, camera, playback, view, theme, style, aero }: Partial<ViewerState> = {}): void {
    this.opening?.abort();
    this.opening = null;
    // Nobody is there any more who would take the area.
    this.stage?.cancelDrawing();
    // Before the state changes, which would tell them of flights that are gone.
    this.plugins.rest();
    const wasOpen = this.open !== null;
    this.closeDataset();
    const old = this.store.get();
    const before = this.placeNow;
    this.placeNow = 'airspace';
    const { mode } = view ?? old.view;
    const { speed, trail } = playback ?? old.playback;
    const place = camera ?? old.camera;
    this.switching = true;
    try {
      this.store.set({
        ...datasetDefaults({ start: 0, end: 0 }, mode === '2d' ? { ...place, pitch: 0, bearing: 0 } : place),
        ...{ dataset: null, altitude: altitude ?? [null, null], playback: { speed, trail, window: null } },
        ...{ view, theme, style, aero },
      });
    } finally {
      this.switching = false;
    }
    const { timeWindow, playback: settings, camera: next } = this.store.get();
    this.live = { window: timeWindow, cursor: null };
    this.playback.configure(settings);
    this.applyView(false);
    this.stage?.jumpTo(next);
    this.stage?.showArea(null);
    this.restyle();
    this.unplaced = camera ? null : before === null ? 'anywhere' : 'as before';
    this.findPlace();
    if (wasOpen) {
      this.emitter.emit('onMap', 0);
      this.emitter.emit('dataset', null);
    }
    this.tellPlace(before);
  }

  /** Goes to the aeronautical data as soon as it is known where it is. */
  private findPlace(): void {
    if (!this.unplaced || !this.aero.answer) return;
    const { box } = this.aero;
    const isGood = this.unplaced === 'as before' && box && this.stage?.shows(box);
    this.unplaced = null;
    if (!isGood) this.fitDataset();
  }

  private tellPlace(before: ViewerApi['place']): void {
    if (this.placeNow && this.placeNow !== before) this.emitter.emit('place', this.placeNow);
  }

  private showDataset(detail: DatasetDetail, flights: FlightTable, wanted: Partial<ViewerState>): void {
    const last = this.open;
    this.closeDataset();
    const { state } = fitState(wanted, detail, flights);
    // Other files of the same recording may number its flights in another way.
    if (last?.detail.id === detail.id && last.detail.version !== detail.version)
      state.selection = state.selection?.filter((id) => isSameFlight(id, last.flights, flights));
    const old = this.store.get();
    const view = state.view ?? old.view;
    const flat = view.mode === '2d';
    const defaults = datasetDefaults(detail, cameraFor(detail.box, ...this.size(), !flat));
    const camera = state.camera ?? defaults.camera;
    const next: Partial<ViewerState> = {
      ...defaults,
      ...state,
      dataset: detail.id,
      camera: flat ? { ...camera, pitch: 0, bearing: 0 } : camera,
    };

    const visible = new Uint8Array(flights.length).fill(1);
    this.open = {
      ...{ detail, flights, visible, visibleCount: flights.length },
      ...{ areaIds: null, areaProblem: null, searching: false, loadingAttributes: [], airborne: null },
    };
    const before = this.placeNow;
    this.placeNow = 'recording';
    this.unplaced = null;
    this.layers = new FlightLayers(detail.chunks);
    this.loader = new Loader({
      chunks: detail.chunks,
      budget: this.maxPoints,
      fetch: (key, level, signal) => this.api.chunk(detail.id, key, level, signal),
      onChunks: (chunks) => {
        this.chunks = chunks;
        this.countSoon();
        this.redraw();
      },
      onProgress: (progress) => this.emitter.emit('progress', progress),
    });
    this.switching = true;
    try {
      this.store.set(next);
    } finally {
      this.switching = false;
    }
    const { timeWindow, cursor, playback } = this.store.get();
    this.live = { window: timeWindow, cursor: null };
    this.findPeriods();
    this.playback.configure(playback);
    if (cursor !== null) this.playback.seek(cursor);
    this.applyView(false);
    this.stage?.jumpTo(this.store.get().camera);
    this.filter();
    this.restyle();
    this.loadDetails();
    this.followWindow();
    this.count();
    this.opacityNow = this.wantedOpacity();
    this.plugins.wake();
    this.emitter.emit('dataset', this.open);
    this.tellPlace(before);
    this.analyses.restore(() => undefined);
    void this.loadAirborne(detail);
  }

  /** Only the timeline needs it, and it takes longer than the rest, so the map does not wait for it. */
  private async loadAirborne(detail: DatasetDetail): Promise<void> {
    try {
      const airborne = await this.api.airborne(detail.id, this.closing.signal);
      if (this.open?.detail !== detail) return;
      this.open = { ...this.open, airborne };
      this.emitter.emit('filtered', this.open);
    } catch (error) {
      if (this.open?.detail === detail) this.tell(error, 'The number of aircraft in the air is missing');
    }
  }

  private closeDataset(): void {
    this.loader?.destroy();
    this.loader = null;
    this.layers = null;
    this.closing.abort();
    this.closing = new AbortController();
    clearTimeout(this.countTimer);
    this.countTimer = undefined;
    this.search?.controller.abort();
    this.search = null;
    this.open = null;
    this.attributes.clear();
    this.flightLabels.closed();
    this.painted = null;
    this.spans = null;
    this.shownNow = null;
    this.onMapNow = 0;
    this.chunks = [];
    this.colors = new Uint8Array();
    this.tints = [];
    this.details = new Map();
    this.highlighted = null;
    this.moment = null;
    this.hover.leave();
    this.playback.reset();
    this.analyses.clear();
  }

  private async reloadDatasets(): Promise<void> {
    try {
      this.emitter.emit('datasets', await this.api.datasets());
      const { open } = this;
      if (!open) return;
      const { detail } = open;
      const { version } = await this.api.dataset(detail.id);
      // The numbers of the flights may have changed, so nothing of the old files can be kept. `open` itself is another
      // object after every change of a filter.
      if (version !== detail.version && this.open?.detail === detail) {
        await this.openItself(detail.id, () => this.store.get());
      }
    } catch (error) {
      if (!this.destroyed) this.tell(error);
    }
  }

  // ---------------------------------------------------------------- state

  private onState(state: Readonly<ViewerState>, changed: ReadonlySet<keyof ViewerState>): void {
    // Who opens or closes a recording brings the rest up to date afterwards, all at once.
    if (this.switching) {
      if (changed.has('theme')) this.showMode();
      if (AERO_KEYS.some((key) => changed.has(key))) this.aero.stateChanged(changed);
      return;
    }
    const isOtherTime = changed.has('timeWindow') || changed.has('playback') || changed.has('recurring');
    if (changed.has('recurring')) this.findPeriods();
    if (changed.has('playback')) this.playback.configure(state.playback);
    if (changed.has('timeWindow') || changed.has('cursor')) this.adoptTime(state);
    if (changed.has('camera') && this.stage && !sameCamera(state.camera, this.stage.camera)) {
      this.stage.jumpTo(state.camera);
    }
    if (changed.has('view')) this.applyView(!changed.has('camera'));
    if (changed.has('theme')) this.showMode();
    if (changed.has('filter') || changed.has('altitude')) this.filter();
    else if (isOtherTime) {
      this.searchArea();
      this.followMoments();
    }
    if (changed.has('recurring')) this.followWindow();
    if (changed.has('selection')) {
      this.color();
      this.loadDetails();
    }
    if (changed.has('style')) this.restyle();
    if (changed.has('showTracks')) this.redraw();
    if (isOtherTime) this.analyses.scopeChanged();
    if (AERO_KEYS.some((key) => changed.has(key))) this.aero.stateChanged(changed);
    if (changed.has('analyses')) this.analyses.sync();
  }

  /** The clock writes the time into the state too. Then both agree already, and there is nothing to do. */
  private adoptTime({ timeWindow, cursor }: Readonly<ViewerState>): void {
    if (equal({ window: timeWindow, cursor }, this.live)) return;
    if (cursor !== null && cursor !== this.live.cursor) this.playback.seek(cursor);
    // In playback the window is the trail. Whoever sets another one wants to see that and not the playback.
    else if (this.live.cursor !== null) this.playback.leave(timeWindow);
    else {
      this.live = { window: timeWindow, cursor: null };
      this.followWindow();
    }
  }

  /** The spans of the recurring time in the open recording. */
  private findPeriods(): void {
    const recurring = effective(this.store.get().recurring);
    const { start, end } = this.open?.detail ?? {};
    this.spans =
      recurring && start !== undefined && end !== undefined ? recurringPeriods(recurring, start, end) : null;
  }

  /** After the window or the cursor moved. */
  private followWindow(): void {
    const { window, cursor } = this.live;
    this.loader?.update(window, cursor ?? window[0], this.spans);
    this.countSoon();
    this.redraw();
  }

  // ---------------------------------------------------------------- filter

  private filter(): void {
    if (!this.open) return;
    const { area, attributes } = this.store.get().filter;
    this.stage?.showArea(cornersOf(area));
    this.attributes.need(Object.keys(attributes));
    this.searchArea();
    this.applyFilter();
  }

  /** Asks the server for the flights in the area, if the question is a new one. */
  private searchArea(): void {
    const { open } = this;
    if (!open) return;
    const area = this.areaSearch(open.detail);
    if (equal(this.search?.area ?? null, area)) return;
    const isOther = !equal(this.search && placeOf(this.search.area), area && placeOf(area));
    this.search?.controller.abort();
    this.startSearch(area && { area, controller: new AbortController() }, isOther);
  }

  /** The same question may have another answer now. */
  private searchAgain(): void {
    if (!this.search) return;
    this.search.controller.abort();
    this.startSearch({ area: this.search.area, controller: new AbortController() }, false);
  }

  /** Events such as landings count only at the times that are chosen, so another time may let other flights pass. */
  private followMoments(): void {
    if (!this.open || this.moments === this.appliedMoments) return;
    const names = Object.keys(this.store.get().filter.attributes);
    if (names.some((name) => this.attributes.table(name)?.hasMoments)) this.applyFilter();
  }

  private startSearch(search: Viewer['search'], isOther: boolean): void {
    const { open } = this;
    if (!open) return;
    this.search = search;
    // The flights of the same area at another time stay until the new ones are known, those of another area do not.
    this.open = {
      ...open,
      areaIds: isOther ? null : open.areaIds,
      areaProblem: isOther ? null : open.areaProblem,
      searching: search !== null,
    };
    if (search) setTimeout(() => void this.askForArea(open.detail, search), isOther ? 0 : SEARCH_DELAY_MS);
  }

  /** The area with the limits that count now. During playback that is the time window from before. */
  private areaSearch({ start, end }: DatasetDetail): AreaSearch | null {
    const { filter, timeWindow, playback, altitude, recurring } = this.store.get();
    if (!filter.area) return null;
    const times = effective(recurring);
    const [from, to] = playback.window ?? timeWindow;
    return {
      ...placeOf(filter.area),
      ...((from > start || to < end) && { start: from, end: to }),
      ...(altitude[0] !== null && { altitudeMin: altitude[0] }),
      ...(altitude[1] !== null && { altitudeMax: altitude[1] }),
      ...(times && { recurring: times }),
    };
  }

  private async askForArea(detail: DatasetDetail, search: NonNullable<Viewer['search']>): Promise<void> {
    if (this.search !== search) return;
    // Without an answer, the flights that were found before belong to other limits, or to an airspace that is gone.
    let areaIds: OpenDataset['areaIds'] = null;
    let areaProblem: string | null = null;
    try {
      areaIds = await this.api.search(detail.id, search.area, search.controller.signal);
    } catch (error) {
      if (this.search !== search) return;
      areaProblem = error instanceof Error ? error.message : String(error);
      this.tell(error, 'The flights in the area could not be found, so this filter hides nothing');
    }
    if (this.search !== search) return;
    this.open = { ...this.open!, areaIds, areaProblem, searching: false };
    this.applyFilter();
  }

  private applyFilter(): void {
    const open = this.open!;
    const { filter, altitude } = this.store.get();
    const { attributes } = this;
    const { moments } = this;
    // Whoever filters by what others have said knows it of every flight on the map.
    for (const [name, wanted] of Object.entries(filter.attributes))
      if ('columns' in wanted && Object.keys(wanted.columns).length > 0) this.flightLabels.saw(name);
    this.appliedMoments = moments;
    const visible = visibleFlights(open.flights, filter, open.areaIds, altitude, attributes.table, moments);
    const visibleCount = visible.reduce((sum, flag) => sum + flag, 0);
    this.open = { ...open, visible, visibleCount, loadingAttributes: attributes.waiting() };
    if (this.hovered !== null && visible[this.hovered] === 0) this.hover.leave();
    this.color();
    this.emitter.emit('filtered', this.open);
    this.analyses.scopeChanged();
  }

  // ---------------------------------------------------------------- what is on the map

  private countSoon(): void {
    if (this.destroyed || this.countTimer !== undefined || !this.open) return;
    const wait = Math.max(0, this.countedAt + this.countPause - performance.now());
    this.countTimer = setTimeout(() => this.count(), wait);
  }

  private count(): void {
    clearTimeout(this.countTimer);
    this.countTimer = undefined;
    if (!this.open) return;
    const { detail, flights } = this.open;
    const begin = performance.now();
    const shown = flightsOnMap({
      flights,
      infos: detail.chunks,
      chunks: this.chunks,
      colors: this.colors,
      timeWindow: this.live.window,
      periods: this.spans,
      altitude: this.store.get().altitude,
    });
    this.countedAt = performance.now();
    this.countPause = Math.max(COUNT_INTERVAL_MS, 10 * (this.countedAt - begin));
    const before = this.shownNow;
    if (before?.length === shown.length && shown.every((flag, i) => flag === before[i])) return;
    this.shownNow = shown;
    this.onMapNow = shown.reduce((sum, flag) => sum + flag, 0);
    this.emitter.emit('onMap', this.onMapNow);
    this.redraw();
  }

  private wantedOpacity(): number {
    const { opacity } = trackLook(this.look, this.store.get().style);
    return opacity === 'auto' ? autoOpacity(this.onMapNow) : opacity;
  }

  /** Moves the opacity towards its goal. Only a number of the layer changes, so this costs no more than any frame. */
  private fade(now: number): void {
    const goal = this.wantedOpacity();
    if (goal === this.opacityNow) return void (this.fadedAt = null);
    const isAuto = trackLook(this.look, this.store.get().style).opacity === 'auto';
    const step = this.fadedAt === null ? 0 : now - this.fadedAt;
    this.fadedAt = now;
    this.opacityNow += (goal - this.opacityNow) * (1 - Math.exp(-step / FADE_MS));
    // The slider has to follow the hand.
    if (!isAuto || this.prefersStill.matches || Math.abs(goal - this.opacityNow) < SAME_OPACITY)
      this.opacityNow = goal;
    this.redraw();
  }

  // ---------------------------------------------------------------- style

  private get look(): ResolvedStyle {
    return this.answer[this.mode];
  }

  private async reloadStyle(): Promise<void> {
    // Two answers could arrive in the wrong order.
    this.stylesAsked?.abort();
    this.stylesAsked = new AbortController();
    try {
      this.answer = await this.api.style(this.stylesAsked.signal);
      this.showMode();
    } catch (error) {
      if (!this.destroyed) this.tell(error);
    }
  }

  private readonly onPrefersDark = ({ matches }: MediaQueryListEvent): void => {
    this.systemIsDark = matches;
    if (this.store.get().theme === 'auto') this.showMode();
  };

  /** Applies the style file in the mode that is wanted now, to map and page. */
  private showMode(): void {
    if (this.destroyed) return;
    this.stage?.applyStyle(this.look);
    this.restyle();
    this.emitter.emit('style', this.answer);
    this.analyses.refresh();
  }

  private restyle(): void {
    this.ramp = trackRamp(this.look, this.store.get().style, this.open?.flights ?? null);
    this.color();
  }

  get paint(): FlightPaint | null {
    const { color } = trackLook(this.look, this.store.get().style);
    const isLabel = typeof color !== 'string' && labelsPart(color.by) !== null;
    return isLabel ? this.flightLabels.paint(color.by, this.look) : null;
  }

  /** One colour per flight, from style, filter and selection. */
  private color(): void {
    if (this.open) {
      const { flights, visible } = this.open;
      const { paint } = this;
      this.painted = paint;
      if (paint) this.flightLabels.saw(paint.by);
      const { style } = this.store.get();
      this.colors = flightColors(this.look, style, flights, visible, this.selected(), paint);
      this.tint(this.colors, flights);
      this.countSoon();
    }
    this.redraw();
  }

  /** Colours that a result or a plugin gives to flights. What it says nothing about steps back. */
  private tint(colors: Uint8Array, flights: FlightTable): void {
    const others = this.look.tracks.dimmed.opacity;
    for (const tint of this.tints) tintFlights(colors, tint.flightColors(this.look, flights), { others });
    const looks = this.plugins.trackLooks(this.look, flights.length);
    if (looks) tintFlights(colors, looks.colors, looks);
  }

  // ---------------------------------------------------------------- results and plugins

  private async reloadPlugins(): Promise<void> {
    try {
      await this.plugins.reload();
      this.analyses.scopeChanged();
    } catch (error) {
      if (!this.destroyed) this.tell(error, 'The list of plugins is missing');
    }
  }

  private onPlugins(what: 'list' | 'layers' | 'tracks'): void {
    if (this.destroyed) return;
    if (what === 'tracks') return this.color();
    if (what === 'list') this.attributes.pluginsChanged();
    this.analyses.refresh();
    this.redraw();
  }

  /** Results came, went, or got another look. */
  private showResults(): void {
    const tints = [...this.analyses.views()].flatMap(({ layer, visible }) =>
      visible && layer instanceof FlightTint ? [layer] : [],
    );
    const isNew = tints.length !== this.tints.length || tints.some((tint, i) => tint !== this.tints[i]);
    this.tints = tints;
    if (isNew) this.color();
    else this.redraw();
  }

  private resultLayers(stage: Stage): { below: Layer[]; above: Layer[] } {
    const below: Layer[] = [];
    const above: Layer[] = [];
    const { labelLayer: beforeId } = stage;
    const { zoom } = this.store.get().camera;
    for (const { layer, visible, opacity, chosen } of this.analyses.views()) {
      if (layer.place === 'tint' || this.plugins.layerError(layer.id) !== null) continue;
      const highlighted = this.hoveredRow?.view === layer ? this.hoveredRow.row : chosen;
      const view = { style: this.look, opacity, visible, beforeId, highlighted, zoom };
      (layer.place === 'below' ? below : above).push(...layer.layers(view));
    }
    above.push(...this.plugins.layers(beforeId));
    return { below, above };
  }

  private onHover(hover: { hit: Hit; x: number; y: number } | null): void {
    const { hit = null, x = 0, y = 0 } = hover ?? {};
    const index = hit?.kind === 'flight' ? hit.index : null;
    const row = hit?.kind === 'row' ? hit : null;
    const found = hit && 'procedures' in hit ? hit.procedures : [];
    const procedures = found.length > 0 ? found : null;
    const isNew =
      index !== this.hovered || row?.view !== this.hoveredRow?.view || row?.row !== this.hoveredRow?.row;
    const wasProcedure = this.hoversProcedure;
    this.hoversProcedure = procedures !== null;
    this.hovered = index;
    this.hoveredRow = row;
    this.pointer.hover(hit);
    const details = row && this.pointer.describe(row, x, y);
    if (isNew || this.hoversProcedure !== wasProcedure) {
      const canClick =
        index !== null || details?.clickable || (hit !== null && this.pointer.isClickable(hit));
      this.stage?.setCursor(canClick ? 'pointer' : '');
      this.redraw();
    }
    this.emitter.emit('hover', index === null ? null : { index, x, y });
    this.emitter.emit('resultHover', details);
    if (procedures || wasProcedure) this.emitter.emit('procedureHover', procedures && { procedures, x, y });
  }

  /** Flight indices of the selection. */
  private selected(): number[] {
    const { open } = this;
    if (!open) return [];
    return this.store
      .get()
      .selection.map((flight) => open.flights.indexOf(flight))
      .filter((index) => index >= 0);
  }

  // ---------------------------------------------------------------- single flights

  detail(flightId: number): Promise<FlightDetail> {
    if (!this.open) return Promise.reject(new Error('No dataset is open'));
    const { details } = this;
    let detail = details.get(flightId);
    if (!detail) {
      detail = this.api.flight(this.open.detail.id, flightId);
      detail.catch(() => details.delete(flightId));
      const oldest = details.keys().next();
      if (details.size >= KEPT_DETAILS && !oldest.done) details.delete(oldest.value);
    } else {
      details.delete(flightId);
    }
    // The last one in the map is the most recently used.
    details.set(flightId, detail);
    return detail;
  }

  /** The selected flights are drawn with every recorded point. */
  private loadDetails(): void {
    const { layers, open } = this;
    for (const flight of this.store.get().selection.slice(-MOST_DETAILS)) {
      this.detail(flight).then(
        (detail) => {
          if (this.layers !== layers) return;
          layers!.setDetail(open!.flights.indexOf(flight), detail);
          this.redraw();
        },
        (error: unknown) => {
          if (this.layers === layers) this.tell(error, 'The selected flight could not be loaded');
        },
      );
    }
  }

  highlight(index: number | null): void {
    if (index === this.highlighted) return;
    this.highlighted = index;
    this.redraw();
  }

  highlightMoment(flightId: number | null, time?: number): void {
    const flight = flightId === null ? -1 : (this.open?.flights.indexOf(flightId) ?? -1);
    const moment = flight >= 0 && time !== undefined ? { flight, time } : null;
    if (equal(moment, this.moment)) return;
    this.moment = moment;
    this.redraw();
  }

  private onClick(x: number, y: number, add: boolean): void {
    if (!this.placeNow) return;
    const hit = this.pointer.at(x, y);
    const { selection } = this.store.get();
    if (hit?.kind !== 'flight') {
      const isUsed = this.pointer.click(hit);
      if (hit?.kind === 'row' && hit.view.table.info.flights) {
        const { analysis, table } = hit.view;
        void this.analyses.chooseRow(analysis, table.info.name, hit.row).catch((error: unknown) => {
          this.tell(error, 'The flights of this place could not be shown');
        });
      } else if (!isUsed) {
        if (!add) this.store.set({ selection: [] });
        if (hit === null || hit.kind === 'procedures') this.askForPlace(x, y);
      }
      return;
    }
    if (!this.open) return;
    const flight = this.open.flights.idOf(hit.index);
    const others = selection.filter((id) => id !== flight);
    if (!add) this.store.set({ selection: [flight] });
    else this.store.set({ selection: others.length < selection.length ? others : [...others, flight] });
  }

  private askForPlace(x: number, y: number): void {
    const place = this.placeNow && this.stage?.placeAt(x, y);
    if (place) this.emitter.emit('click', { x, y, longitude: place[0], latitude: place[1] });
  }

  middle(): [longitude: number, latitude: number] | null {
    const [width, height] = this.size();
    // Without the left side: what covers it is the card that tells what is in the middle.
    const { top, right, bottom } = this.insets;
    return this.stage?.placeAt((width - right) / 2, (top + height - bottom) / 2) ?? null;
  }

  visibleBox(): Box | null {
    if (!this.placeNow) return null;
    const [width, height] = this.size();
    const { top, right, bottom } = this.insets;
    return this.stage?.boxOf([0, top, width - right, height - bottom]) ?? null;
  }

  // ---------------------------------------------------------------- camera

  flyToFlight(flightId: number): void {
    const { flights } = this.open ?? {};
    const index = flights?.indexOf(flightId) ?? -1;
    if (!flights || index < 0) return;
    const box = ['west', 'south', 'east', 'north'].map((side) => flights.value(side, index));
    if (box.every((value) => typeof value === 'number')) this.stage?.flyTo(box as Box, this.insets);
  }

  fitDataset(): void {
    const box = this.open ? this.open.detail.box : this.placeNow && this.aero.box;
    if (box) this.stage?.flyTo(box, this.insets);
  }

  private applyView(animated: boolean): void {
    const { mode, exaggeration } = this.store.get().view;
    const to = mode === '3d' ? exaggeration : 0;
    const wasFlat = (this.tilt?.to ?? this.altitudeScale) === 0;
    this.stage?.allowTilt(mode === '3d');
    // Only the switch itself is animated. The slider for the exaggeration has to follow the hand.
    if (!animated || this.prefersStill.matches || wasFlat === (to === 0)) {
      this.tilt = null;
      this.altitudeScale = to;
    } else {
      this.tilt = { from: this.altitudeScale, to, begin: performance.now() };
    }
    if (animated && wasFlat !== (to === 0)) {
      this.stage?.easeTo({ pitch: to === 0 ? 0 : PITCH_3D, bearing: 0 }, TILT_MS);
    }
    this.redraw();
  }

  // ---------------------------------------------------------------- drawing

  private redraw(): void {
    this.dirty = true;
    this.requestFrame();
  }

  private requestFrame(): void {
    if (this.destroyed) return;
    this.frame ??= requestAnimationFrame(this.onFrame);
  }

  /** Runs only while something changes. */
  private readonly onFrame = (now: number): void => {
    this.frame = null;
    this.playback.advance(now);
    if (this.tilt) this.advanceTilt(this.tilt);
    this.fade(now);
    if (!this.dirty || !this.stage) return;
    this.dirty = false;
    this.stage.setLayers(this.buildLayers(this.stage));
  };

  private advanceTilt({ from, to, begin }: NonNullable<Viewer['tilt']>): void {
    const share = Math.min(1, Math.max(0, performance.now() - begin) / TILT_MS);
    this.altitudeScale = from + (to - from) * (1 - (1 - share) ** 3);
    if (share === 1) this.tilt = null;
    this.redraw();
  }

  private buildLayers(stage: Stage): Layer[] {
    if (!this.placeNow) return [];
    const { style, altitude, showTracks, camera } = this.store.get();
    const { below, above } = this.resultLayers(stage);
    const aero = this.aero.layers({
      style: this.look,
      zoom: camera.zoom,
      size: this.size(),
      altitudeScale: this.altitudeScale,
      beforeId: stage.labelLayer,
    });
    const [tracks = [], ...chosen] =
      this.layers?.build({
        chunks: this.chunks,
        flightColors: this.colors,
        ramp: this.ramp,
        style: this.look,
        overrides: style,
        opacity: this.opacityNow,
        timeWindow: this.live.window,
        periods: this.spans,
        cursor: this.live.cursor,
        altitude,
        altitudeScale: this.altitudeScale,
        selected: this.selected(),
        highlighted: this.highlighted ?? this.hovered,
        moment: this.moment,
        labelLayer: stage.labelLayer,
        showTracks,
      }) ?? [];
    // Selected flights lie above the airspaces, and names above everything.
    return [below, aero.fills, tracks, aero.lines, chosen, above, aero.labels].flat();
  }

  screenshot(): Promise<Blob> {
    return this.stage?.screenshot() ?? Promise.reject(new Error('The map is not there'));
  }

  drawPolygon(): Promise<[number, number][] | null> {
    this.hover.leave();
    return this.stage?.drawArea() ?? Promise.resolve(null);
  }

  cancelDrawing(): void {
    this.stage?.cancelDrawing();
  }

  // ---------------------------------------------------------------- map

  private size(): [number, number] {
    return [this.container.clientWidth, this.container.clientHeight];
  }

  private createStage(): Stage {
    const { camera, filter, view } = this.store.get();
    const stage = new Stage({
      container: this.container,
      style: this.look,
      server: this.api.address,
      foreignStyle: this.config.basemap.style,
      camera,
      onCamera: (moved) => {
        const before = this.store.get().camera;
        if (!sameCamera(moved, before)) this.store.set({ camera: moved });
        // Another zoom has room for other labels.
        const hasLabels = this.analyses.list.length > 0 || this.aero.isShown;
        if (moved.zoom !== before.zoom && hasLabels) this.redraw();
      },
      onPointer: (x, y) => this.hover.move(x, y),
      onPointerLeave: () => this.hover.leave(),
      onClick: (x, y, add) => this.onClick(x, y, add),
      onRightClick: (x, y) => this.askForPlace(x, y),
      onReady: () => this.redraw(),
      onFallback: () => this.emitter.emit('style', this.answer),
      onTooFewCorners: (corners) => this.emitter.emit('tooFewCorners', corners),
      onContextLost: () => this.onContextLost(),
      onError: (message, detail) => this.tell(new Error(detail), message),
      onLayerError: (error, layer) => this.onLayerError(error, layer),
    });
    stage.allowTilt(view.mode === '3d');
    stage.showArea(cornersOf(filter.area));
    return stage;
  }

  /** Of results and plugins. The tracks are not theirs, and without them there is no map. */
  private onLayerError(error: Error, { id }: Layer): boolean {
    const owner = id.startsWith('plugin:') ? id.split('/')[0]! : this.pointer.ownerOf(id)?.id;
    // deck.gl is in the middle of its work now, so the layer goes with the next picture.
    if (owner) queueMicrotask(() => this.plugins.onLayerError(error, owner));
    // The end of a layer can fail too. Then its result is not on the page any more.
    else if (id.startsWith('result:')) queueMicrotask(() => this.plugins.reportCall(error, id));
    else return false;
    return true;
  }

  /** The driver of the graphics card was reset, for example after standby. All data is still in memory. */
  private onContextLost(): void {
    if (this.destroyed || !this.stage) return;
    const again = performance.now() - this.lostContextAt < CONTEXT_LOSS_MS;
    this.lostContextAt = performance.now();
    this.stage.destroy();
    this.stage = null;
    this.analyses.forgetLayers();
    this.plugins.forgetLayers();
    this.aero.forgetLayers();
    try {
      if (again) throw new Error('The graphics card stopped twice in a short time');
      this.stage = this.createStage();
    } catch (error) {
      this.tell(error, 'The map had to stop. Try a smaller limit for points, then reload the page');
    }
  }

  /** Each message once: a broken map tile or a missing server would repeat it many times. */
  private tell(error: unknown, summary?: string): void {
    if (this.destroyed || isAbort(error)) return;
    const text = error instanceof Error ? error.message : String(error);
    const message = summary ?? text;
    if (this.toldErrors.has(message + text)) return;
    this.toldErrors.add(message + text);
    if (error instanceof ApiError) setTimeout(() => this.toldErrors.delete(message + text), 10_000);
    const told = summary ? { message, detail: text } : { message };
    if (this.emitter.has('error')) this.emitter.emit('error', told);
    else this.untoldErrors.push(told);
  }

  destroy(): void {
    if (this.destroyed) return;
    this.destroyed = true;
    this.opening?.abort();
    this.opening = null;
    this.stylesAsked?.abort();
    this.stopEvents();
    this.prefersDark.removeEventListener('change', this.onPrefersDark);
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.closeDataset();
    this.analyses.destroy();
    this.attributes.destroy();
    this.flightLabels.destroy();
    this.aero.destroy();
    this.plugins.destroy();
    this.stage?.destroy();
    this.stage = null;
    this.emitter.clear();
  }
}

type Area = NonNullable<FlightFilter['area']>;

const cornersOf = (area: Area | null): [number, number][] | null =>
  area && 'polygon' in area ? area.polygon : null;

/** What the server needs to know of an area. The name of an airspace is for people. */
function placeOf(area: Area | AreaSearch): SearchedArea {
  if ('polygon' in area) return { polygon: area.polygon };
  const { set, uid, matchKey } = area.airspace;
  return { airspace: { set, uid, ...(matchKey && { matchKey }) } };
}
