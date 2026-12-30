import { Layer } from '@deck.gl/core';
import type { Api } from '../api.ts';
import { isAbort } from '../api.ts';
import { findColor, packedColor } from '../style/color.ts';
import type { ResolvedStyle } from '../types.ts';
import { HostLife, type HostParts } from './host.ts';
import type { CustomDrawer, CustomView, LayerView, ResultLayerView } from './layers.ts';
import { messageOf, pluginOf, problemOf, Problems } from './problems.ts';
import type { PanelInfo, PluginDefinition, PluginInfo, PluginProblem, PluginsApi } from './types.ts';

const API = 1;
/** A module that has not loaded after this time waits for something that never happens. */
const LOAD_MS = 15_000;
/** So long after its first picture a layer that has drawn nothing is reported. */
const EMPTY_MS = 1500;

export interface PluginsParts extends Omit<HostParts, 'api'> {
  api: HostParts['api'] & Pick<Api, 'plugins' | 'address'>;
  /** List, problems, panels, or something that plugins draw has changed. */
  onChange(what: 'list' | 'layers' | 'tracks'): void;
  /** Tests bring their own. */
  importModule?(address: string): Promise<unknown>;
}

/** The web module of a plugin in one version. */
interface Module {
  plugin: PluginInfo;
  definition: PluginDefinition | null;
  loading: Promise<PluginDefinition | null>;
}

/** A place in the page that a plugin fills. */
interface Panel {
  plugin: string;
  panel: string;
  element: HTMLElement;
  life: HostLife | null;
}

/**
 * The parts of plugins that run in the page. Whatever goes wrong in one is a problem of that plugin: it is reported, what
 * failed goes away, and map, page and the other plugins go on.
 */
export class Plugins implements PluginsApi, CustomDrawer {
  private readonly parts: PluginsParts;
  private readonly listeners = new Set<() => void>();
  private readonly modules = new Map<string, Module>();
  private readonly pageProblems = new Problems();
  private readonly mounted = new Set<Panel>();
  /** By plugin, in the order in which they began. */
  private readonly lives = new Map<string, Set<HostLife>>();
  /** All layers of results that plugins draw, or will draw when their module is there. */
  private readonly customs = new Map<CustomView, { plugin: string; life: HostLife | null }>();
  /** Layers that failed and are not drawn any more, by their id, with the reason. */
  private readonly failed = new Map<string, string>();
  private readonly checks = new Set<ReturnType<typeof setTimeout>>();
  private infos: readonly PluginInfo[] = [];
  private serverProblems: readonly PluginProblem[] = [];
  private told: { problems: readonly PluginProblem[]; panels: readonly PanelInfo[] } = {
    problems: [],
    panels: [],
  };
  private wantsPanels = false;
  /** No recording is open any more. */
  private resting = false;
  private asked: AbortController | null = null;
  private lifeNumber = 0;
  /** What `host.map.setLayers` was given, ready for the map. Null: to be made anew. */
  private ownLayers: { beforeId: string | undefined; layers: Layer[] } | null = null;

  constructor(parts: PluginsParts) {
    this.parts = parts;
    addEventListener('error', this.onPageError);
    addEventListener('unhandledrejection', this.onPageError);
  }

  get list(): readonly PluginInfo[] {
    return this.infos;
  }

  get problems(): readonly PluginProblem[] {
    return this.told.problems;
  }

  get panels(): readonly PanelInfo[] {
    return this.told.panels;
  }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  /** Asks the server for the plugins; what has a new version replaces the old one. Rejects if there is no answer. */
  async reload(): Promise<void> {
    this.asked?.abort();
    const asked = (this.asked = new AbortController());
    let answer;
    try {
      answer = await this.parts.api.plugins(asked.signal);
    } catch (error) {
      if (isAbort(error)) return;
      throw error;
    }
    const old = this.infos;
    this.infos = answer.plugins;
    this.serverProblems = answer.problems;
    const versionIn = (list: readonly PluginInfo[], id: string) =>
      list.find((plugin) => plugin.id === id)?.version;
    const changed = new Set(
      [...old, ...answer.plugins]
        .map(({ id }) => id)
        .filter((id) => versionIn(old, id) !== versionIn(answer.plugins, id)),
    );
    for (const id of changed) this.drop(id);
    this.publish();
    for (const panel of this.mounted) if (changed.has(panel.plugin)) void this.fill(panel);
    if (this.wantsPanels) await this.loadPanels();
  }

