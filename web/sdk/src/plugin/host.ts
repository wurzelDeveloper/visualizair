import type { Layer } from '@deck.gl/core';
import type { ServerAnswers } from './run.ts';
import { readSession } from '../session.ts';
import { findColor } from '../style/color.ts';
import { scaleIndex } from '../style/columnPaint.ts';
import type { FlightDetail, OpenDataset, ResolvedStyle, Store, ViewerState } from '../types.ts';
import type { Analyses } from './analyses.ts';
import { runAnalysis } from './run.ts';
import { Scopes } from './scope.ts';
import type { AnalysisScope, PluginHost } from './types.ts';

type Mode = 'dark' | 'light';
export type TrackLook = NonNullable<Parameters<PluginHost['tracks']['style']>[0]>;

/** What the viewer gives to all plugins. */
export interface HostParts extends ServerAnswers {
  store: Store<ViewerState>;
  analyses: Pick<Analyses, 'run'>;
  current(): OpenDataset | null;
  shown(): Uint8Array | null;
  detail(flightId: number): Promise<FlightDetail>;
  look(): ResolvedStyle;
  mode(): Mode;
  /** Another dataset, or other filters. */
  onData(listener: () => void): () => void;
  onStyle(listener: () => void): () => void;
  flyTo(box: [number, number, number, number]): void;
  moveTo(camera: Partial<ViewerState['camera']>): void;
  screenshot(): Promise<Blob>;
  notify(message: string): void;
}

/** The time that a plugin has the host: as long as its panel is open, or its layer is on the map. */
export class HostLife {
  readonly host: PluginHost;
  /** What `host.tracks.style` and `host.map.setLayers` were given last. */
  trackLook: TrackLook | null = null;
  layers: readonly Layer[] = [];
  private readonly controller = new AbortController();
  private readonly stops = new Set<() => void>();
  private readonly plugin: string;
  private readonly parts: HostParts;
  /** The tracks need new colours, or the map other layers. */
  private readonly onChange: (what: 'tracks' | 'layers') => void;
  private readonly onError: (error: unknown) => void;

  constructor(
    plugin: string,
    parts: HostParts,
    onChange: HostLife['onChange'],
    onError: HostLife['onError'],
  ) {
    this.plugin = plugin;
    this.parts = parts;
    this.onChange = onChange;
    this.onError = onError;
    this.host = this.makeHost();
  }

  get isOver(): boolean {
    return this.controller.signal.aborted;
  }

  /** A layer function is called again and again, and each time it may subscribe. Only the last ones count. */
  endSubscriptions(): void {
    for (const stop of this.stops) stop();
    this.stops.clear();
  }

  end(): void {
    if (this.isOver) return;
    this.endSubscriptions();
    this.controller.abort();
    if (this.trackLook) this.setTracks(null);
    if (this.layers.length > 0) this.setLayers([]);
  }

  private setTracks(look: TrackLook | null): void {
    this.trackLook = look;
    this.onChange('tracks');
  }

  private setLayers(layers: readonly Layer[]): void {
    this.layers = layers;
    this.onChange('layers');
  }

  /** A mistake in the listener of a plugin must not keep the others from being called. */
  private listen<A extends unknown[]>(
    listener: (...values: A) => void,
    subscribe: (safe: (...values: A) => void) => () => void,
  ): () => void {
    if (this.isOver) return () => undefined;
    const end = subscribe((...values) => {
      try {
        listener(...values);
      } catch (error) {
        this.onError(error);
      }
    });
    const stop = () => {
      end();
      this.stops.delete(stop);
    };
    this.stops.add(stop);
    return stop;
  }

  /** What a plugin keeps after its panel has closed does nothing any more. */
  private ifAlive(action: () => void): void {
    if (!this.isOver) action();
  }

