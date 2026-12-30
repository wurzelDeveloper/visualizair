// @vitest-environment happy-dom
import { ScatterplotLayer } from '@deck.gl/layers';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CustomDrawer, CustomView, LayerView } from '../../src/plugin/layers.ts';
import { resultLayer } from '../../src/plugin/layers.ts';
import { Plugins, type PluginsParts } from '../../src/plugin/plugins.ts';
import { pluginOf, problemOf } from '../../src/plugin/problems.ts';
import type { LayerInput, LayerSpec, PluginHost, PluginInfo } from '../../src/plugin/types.ts';
import { initialState } from '../../src/state.ts';
import { createStore } from '../../src/store.ts';
import type { ViewerState } from '../../src/types.ts';
import { resultTable, style } from './results.ts';

const info = (id: string, version = '1'): PluginInfo => ({
  ...{ id, title: id, description: '', version, bundled: false, analyses: [], attributes: [] },
  web: `/api/plugins/${id}/web/${version}/index.js`,
});

let made: Plugins[] = [];
beforeEach(() => void vi.spyOn(console, 'error').mockImplementation(() => undefined));
afterEach(() => {
  for (const plugins of made) plugins.destroy();
  made = [];
  vi.restoreAllMocks();
  vi.useRealTimers();
});

/** `modules` by plugin id: what `import()` gives, or an error. */
async function setup(modules: Record<string, unknown>, infos = Object.keys(modules).map((id) => info(id))) {
  const store = createStore<ViewerState>(initialState());
  const data = new Set<() => void>();
  const answer = { plugins: infos, problems: [] as never[] };
  const parts = {
    api: { address: '', plugins: () => Promise.resolve(answer) },
    ...{ store, look: () => style, mode: () => 'light', notify: vi.fn(), onChange: vi.fn() },
    current: () => ({ detail: { id: 'day', version: 'v1' } }),
    shown: () => null,
    onData: (listener: () => void) => {
      data.add(listener);
      return () => data.delete(listener);
    },
    importModule: vi.fn((address: string) => {
      const found = modules[/plugins\/([^/]+)\//.exec(address)![1]!];
      if (found instanceof Error) return Promise.reject(found);
      return found instanceof Promise ? found : Promise.resolve(found);
    }),
  };
  const plugins = new Plugins(parts as unknown as PluginsParts);
  made.push(plugins);
  await plugins.reload();
  const messages = () => plugins.problems.map(({ plugin, message }) => `${plugin}: ${message}`);
  const element = document.createElement('div');
  return { plugins, parts, store, answer, data, messages, element };
}
const settle = () => new Promise((resolve) => setTimeout(resolve));

const withPanel = (id: string, mount: (element: HTMLElement, host: PluginHost) => unknown) => ({
  default: { api: 1, id, panels: { main: { title: 'Main', mount } } },
});
const withLayer = (id: string, layer: (input: LayerInput) => unknown) => ({
  default: { api: 1, id, layers: { dots: layer } },
});

describe('loading a plugin', () => {
  it('waits until somebody needs it', async () => {
    const { plugins, parts } = await setup({ a: withPanel('a', () => undefined) });
    expect(plugins.list.map(({ id }) => id)).toEqual(['a']);
    expect(parts.importModule).not.toHaveBeenCalled();
    await plugins.loadPanels();
    await plugins.loadPanels();
    expect(parts.importModule).toHaveBeenCalledTimes(1);
    expect(parts.importModule.mock.calls[0]![0]).toMatch(/^http.*\/api\/plugins\/a\/web\/1\/index\.js$/);
    expect(plugins.panels).toEqual([{ plugin: 'a', panel: 'main', title: 'Main', description: '' }]);
  });

  it('says what is wrong with a module, and loads the others', async () => {
    const { plugins, messages } = await setup({
      none: {},
      old: { default: { api: 7, id: 'old' } },
      other: { default: { api: 1, id: 'else' } },
      bad: { default: { api: 1, id: 'bad', layers: { dots: 5 } } },
      worse: { default: { api: 1, id: 'worse', panels: { main: { title: 'x' } } } },
      throws: new TypeError('Failed to fetch'),
      good: withPanel('good', () => undefined),
    });
    await plugins.loadPanels();
    const text = messages().join('\n');
    expect(text).toContain('none: web/index.js must have a default export');
    expect(text).toContain(
      'old: web/index.js is made for version 7 of the plugin interface. This page has version 1',
    );
    expect(text).toContain('other: web/index.js has the id "else", but the plugin is called "other"');
    expect(text).toContain('bad: The layer "dots" is not a function');
    expect(text).toContain('worse: The panel "main" has no function "mount"');
    expect(text).toContain('throws: Failed to fetch');
    expect(messages()).toHaveLength(6);
    expect(plugins.panels.map(({ plugin }) => plugin)).toEqual(['good']);
  });

  it('gives up on a module that never finishes', async () => {
    vi.useFakeTimers();
    const { plugins, messages } = await setup({ slow: new Promise(() => undefined) });
    const loaded = plugins.loadPanels();
    await vi.advanceTimersByTimeAsync(15_000);
    await loaded;
    expect(messages()[0]).toContain('did not finish loading in 15 seconds');
  });
});

describe('panels', () => {
  it('open and close', async () => {
    const end = vi.fn();
    let signal: AbortSignal | undefined;
    const { plugins, element } = await setup({
      a: withPanel('a', (place, host) => {
        place.textContent = 'Hello';
        signal = host.signal;
        return end;
      }),
    });
    const close = plugins.mountPanel('a', 'main', element);
    await settle();
    expect(element.textContent).toBe('Hello');
    close();
    expect(element.childNodes).toHaveLength(0);
    expect(end).toHaveBeenCalledTimes(1);
    expect(signal!.aborted).toBe(true);
  });

  it('that close while they load never mount, and late ends are called', async () => {
    const mount = vi.fn();
    const { plugins, element } = await setup({ a: withPanel('a', mount) });
    plugins.mountPanel('a', 'main', element)();
    await settle();
    expect(mount).not.toHaveBeenCalled();

    const end = vi.fn();
    let ready!: (end: () => void) => void;
    const slow = await setup({
      b: withPanel('b', () => new Promise<() => void>((resolve) => (ready = resolve))),
    });
    const close = slow.plugins.mountPanel('b', 'main', slow.element);
    await settle();
    close();
    ready(end);
    await settle();
    expect(end).toHaveBeenCalledTimes(1);
  });

  it('that fail go away and are reported once with the plugin', async () => {
    const { plugins, element, messages } = await setup({
      a: withPanel('a', (place) => {
        place.textContent = 'half';
        throw new Error('no data');
      }),
      b: withPanel('b', () => Promise.reject(new Error('later'))),
    });
    plugins.mountPanel('a', 'main', element);
    const other = document.createElement('div');
    plugins.mountPanel('b', 'main', other);
    await settle();
    expect(messages()).toEqual(['a: Panel "main": no data', 'b: Panel "main": later']);
    expect(element.textContent).toBe('');
  });

  it('that never finish mounting do not hold up anything', async () => {
    const { plugins, element, messages } = await setup({
      a: withPanel('a', (place) => {
        place.textContent = 'waiting';
        return new Promise(() => undefined);
      }),
    });
    const close = plugins.mountPanel('a', 'main', element);
    await settle();
    expect(element.textContent).toBe('waiting');
    close();
    expect(element.childNodes).toHaveLength(0);
    expect(messages()).toEqual([]);
  });

  it('are filled anew by a new version, whose problems start from nothing', async () => {
    const modules: Record<string, unknown> = {
      a: withPanel('a', (place, host) => {
        host.state.subscribe(null, () => {
          throw new Error('old listener');
        });
        place.textContent = 'old';
      }),
      b: withPanel('b', (place) => void (place.textContent = 'b')),
    };
    const { plugins, element, answer, store, messages } = await setup(modules);
    const other = document.createElement('div');
    plugins.mountPanel('a', 'main', element);
    plugins.mountPanel('b', 'main', other);
    await settle();
    store.set({ theme: 'dark' });
    expect(messages()).toEqual(['a: old listener']);
    const kept = other.firstChild;
    modules.a = withPanel('a', (place) => void (place.textContent = 'new'));
    answer.plugins = [info('a', '2'), info('b')];
    await plugins.reload();
    await settle();
    expect(element.textContent).toBe('new');
    expect(other.firstChild).toBe(kept);
    store.set({ theme: 'light' });
    expect(messages()).toEqual([]);
  });

  it('end with the recording and begin anew with the next one, without seeing that there is none', async () => {
    const end = vi.fn();
    const onData = vi.fn();
    const onState = vi.fn();
    const mount = vi.fn((place: HTMLElement, host: PluginHost) => {
      place.textContent = 'Hello';
      host.data.onChange(onData);
      host.state.subscribe(null, onState);
      host.tracks.style({ hidden: Uint8Array.of(1) });
      host.map.setLayers([new ScatterplotLayer({ id: 'own', data: [] })]);
      return end;
    });
    const { plugins, element, data, store, messages } = await setup({ a: withPanel('a', mount) });
    const close = plugins.mountPanel('a', 'main', element);
    await settle();
    expect(plugins.layers(undefined)).toHaveLength(1);
    plugins.rest();
    expect(element.childNodes).toHaveLength(0);
    expect(end).toHaveBeenCalledTimes(1);
    expect([data.size, plugins.layers(undefined).length, plugins.trackLooks(style, 1)]).toEqual([0, 0, null]);
    store.set({ theme: 'dark' });
    expect(onState).not.toHaveBeenCalled();
    // One that opens meanwhile waits, too.
    const other = document.createElement('div');
    plugins.mountPanel('a', 'main', other);
    await plugins.reload();
    await settle();
    expect(mount).toHaveBeenCalledTimes(1);
    plugins.wake();
    plugins.wake();
    await settle();
    expect(mount).toHaveBeenCalledTimes(3);
    expect([element.textContent, other.textContent]).toEqual(['Hello', 'Hello']);
    close();
    plugins.rest();
    plugins.wake();
    await settle();
    expect(element.childNodes).toHaveLength(0);
    expect(messages()).toEqual([]);
  });

  it('stay empty after their plugin is gone', async () => {
    const { plugins, element, answer } = await setup({
      a: withPanel('a', (place) => void (place.textContent = 'a')),
    });
    plugins.mountPanel('a', 'main', element);
    await settle();
    answer.plugins = [];
    await plugins.reload();
    await settle();
    expect(element.childNodes).toHaveLength(0);
    expect(plugins.panels).toEqual([]);
  });
});

describe('the host', () => {
  const open = async (use: (host: PluginHost) => void) => {
    let host!: PluginHost;
    const all = await setup({ a: withPanel('a', (_, given) => void use((host = given))) });
    const close = all.plugins.mountPanel('a', 'main', all.element);
    await settle();
    return { ...all, host, close };
  };

  it('ends subscriptions that a plugin forgets, and does nothing for it after that', async () => {
    const onState = vi.fn();
    const onData = vi.fn();
    const { store, data, host, close, parts } = await open((given) => {
      given.state.subscribe(['theme'], onState);
      given.data.onChange(onData);
    });
    store.set({ theme: 'dark' });
    for (const listener of data) listener();
    expect([onState.mock.calls.length, onData.mock.calls.length]).toEqual([1, 1]);
    host.tracks.style({ hidden: Uint8Array.of(1) });
    close();
    store.set({ theme: 'light' });
    expect(onState).toHaveBeenCalledTimes(1);
    expect(data.size).toBe(0);
    host.state.set({ theme: 'dark' });
    host.notify('x');
    host.tracks.style({ hidden: Uint8Array.of(1) });
    expect(store.get().theme).toBe('light');
    expect(parts.notify).not.toHaveBeenCalled();
  });

  it('refuses values that would stop the map', async () => {
    const { host, store } = await open(() => undefined);
    expect(() => host.state.set({ timeWindow: [5, NaN] })).toThrow('cannot take this value for "timeWindow"');
    expect(() => host.state.set({ camera: { longitude: 'x' } as never })).toThrow('"camera"');
    expect(() => host.tracks.style({ colors: ['red-ish'] })).toThrow('"red-ish" is not a colour');
    expect(() => host.style.color('nothing', 1)).toThrow('has no scale "nothing"');
    host.state.set({ altitude: [null, 3000] });
    expect(store.get().altitude).toEqual([null, 3000]);
    host.filterFlights({ ids: [3, 4], label: 'Mine' });
    expect(store.get().filter.flights).toEqual({ ids: [3, 4], label: 'Mine', version: 'v1' });
    host.filterFlights(null);
    expect(store.get().filter.flights).toBeNull();
  });

  it('gives colours of the style', async () => {
    const { host } = await open(() => undefined);
    const { colors, missing } = style.scales.density!;
    expect(host.style.color('density', 100, [1, 100])).toBe(colors.at(-1));
    expect(host.style.color('density', NaN, [1, 100])).toBe(missing);
    expect(() => host.style.color('density', 1)).toThrow('has no fixed range');
  });

  it('colours and hides flights for all plugins together', async () => {
    const { plugins, host, close } = await open(() => undefined);
    expect(plugins.trackLooks(style, 3)).toBeNull();
    host.tracks.style({ colors: ['#010203', null], hidden: Uint8Array.of(0, 0, 1, 1) });
    const looks = plugins.trackLooks(style, 3)!;
    expect([...looks.colors]).toEqual([0x010203, -1, -1]);
    expect([...looks.hidden]).toEqual([0, 0, 1]);
    close();
    expect(plugins.trackLooks(style, 3)).toBeNull();
  });
});

describe('layers of plugins', () => {
  const view: LayerView = {
    ...{ style, opacity: 0.5, visible: true, beforeId: 'labels', highlighted: null, zoom: 5 },
  };
  const spec = {
    ...{ kind: 'custom', id: 'cells-dots', title: 'Dots', table: 'table', tooltip: [], opacity: null },
    ...{ visible: true, layer: 'dots', options: { size: 3 } },
  } as LayerSpec;
  const layerOf = (plugin: string, drawer: CustomDrawer, more: object = {}) =>
    resultLayer(
      `${plugin}.cells`,
      { ...spec, ...more } as LayerSpec,
      resultTable({ n: [1, 2] }),
      drawer,
    ) as CustomView;
  const dots = ({ id }: { id: string }) => new ScatterplotLayer({ id, data: [] });

  it('are drawn as soon as the module is there, and made once for the same look', async () => {
    const make = vi.fn((input: LayerInput) => dots(input));
    const { plugins, parts } = await setup({ a: withLayer('a', make) });
    const layer = layerOf('a', plugins);
    expect(layer.layers(view)).toEqual([]);
    await settle();
    expect(parts.onChange).toHaveBeenCalledWith('layers');
    const [first] = layer.layers(view);
    expect(first!.id).toMatch(/^result:a\.cells:cells-dots\/\d+$/);
    expect((first!.props as { beforeId?: string }).beforeId).toBe('labels');
    expect(layer.layers({ ...view, highlighted: 1, zoom: 9 })[0]).toBe(first);
    expect(make).toHaveBeenCalledTimes(1);
    expect(make.mock.calls[0]![0]).toMatchObject({ options: { size: 3 }, opacity: 0.5 });
    expect(layer.layers({ ...view, opacity: 0.6 })[0]).not.toBe(first);
  });

  it('of two plugins may have the same name', async () => {
    const same = () => new ScatterplotLayer({ id: 'same', data: [] });
    const { plugins } = await setup({ a: withLayer('a', same), b: withLayer('b', same) });
    const layers = [layerOf('a', plugins), layerOf('b', plugins)];
    for (const layer of layers) layer.layers(view);
    await settle();
    const ids = layers.flatMap((layer) => layer.layers(view)).map(({ id }) => id);
    expect(new Set(ids).size).toBe(2);
  });

  it('that fail are reported and stay away until a new version comes', async () => {
    const modules: Record<string, unknown> = {
      a: withLayer('a', () => {
        throw new Error('no column');
      }),
    };
    const { plugins, messages, answer } = await setup(modules);
    const layer = layerOf('a', plugins);
    layer.layers(view);
    await settle();
    expect(layer.layers(view)).toEqual([]);
    expect(messages()).toEqual(['a: Layer "dots": no column']);
    expect(plugins.layerError(layer.id)).toBe('no column');
    modules.a = withLayer('a', dots);
    answer.plugins = [info('a', '2')];
    await plugins.reload();
    layer.layers(view);
    await settle();
    expect(layer.layers(view)).toHaveLength(1);
    expect(plugins.layerError(layer.id)).toBeNull();
    expect(messages()).toEqual([]);
  });

  it('must exist and come from the deck.gl of the page', async () => {
    const { plugins } = await setup({
      a: withLayer('a', () => ({ id: 'x', props: {} })),
      b: withLayer('b', dots),
    });
    const strange = layerOf('a', plugins);
    const missing = layerOf('b', plugins, { layer: 'dosts' });
    for (const layer of [strange, missing]) layer.layers(view);
    await settle();
    for (const layer of [strange, missing]) expect(layer.layers(view)).toEqual([]);
    expect(plugins.layerError(strange.id)).toContain('not a layer of the deck.gl of this page');
    expect(plugins.layerError(missing.id)).toBe('web/index.js has no layer "dosts". It has: dots');
  });

  it('that fail while deck.gl draws go away and nothing else does', async () => {
    const { plugins, messages, parts } = await setup({ a: withLayer('a', dots), b: withLayer('b', dots) });
    const layers = [layerOf('a', plugins), layerOf('b', plugins)] as const;
    for (const layer of layers) layer.layers(view);
    await settle();
    const wrapped = new Error('drawing ScatterplotLayer: shader', { cause: new Error('shader') });
    plugins.onLayerError(wrapped, layers[0].id);
    plugins.onLayerError(wrapped, layers[0].id);
    expect(messages()).toEqual(['a: Layer "dots": shader']);
    expect(parts.onChange).toHaveBeenLastCalledWith('layers');
    expect(plugins.layerError(layers[0].id)).toBe('shader');
    expect(layers[1].layers(view)).toHaveLength(1);
  });

  it('of another class get another id, because deck.gl passes on what the old one keeps', async () => {
    // In a new version of the plugin the class may even have the same name.
    class Dots extends ScatterplotLayer {
      static override layerName = 'ScatterplotLayer';
    }
    let isNew = false;
    const make = ({ id }: LayerInput) => (isNew ? new Dots({ id, data: [] }) : dots({ id }));
    const { plugins } = await setup({ a: withLayer('a', make) });
    const layer = layerOf('a', plugins);
    const idAt = (opacity: number) => layer.layers({ ...view, opacity })[0]!.id;
    layer.layers(view);
    await settle();
    const first = idAt(0.1);
    expect(idAt(0.2)).toBe(first);
    isNew = true;
    expect(idAt(0.3)).not.toBe(first);
  });

  it('take their problems along when their result goes', async () => {
    const { plugins, messages, element } = await setup({
      a: {
        default: {
          ...{ api: 1, id: 'a', layers: { dots } },
          panels: {
            main: {
              title: 'Main',
              mount: () => {
                throw new Error('no room');
              },
            },
          },
        },
      },
    });
    const layer = layerOf('a', plugins);
    layer.layers(view);
    plugins.mountPanel('a', 'main', element);
    await settle();
    plugins.onLayerError(new Error('no column'), layer.id);
    expect(messages()).toEqual(['a: Panel "main": no room', 'a: Layer "dots": no column']);
    plugins.end(layer);
    expect(messages()).toEqual(['a: Panel "main": no room']);
  });

  it('subscribe anew each time without adding up', async () => {
    const { plugins, data } = await setup({
      a: withLayer('a', (input) => {
        input.host.data.onChange(() => undefined);
        return dots(input);
      }),
    });
    const layer = layerOf('a', plugins);
    layer.layers(view);
    await settle();
    for (const opacity of [0.1, 0.2, 0.3]) layer.layers({ ...view, opacity });
    expect(data.size).toBe(1);
    plugins.end(layer);
    expect(data.size).toBe(0);
  });

  it('of panels are on the map until the panel closes', async () => {
    const { plugins, element } = await setup({
      a: withPanel('a', (_, host) => host.map.setLayers([dots({ id: 'mine' })])),
    });
    const close = plugins.mountPanel('a', 'main', element);
    await settle();
    expect(plugins.layers('labels').map(({ id }) => id)).toEqual([
      expect.stringMatching(/^plugin:a:\d+\/mine\/\d+$/),
    ]);
    expect(plugins.layers('labels')).toBe(plugins.layers('labels'));
    close();
    expect(plugins.layers('labels')).toEqual([]);
  });
});

describe('problems', () => {
  const plugin = info('slow');
  const error = Object.assign(new Error('x is not defined'), {
    stack: `ReferenceError: x is not defined
    at draw (http://localhost:8765/api/plugins/slow/web/1/parts/draw.js?t=5:12:7)
    at http://localhost:8765/assets/index-abc.js:1:100`,
  });

  it('name the file and the line of the plugin', () => {
    expect(pluginOf(error, [info('other'), plugin])).toBe(plugin);
    expect(problemOf(plugin, error, 'Panel "main"')).toMatchObject({
      ...{ plugin: 'slow', message: 'Panel "main": x is not defined', file: 'web/parts/draw.js', line: 12 },
    });
    expect(problemOf(plugin, 'just text')).toMatchObject({ message: 'just text', file: null, detail: null });
  });

  it('of buttons and forgotten promises belong to the plugin in whose code they occurred', async () => {
    const { messages } = await setup({ slow: {} });
    window.dispatchEvent(new ErrorEvent('error', { error, cancelable: true }));
    window.dispatchEvent(new ErrorEvent('error', { error: new Error('of the page') }));
    expect(messages()).toEqual(['slow: x is not defined']);
  });
});