  // ---------------------------------------------------------------- modules

  async loadPanels(): Promise<void> {
    this.wantsPanels = true;
    await Promise.all(this.infos.map((plugin) => plugin.web && this.load(plugin)));
  }

  private load(plugin: PluginInfo): Promise<PluginDefinition | null> {
    const known = this.modules.get(plugin.id);
    if (known) return known.loading;
    const module: Module = { plugin, definition: null, loading: Promise.resolve(null) };
    this.modules.set(plugin.id, module);
    module.loading = this.importOf(plugin)
      .then((definition) => {
        if (this.modules.get(plugin.id) === module) module.definition = definition;
        return module.definition;
      })
      .catch((error: unknown) => {
        if (this.modules.get(plugin.id) === module) this.report(plugin, error);
        return null;
      })
      .finally(() => {
        if (this.modules.get(plugin.id) !== module) return;
        this.publish();
        // Layers may have waited for it.
        this.forgetCustoms(plugin.id);
      });
    return module.loading;
  }

  private async importOf(plugin: PluginInfo): Promise<PluginDefinition> {
    const address = new URL(plugin.web!, new URL(this.parts.api.address || '/', location.href)).href;
    const load =
      this.parts.importModule ?? ((path: string) => import(/* @vite-ignore */ path) as Promise<unknown>);
    let timer: ReturnType<typeof setTimeout>;
    const tooLong = new Promise<never>((_, reject) => {
      const text = `The module did not finish loading in ${LOAD_MS / 1000} seconds. Does it wait for something with "await"?`;
      timer = setTimeout(() => reject(new Error(text)), LOAD_MS);
    });
    try {
      const module = await Promise.race([load(address), tooLong]);
      return checkedDefinition((module as { default?: unknown }).default, plugin);
    } catch (error) {
      throw error instanceof SyntaxError ? await located(error, address) : error;
    } finally {
      clearTimeout(timer!);
    }
  }

  /** Ends everything that the old version of a plugin does. */
  private drop(plugin: string): void {
    this.modules.delete(plugin);
    for (const life of [...(this.lives.get(plugin) ?? [])]) this.endLife(plugin, life);
    this.pageProblems.forget(plugin);
    for (const id of this.failed.keys()) if (pluginIn(id) === plugin) this.failed.delete(id);
    this.forgetCustoms(plugin);
  }

  private begin(plugin: string): HostLife {
    const life = new HostLife(
      plugin,
      this.parts,
      (what) => {
        if (what === 'layers') this.ownLayers = null;
        this.parts.onChange(what);
      },
      (error) => this.reportFor(plugin, error),
    );
    const lives = this.lives.get(plugin) ?? new Set();
    this.lives.set(plugin, lives.add(life));
    return life;
  }

  private endLife(plugin: string, life: HostLife): void {
    life.end();
    this.lives.get(plugin)?.delete(life);
  }

  // ---------------------------------------------------------------- panels

  mountPanel(plugin: string, panel: string, element: HTMLElement): () => void {
    const place: Panel = { plugin, panel, element, life: null };
    this.mounted.add(place);
    void this.fill(place);
    return () => {
      this.mounted.delete(place);
      if (place.life) this.endLife(plugin, place.life);
      element.replaceChildren();
    };
  }

  /** The recording closes, and panels are about flights: they end, and begin anew with the next recording. */
  rest(): void {
    this.resting = true;
    for (const { plugin, life, element } of this.mounted) {
      if (life) this.endLife(plugin, life);
      element.replaceChildren();
    }
  }