  private makeHost(): PluginHost {
    const { parts, plugin } = this;
    const { store } = parts;
    const opened = (): OpenDataset => {
      const open = parts.current();
      if (!open) throw new Error('No dataset is open');
      return open;
    };
    return {
      signal: this.controller.signal,
      state: {
        get: () => store.get(),
        set: (patch) => this.ifAlive(() => store.set(checked(patch))),
        subscribe: (keys, listener) => this.listen(listener, (safe) => store.subscribe(keys, safe)),
      },
      data: {
        get current() {
          return parts.current();
        },
        get shown() {
          return parts.shown();
        },
        detail: (flightId) => parts.detail(flightId),
        onChange: (listener) => this.listen(listener, (safe) => parts.onData(safe)),
      },
      run: async (analysis, params = {}, { scope = 'page', signal, onProgress } = {}) => {
        if (!analysis.includes('.'))
          throw new Error(`Give the plugin too, for example "${plugin}.${analysis}"`);
        const own = this.controller.signal;
        const either = signal ? AbortSignal.any([own, signal]) : own;
        either.throwIfAborted();
        const filters = scope === 'all' ? EVERYTHING : await this.pageScope(either);
        const request = { dataset: opened().detail.id, params, scope: filters };
        return runAnalysis(parts, analysis, request, either, ({ progress, text }) =>
          onProgress?.(progress, text),
        );
      },
      show: (analysis, params) => this.ifAlive(() => parts.analyses.run(analysis, params)),
      tracks: {
        style: (look) => this.ifAlive(() => this.setTracks(look && checkedLook(look, parts.look()))),
      },
      style: {
        get current() {
          return parts.look();
        },
        get mode() {
          return parts.mode();
        },
        get settings() {
          return parts.look().plugins?.[plugin] ?? {};
        },
        color: (scale, value, domain) => scaleColor(parts.look(), scale, value, domain),
        onChange: (listener) => this.listen(listener, (safe) => parts.onStyle(safe)),
      },
      select: (flights) => this.ifAlive(() => store.set(checked({ selection: [...flights] }))),
      filterFlights: (filter) =>
        this.ifAlive(() => {
          const flights = filter && { ...filter, ids: [...filter.ids], version: opened().detail.version };
          store.set(checked({ filter: { ...store.get().filter, flights } }));
        }),
      map: {
        setLayers: (layers) => this.ifAlive(() => this.setLayers([...layers])),
        flyTo: (box) => this.ifAlive(() => parts.flyTo(box)),
        moveTo: (camera) => this.ifAlive(() => parts.moveTo(camera)),
        screenshot: () => parts.screenshot(),
      },
      notify: (message) => this.ifAlive(() => parts.notify(String(message))),
    };
  }

  /** The filters of now, as soon as the flights in the area of the filter are known. */
  private async pageScope(signal: AbortSignal): Promise<AnalysisScope> {
    const { parts } = this;
    const scopes = new Scopes();
    for (;;) {
      const open = parts.current();
      if (!open) throw new Error('No dataset is open');
      const scope = scopes.of(null, open, parts.store.get());
      if (scope) return scope;
      if (open.areaProblem !== null && !open.searching)
        throw new Error('The flights in the area of the filter are not known');
      await new Promise<void>((resolve, reject) => {
        const abort = () => {
          stop();
          reject(signal.reason as Error);
        };
        const stop = parts.onData(() => {
          stop();
          signal.removeEventListener('abort', abort);
          resolve();
        });
        signal.addEventListener('abort', abort, { once: true });
      });
    }
  }
}

const EVERYTHING: AnalysisScope = {
  ...{ start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null },
  flightBits: null,
};

/** Values that make no sense would stop the map, so they are refused here, where the plugin finds its mistake. */
function checked(patch: Partial<ViewerState>): Partial<ViewerState> {
  const keys = (Object.keys(patch) as (keyof ViewerState)[]).filter((key) => patch[key] !== undefined);
  const parts = keys.map((key) => {
    try {
      const part = readSession({ [key]: patch[key] });
      if (key in part) return part;
    } catch {
      // Told below.
    }
    throw new Error(`The state cannot take this value for "${key}"`);
  });
  return Object.assign({}, ...parts) as Partial<ViewerState>;
}

function checkedLook(look: TrackLook, style: ResolvedStyle): TrackLook {
  const wrong = look.colors?.find((color) => color !== null && findColor(style, color) === null);
  if (wrong !== undefined)
    throw new Error(`"${wrong}" is not a colour. Write "#rrggbb" or a name of the palette`);
  // A copy, so that the plugin may go on using its own list.
  return {
    ...(look.colors && { colors: [...look.colors] }),
    ...(look.hidden && { hidden: look.hidden.slice() }),
  };
}

function scaleColor(style: ResolvedStyle, name: string, value: number, domain?: [number, number]): string {
  if (!Object.hasOwn(style.scales, name)) {
    throw new Error(`The style has no scale "${name}". It has: ${Object.keys(style.scales).join(', ')}`);
  }
  const scale = style.scales[name]!;
  const limits = domain ?? scale.domain;
  if (!limits)
    throw new Error(`The scale "${name}" has no fixed range. Give one: color("${name}", value, [low, high])`);
  if (value === null || !Number.isFinite(value)) return scale.missing;
  return scale.colors[scaleIndex(value, limits, scale.type === 'log')]!;
}