  /** A recording is open. */
  wake(): void {
    if (!this.resting) return;
    this.resting = false;
    for (const panel of this.mounted) void this.fill(panel);
  }

  private async fill(place: Panel): Promise<void> {
    const info = this.infos.find(({ id }) => id === place.plugin);
    place.life = null;
    place.element.replaceChildren();
    // Without the plugin the panel stays empty until it is there again.
    if (!info?.web || this.resting) return;
    const life = (place.life = this.begin(place.plugin));
    const what = `Panel "${place.panel}"`;
    const definition = await this.load(info);
    if (life.isOver || !definition) return;
    // A page element of its own: what the old version still writes does not get into the new one.
    const element = document.createElement('div');
    element.className = 'plugin-panel';
    try {
      const panel = definition.panels?.[place.panel];
      if (!panel) throw new Error('The plugin has no panel of this name any more');
      place.element.replaceChildren(element);
      const end = await panel.mount(element, life.host);
      if (typeof end !== 'function') return;
      const safeEnd = () => {
        try {
          end();
        } catch (error) {
          this.reportFor(place.plugin, error, what);
        }
      };
      // It may have closed while the plugin was still loading something.
      if (life.isOver) safeEnd();
      else life.host.signal.addEventListener('abort', safeEnd);
    } catch (error) {
      if (life.isOver) return;
      element.remove();
      this.endLife(place.plugin, life);
      this.reportFor(place.plugin, error, what);
    }
  }

  // ---------------------------------------------------------------- layers

  draw(view: CustomView, { style: _style, highlighted: _row, zoom: _zoom, ...look }: LayerView): Layer[] {
    const { id, spec, table } = view;
    const plugin = pluginIn(id);
    let custom = this.customs.get(view);
    if (!custom) this.customs.set(view, (custom = { plugin, life: null }));
    const info = this.infos.find((entry) => entry.id === plugin);
    if (!info || this.failed.has(id)) return [];
    if (!info.web) return this.fail(id, info, new Error('The plugin has no web/index.js that could draw it'));
    const module = this.modules.get(plugin);
    if (!module) void this.load(info);
    if (!module?.definition) return [];
    if (!custom.life || custom.life.isOver) custom.life = this.begin(plugin);
    custom.life.endSubscriptions();
    try {
      const make = module.definition.layers?.[spec.layer];
      if (!make) {
        const names = Object.keys(module.definition.layers ?? {}).join(', ') || 'none';
        throw new Error(`web/index.js has no layer "${spec.layer}". It has: ${names}`);
      }
      const { opacity, visible, beforeId } = look;
      const made = make({ id, table, options: spec.options, opacity, beforeId, host: custom.life.host });
      const layers = prepared([made].flat(), id, { beforeId, ...(!visible && { visible }) });
      if (visible) this.checkSoon(info, id, layers, table.numRows > 0 ? `Layer "${spec.layer}"` : null);
      return layers;
    } catch (error) {
      return this.fail(id, info, error, `Layer "${spec.layer}"`);
    }
  }

  end(view: ResultLayerView): void {
    this.failed.delete(view.id);
    const custom = this.customs.get(view as CustomView);
    this.customs.delete(view as CustomView);
    if (custom?.life) this.endLife(custom.plugin, custom.life);
    if (this.pageProblems.forgetSource(view.id)) this.publish();
  }

  /** What plugins put on the map by themselves. */
  layers(beforeId: string | undefined): Layer[] {
    if (this.ownLayers && this.ownLayers.beforeId === beforeId) return this.ownLayers.layers;
    const layers: Layer[] = [];
    if (this.lives.size > 0) {
      for (const [plugin, lives] of this.lives) {
        const info = this.infos.find((entry) => entry.id === plugin);
        for (const life of lives) {
          if (!info || life.layers.length === 0) continue;
          const id = `plugin:${plugin}:${this.numberOf(life)}`;
          if (this.failed.has(id)) continue;
          try {
            const own = prepared(life.layers, id, { beforeId });
            layers.push(...own);
            this.checkSoon(info, id, own, null);
          } catch (error) {
            this.fail(id, info, error, 'map.setLayers');
          }
        }
      }
    }
    this.ownLayers = { beforeId, layers };
    return layers;
  }

  /** The map was made anew and has thrown away the layers of the old one. */
  forgetLayers(): void {
    this.ownLayers = null;
  }

  private readonly numbers = new WeakMap<HostLife, number>();

  private numberOf(life: HostLife): number {
    let number = this.numbers.get(life);
    if (number === undefined) this.numbers.set(life, (number = this.lifeNumber++));
    return number;
  }

  /** Why nothing is drawn, or null. */
  layerError(id: string): string | null {
    return this.failed.get(id) ?? null;
  }

  /**
   * An error of a layer on the map, which then disappears. `id` is that of the layer of a result, or "plugin:density:3" for
   * those that `host.map.setLayers` got.
   */
  onLayerError(error: unknown, id: string): void {
    if (this.failed.has(id)) return;
    const isOwn = id.startsWith('plugin:');
    const layer = [...this.customs.keys()].find((view) => view.id === id)?.spec.layer;
    const info = this.infos.find((entry) => entry.id === pluginIn(id));
    if (info) this.fail(id, info, error, isOwn ? 'map.setLayers' : layer && `Layer "${layer}"`);
    else this.failed.set(id, messageOf(error));
    if (isOwn) this.ownLayers = null;
    this.parts.onChange('layers');
  }

  /** An error in a function that a plugin gave to its layer, or in a layer that is gone. No layer has to go for it. */
  reportCall(error: unknown, layerId: string): boolean {
    const info = this.infos.find(({ id }) => id === pluginIn(layerId));
    if (info) this.report(info, error);
    return info !== undefined;
  }

  /** An error while looking for what is under the pointer. Nobody knows the layer, but the plugin. */
  onPickError(error: unknown): boolean {
    const info = pluginOf(error, this.infos);
    if (!info) return false;
    for (const [view, custom] of this.customs) {
      if (custom.plugin === info.id) this.onLayerError(error, view.id);
    }
    for (const life of this.lives.get(info.id) ?? []) {
      if (life.layers.length > 0) this.onLayerError(error, `plugin:${info.id}:${this.numberOf(life)}`);
    }
    return true;
  }

  private fail(id: string, plugin: PluginInfo, error: unknown, what?: string): [] {
    this.failed.set(id, messageOf(error));
    this.report(plugin, error, what, id);
    return [];
  }

  private forgetCustoms(plugin: string): void {
    for (const [view, custom] of this.customs) if (custom.plugin === plugin) view.forget();
    this.parts.onChange('layers');
  }

  /**
   * deck.gl says nothing about shaders that do not compile, and a layer in which a method is missing often draws nothing
   * and gives no message either. `name`: what to call the layer if it should draw something; null if it may be empty.
   */
  private checkSoon(plugin: PluginInfo, id: string, layers: Layer[], name: string | null): void {
    const timer = setTimeout(() => {
      this.checks.delete(timer);
      const current = layers.flatMap((layer) => layer.getCurrentLayer() ?? []);
      if (current.length === 0 || this.modules.get(plugin.id)?.plugin !== plugin) return;
      const parts = current.flatMap(leavesOf);
      const mistake = shaderMistake(parts);
      if (mistake) return this.onLayerError(new Error(mistake), id);
      const reason = name && emptiness(parts);
      if (reason) this.report(plugin, new Error(reason), name, id);
    }, EMPTY_MS);
    this.checks.add(timer);
  }

  // ---------------------------------------------------------------- tracks

  /** Colours and hidden flights of all plugins, the last one on top; null if no plugin wants any. */
  trackLooks(style: ResolvedStyle, flights: number): { colors: Int32Array; hidden: Uint8Array } | null {
    const looks = [...this.lives.values()].flatMap((lives) =>
      [...lives].flatMap(({ trackLook }) => trackLook ?? []),
    );
    if (looks.length === 0) return null;
    const colors = new Int32Array(flights).fill(-1);
    const hidden = new Uint8Array(flights);
    for (const look of looks) {
      const byText = new Map<string, number>();
      for (let i = 0; i < Math.min(flights, look.colors?.length ?? 0); i++) {
        const text = look.colors![i];
        if (text === null || text === undefined) continue;
        let color = byText.get(text);
        if (color === undefined) byText.set(text, (color = packedColor(findColor(style, text) ?? '#888888')));
        colors[i] = color;
      }
      for (let i = 0; i < Math.min(flights, look.hidden?.length ?? 0); i++)
        if (look.hidden![i]) hidden[i] = 1;
    }
    return { colors, hidden };
  }

  // ---------------------------------------------------------------- telling

  /** From a listener on a button, a timer or a promise of a plugin. */
  private readonly onPageError = (event: ErrorEvent | PromiseRejectionEvent): void => {
    const error: unknown = 'reason' in event ? event.reason : event.error;
    if (isAbort(error)) return void event.preventDefault();
    const info = pluginOf(error, this.infos);
    if (!info) return;
    event.preventDefault();
    this.report(info, error);
  };

  private reportFor(plugin: string, error: unknown, what?: string): void {
    const info = this.infos.find(({ id }) => id === plugin);
    if (info) this.report(info, error, what);
  }

  /** `source`: id of the layer of a result, with which the problem goes away again. */
  private report(plugin: PluginInfo, error: unknown, what?: string, source?: string): void {
    // Whatever ended together with a panel or a layer.
    if (isAbort(error)) return;
    // The author looks there first.
    console.error(`Plugin "${plugin.id}"`, error);
    if (this.pageProblems.add(problemOf(plugin, error, what), source)) this.publish();
  }

  private publish(): void {
    const panels = this.infos.flatMap(({ id }) =>
      Object.entries(this.modules.get(id)?.definition?.panels ?? {}).map(
        ([panel, { title, description }]) => ({
          ...{ plugin: id, panel, title: String(title ?? panel), description: String(description ?? '') },
        }),
      ),
    );
    this.told = { problems: [...this.serverProblems, ...this.pageProblems.all], panels };
    for (const listener of [...this.listeners]) listener();
    this.parts.onChange('list');
  }

  destroy(): void {
    this.asked?.abort();
    for (const timer of this.checks) clearTimeout(timer);
    removeEventListener('error', this.onPageError);
    removeEventListener('unhandledrejection', this.onPageError);
    this.listeners.clear();
    for (const [plugin, lives] of this.lives) for (const life of [...lives]) this.endLife(plugin, life);
    this.mounted.clear();
  }
}

/** Whether a layer of deck.gl belongs to the one with this id: the ids of parts begin with that of the whole. */
export const isPartOf = (layerId: string, id: string): boolean =>
  layerId === id || layerId.startsWith(`${id}/`) || layerId.startsWith(`${id}-`);

/** "result:density.map:cells" and "plugin:density:3" both belong to the plugin "density". */
const pluginIn = (id: string): string => id.split(':')[1]!.split('.')[0]!;

function checkedDefinition(value: unknown, { id }: PluginInfo): PluginDefinition {
  const isObject = (part: unknown): part is object => typeof part === 'object' && part !== null;
  if (!isObject(value)) {
    throw new Error(
      'web/index.js must have a default export: export default definePlugin({ api: 1, id: "...", ... })',
    );
  }
  const definition = value as Partial<PluginDefinition>;
  if ((definition.api as number) !== API) {
    throw new Error(
      `web/index.js is made for version ${String(definition.api)} of the plugin interface. This page has version ${API}`,
    );
  }
  if (definition.id !== id) {
    throw new Error(`web/index.js has the id "${String(definition.id)}", but the plugin is called "${id}"`);
  }
  for (const [name, layer] of Object.entries(definition.layers ?? {})) {
    if (typeof layer !== 'function')
      throw new Error(`The layer "${name}" is not a function that returns a layer`);
  }
  for (const [name, panel] of Object.entries(definition.panels ?? {})) {
    if (typeof panel?.mount !== 'function') throw new Error(`The panel "${name}" has no function "mount"`);
  }
  return definition as PluginDefinition;
}

const classNumbers = new WeakMap<object, number>();
let classes = 0;

/** deck.gl passes on what a layer keeps to the next one with its id. A layer of another class could not use it. */
function classNumber(layer: Layer): number {
  let number = classNumbers.get(layer.constructor);
  if (number === undefined) classNumbers.set(layer.constructor, (number = classes++));
  return number;
}

/**
 * The layers of a plugin with ids that no other plugin can have. They are copies: a layer of deck.gl can be on the map
 * only once, and a plugin may give the same one again.
 */
function prepared(made: readonly unknown[], id: string, props: Record<string, unknown>): Layer[] {
  return made.flatMap((layer) => {
    if (layer === null || layer === undefined || layer === false) return [];
    if (!(layer instanceof Layer)) {
      throw new Error(
        'This is not a layer of the deck.gl of this page. Import @deck.gl/core and @deck.gl/layers, and do not put them into your own file',
      );
    }
    const { beforeId = props.beforeId } = layer.props as { beforeId?: string };
    const ownId = isPartOf(layer.id, id) ? layer.id : `${id}/${layer.id}`;
    return [layer.clone({ ...props, beforeId, id: `${ownId}/${classNumber(layer)}` })];
  });
}

/** What the graphics card says about the shaders of these layers, or null if it takes them. */
function shaderMistake(layers: Layer[]): string | null {
  for (const layer of layers) {
    const broken = layer.getModels().find(({ pipeline }) => pipeline.isErrored);
    if (!broken) continue;
    const name = (layer.constructor as typeof Layer).layerName;
    for (const shader of [broken.pipeline.vs, broken.pipeline.fs]) {
      const found = shader?.getCompilationInfoSync()?.find(({ type }) => type === 'error');
      if (!found) continue;
      const line = shader!.source.split('\n')[found.lineNum - 1]?.trim();
      return `The ${shader!.stage} shader of ${name} does not compile: ${found.message.trim()}${line ? `. In the line: ${line}` : ''}`;
    }
    return `The shaders of ${name} do not fit together. The console of the browser says more`;
  }
  return null;
}

/** Why nothing of these layers can be seen, or null if one of them draws. */
function emptiness(parts: Layer[]): string | null {
  if (parts.length === 0 || parts.some((layer) => !layer.isLoaded)) return null;
  const reasons = parts.map((layer) => {
    const name = (layer.constructor as typeof Layer).layerName;
    const models = layer.getModels();
    if (models.length === 0) {
      return `${name} draws nothing: it has no model. Set this.state.model in initializeState, or write getModels()`;
    }
    if (models.every((model) => model.isInstanced && model.instanceCount === 0)) {
      return `${name} draws nothing: it has 0 instances. Set "data" of the layer, or write getNumInstances()`;
    }
    return null;
  });
  return reasons.every((reason) => reason !== null) ? reasons[0]! : null;
}

function leavesOf(layer: Layer): Layer[] {
  if (!layer.isComposite) return [layer];
  return (layer as unknown as { getSubLayers(): Layer[] }).getSubLayers().flatMap(leavesOf);
}

/** The browser names the line of a syntax error only to a script element, not to `import()`. */
function located(error: SyntaxError, address: string): Promise<unknown> {
  return new Promise((resolve) => {
    const script = document.createElement('script');
    const finish = (result: unknown) => {
      clearTimeout(timer);
      removeEventListener('error', onError, true);
      script.remove();
      resolve(result);
    };
    const onError = (event: ErrorEvent) => {
      if (event.filename !== address) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const placed = new SyntaxError(error.message);
      placed.stack = `SyntaxError: ${error.message}\n    at ${address}:${event.lineno}:${event.colno}`;
      finish(placed);
    };
    const timer = setTimeout(() => finish(error), 1000);
    addEventListener('error', onError, true);
    script.type = 'module';
    script.src = address;
    document.head.append(script);
  });
}
