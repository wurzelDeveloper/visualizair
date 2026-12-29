/**
 * Runs analyses and plugins in a real browser with a real server, and checks what unit tests cannot see: pixels, the
 * pointer, and that no mistake in a plugin stops the map.
 *
 *   node web/sdk/dev/plugins.mjs [--only PART] DATASET OTHER
 *
 * DATASET: a day over Germany. OTHER: any other dataset. The server is that in packages/visualizair-server/.venv; it runs
 * with folders of its own, and with the plugins in web/sdk/dev/plugins and those below.
 */
import { spawn } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { launch } from '../../bench/browser.mjs';

const words = process.argv.slice(2);
const only = words[0] === '--only' ? words.splice(0, 2)[1] : null;
const [DATASET, OTHER] = words;
const PORT = 8773;
const PROGRAMS = process.platform === 'win32' ? 'Scripts' : 'bin';
const SERVER = fileURLToPath(
  new URL(`../../../packages/visualizair-server/.venv/${PROGRAMS}/visualizair`, import.meta.url),
);

/** web/index.js of plugins that cannot be used. They are texts, because no tool could read some of them as files. */
const BROKEN = {
  syntax: "import { definePlugin } from '@visualizair/sdk';\n\nconst a = ;\n",
  crash: 'const a = 1;\na.b.c;\nexport default { api: 1, id: "crash" };\n',
  future: "export default { api: 2, id: 'future' };\n",
  nothing: 'export const a = 1;\n',
  import: "import { a } from 'not-shared';\nexport default { api: 1, id: 'import' };\n",
  name: "import { nothing } from '@deck.gl/core';\nexport default { api: 1, id: 'name' };\n",
  forever: "await new Promise(() => {});\nexport default { api: 1, id: 'forever' };\n",
};
/** Has a panel with a layer of the same name as one of "demo". */
const TWIN = `import { ScatterplotLayer } from '@deck.gl/layers';
const layer = new ScatterplotLayer({ id: 'mine', data: [[10.5, 50.2]], getPosition: (place) => place,
  getRadius: 9000, getFillColor: [0, 0, 255] });
const mount = (_, host) => host.map.setLayers([layer]);
export default { api: 1, id: 'twin', panels: { layer: { title: 'Twin', mount } } };
`;

let failures = 0;
function check(name, passed, info) {
  if (!passed) failures += 1;
  console.log(
    `${passed ? 'ok    ' : 'FAILED'} ${name}${info === undefined ? '' : `: ${JSON.stringify(info)}`}`,
  );
}

const folder = mkdtempSync(join(tmpdir(), 'visualizair-plugins-'));
const plugins = join(folder, 'plugins');
cpSync(new URL('plugins', import.meta.url), plugins, { recursive: true });
for (const [name, text] of Object.entries({ ...BROKEN, twin: TWIN })) {
  mkdirSync(join(plugins, name, 'web'), { recursive: true });
  writeFileSync(join(plugins, name, 'web/index.js'), text);
}

const token = crypto.randomUUID();
const server = spawn(SERVER, ['serve', DATASET, OTHER, '--no-open', '--port', PORT, '--plugins', plugins], {
  stdio: ['ignore', 'pipe', 'inherit'],
  env: {
    ...process.env,
    VISUALIZAIR_TOKEN: token,
    ...Object.fromEntries(
      ['DATA', 'CONFIG', 'CACHE'].map((name) => [`XDG_${name}_HOME`, join(folder, name)]),
    ),
  },
});
// Also when this script fails, and it does not keep other jobs waiting for ever.
process.on('exit', () => server.kill());
setTimeout(() => {
  console.log('FAILED It takes too long.');
  process.exit(1);
}, 170_000).unref();
await new Promise((resolve, reject) => {
  server.stdout.on('data', (text) => String(text).includes('Open http') && resolve());
  server.on('exit', () => reject(new Error('The server did not start')));
});
Object.assign(process.env, {
  VISUALIZAIR_SERVER: `http://127.0.0.1:${PORT}`,
  VISUALIZAIR_TOKEN: token,
});
const vite = await createServer({
  configFile: fileURLToPath(new URL('vite.config.ts', import.meta.url)),
  logLevel: 'silent',
  server: { hmr: false, watch: null },
});
await vite.listen();
const browser = await launch();

/** In the page: what the checks below use. */
function helpers() {
  const { viewer } = window.page;
  const { analyses, store, plugins } = viewer;
  const help = {
    pause: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    /** Runs an analysis and waits until its result is drawn. */
    async show(name, params) {
      analyses.run(name, params);
      for (;;) {
        await help.pause(10);
        const shown = analyses.list.find(({ analysis }) => analysis === name);
        if (shown && !shown.job) {
          await window.page.frames(3);
          return { error: shown.error?.message ?? null, layer: shown.layers[0]?.error ?? null };
        }
      }
    },
    async closeAll() {
      for (const { analysis } of analyses.list) analyses.close(analysis);
      await window.page.frames(3);
    },
    async look(camera, mode = '2d') {
      const { view } = store.get();
      store.set({ view: { ...view, mode } });
      if (mode !== view.mode) await help.pause(1200);
      store.set({ camera: { pitch: 0, bearing: 0, ...camera } });
      await window.page.frames(5);
    },
    /** Takes the background map away, so that every pixel is that of a result. */
    onlyResults() {
      store.set({ showTracks: false });
      for (const { id, type } of viewer.stage.map.getStyle().layers) {
        if (!['background', 'custom'].includes(type))
          viewer.stage.map.setLayoutProperty(id, 'visibility', 'none');
      }
    },
    async pixels() {
      const canvas = viewer.stage.map.getCanvas();
      const { width, height } = canvas;
      const context = new OffscreenCanvas(width, height).getContext('2d');
      await new Promise((resolve) => {
        viewer.stage.map.once('render', () => {
          context.drawImage(canvas, 0, 0);
          resolve();
        });
        viewer.stage.map.triggerRepaint();
      });
      return context.getImageData(0, 0, width, height);
    },
    async colorAt(longitude, latitude) {
      const { data, width } = await help.pixels();
      const ratio = viewer.stage.map.getPixelRatio();
      const { x, y } = viewer.stage.map.project([longitude, latitude]);
      const at = 4 * (Math.round(y * ratio) * width + Math.round(x * ratio));
      return [...data.subarray(at, at + 3)];
    },
    mount(plugin, panel) {
      const element = document.createElement('div');
      document.body.append(element);
      const close = plugins.mountPanel(plugin, panel, element);
      return { element, close: () => (close(), element.remove()) };
    },
    /** The problems since the last question. */
    problems() {
      const all = plugins.problems.map(({ plugin, message, file, line }) => ({
        plugin,
        message,
        file,
        line,
      }));
      const news = all.filter((one) => !help.known.has(JSON.stringify(one)));
      for (const one of news) help.known.add(JSON.stringify(one));
      return news;
    },
    known: new Set(),
    hovers: [],
  };
  viewer.on('resultHover', (hover) => help.hovers.push(hover));
  Object.assign(window, { viewer, help });
}

async function open(size = { width: 1000, height: 700 }) {
  const page = await browser.newPage({ viewport: size });
  page.problems = [];
  page.on('pageerror', (error) => page.problems.push(String(error.stack)));
  await page.goto(`${vite.resolvedUrls.local[0]}?dataset=${basename(DATASET)}`);
  await page.waitForSelector('html[data-ready]', { state: 'attached', timeout: 20_000 });
  await page.evaluate(helpers);
  await page.evaluate('window.page.loaded()');
  return page;
}

async function closeChecked(page) {
  const errors = [...page.problems, ...(await page.evaluate('window.page.errors'))];
  check('the page reports no error', errors.length === 0, errors);
  await page.close();
}

const placeOf = (page, longitude, latitude) =>
  page.evaluate(
    (place) => {
      const { x, y } = window.viewer.stage.map.project(place);
      return [x, y];
    },
    [longitude, latitude],
  );

/** Moves the pointer there and says what the page tells about the row. */
async function hoverAt(page, longitude, latitude) {
  const [x, y] = await placeOf(page, longitude, latitude);
  await page.mouse.move(x - 3, y);
  await page.mouse.move(x, y);
  await page.waitForTimeout(400);
  return page.evaluate('window.help.hovers.at(-1)');
}

const parts = {
  /** Every pixel has the colour of the cell in which hex_cell puts its place, and there is no gap and no overlap. */
  async hexagons() {
    const page = await open({ width: 800, height: 600 });
    await page.evaluate('window.help.onlyResults()');
    const places = [
      [10, 50],
      [180, 0.3],
      [-70, -60],
    ];
    for (const [zoom, level] of [
      [5, 10],
      [9, 14],
      [13, 17],
      [9.37, 13],
    ]) {
      for (const [longitude, latitude] of places) {
        for (const mode of ['2d', '3d']) {
          const result = await page.evaluate(
            async ({ level, camera, mode }) => {
              const { help, viewer } = window;
              const { longitude, latitude } = camera;
              const { map } = viewer.stage;
              await help.look(camera, mode);
              const empty = await help.pixels();
              const grid = { level, longitude, latitude, half: 120 };
              await help.show('demo.grid', { ...grid, flat: true });
              viewer.analyses.setLayer('demo.grid', 'cells-hexagons', { opacity: 0.5 });
              await window.page.frames(3);
              const flat = new Uint32Array((await help.pixels()).data.buffer);
              // In 3D the background of the map itself has holes of single pixels.
              const background = new Uint32Array(empty.data.buffer);
              const usual = flat[flat.length / 2 + 400];
              const odd = flat.reduce(
                (sum, color, i) => sum + (color !== usual && background[i] === background[0]),
                0,
              );

              await help.show('demo.grid', { ...grid, flat: false });
              viewer.analyses.setLayer('demo.grid', 'cells-hexagons', { opacity: 1 });
              await window.page.frames(3);
              const { data, width, height } = await help.pixels();
              const ratio = map.getPixelRatio();
              const spots = [];
              for (let y = 5; y < height - 5; y += 23)
                for (let x = 5; x < width - 5; x += 23) spots.push([x, y]);
              // The four corners of each pixel: where they are in different cells the pixel can have either colour.
              const corners = spots.flatMap(([x, y]) =>
                [-0.1, 1.1].flatMap((dy) =>
                  [-0.1, 1.1].map((dx) => {
                    const { lng, lat } = map.unproject([(x + dx) / ratio, (y + dy) / ratio]).wrap();
                    return [lng, lat];
                  }),
                ),
              );
              const { error } = await help.show('demo.values', { level, places: JSON.stringify(corners) });
              if (error) throw new Error(error);
              const shown = viewer.analyses.list.find(({ analysis }) => analysis === 'demo.values');
              const values = (await shown.result.table('values')).numbers('value');
              const { colors } = viewer.look.scales.viridis;
              let right = 0;
              let wrong = 0;
              spots.forEach(([x, y], i) => {
                const own = values.subarray(4 * i, 4 * i + 4);
                if (own.some((value) => value !== own[0])) return;
                const color = Number.parseInt(colors[own[0]].slice(1), 16);
                const at = 4 * (y * width + x);
                const seen = (data[at] << 16) | (data[at + 1] << 8) | data[at + 2];
                const isSame = [16, 8, 0].every(
                  (shift) => Math.abs(((seen >> shift) & 255) - ((color >> shift) & 255)) <= 2,
                );
                if (isSame) right += 1;
                else wrong += 1;
              });
              return { odd, right, wrong };
            },
            {
              level,
              mode,
              camera: { longitude, latitude, zoom, ...(mode === '3d' && { pitch: 40, bearing: 30 }) },
            },
          );
          check(
            `zoom ${zoom}, level ${level}, ${longitude} ${latitude}, ${mode}`,
            result.odd === 0 && result.wrong === 0 && result.right > 200,
            result,
          );
        }
      }
    }
    await closeChecked(page);
  },

  /** Points, lines, areas and coloured tracks, and what the pointer finds. */
  async shapes() {
    const page = await open();
    const shown = await page.evaluate(async () => {
      const { help, viewer } = window;
      const result = await help.show('demo.shapes');
      const { visible } = viewer.current;
      await help.look({ longitude: 9.5, latitude: 50.1, zoom: 8 });
      help.onlyResults();
      await window.page.frames(5);
      const { palette } = viewer.look;
      const [layer] = viewer.analyses.list[0].layers;
      return {
        result,
        flights: visible.length,
        palette,
        labels: layer.legend.entries.map(({ label }) => label),
      };
    });
    check(
      'all four layers are there',
      shown.result.error === null && shown.labels.length === 2,
      shown.labels,
    );

    const filtered = await page.evaluate(async () => {
      const { help, viewer } = window;
      const { store, current, analyses } = viewer;
      const { filter } = store.get();
      store.set({ filter: { ...filter, text: 'dlh' } });
      const { flights } = current;
      const { visible } = viewer.current;
      const heights = flights.column('altitude_max_m');
      const wanted = [];
      for (let i = 0; i < flights.length; i++)
        if (visible[i] && heights[i] > -1e9) wanted.push(flights.idOf(i));
      const { stale } = analyses.list[0];
      await help.show('demo.shapes');
      const table = await analyses.list[0].result.table('flights');
      const found = [...table.numbers('flight_id')];
      store.set({ filter });
      const sorted = (ids) => ids.sort((a, b) => a - b).join();
      const out = { stale, isSame: sorted(found) === sorted(wanted), flights: found.length };
      await help.show('demo.shapes');
      return out;
    });
    check(
      'an analysis gets exactly the flights that pass the filter',
      filtered.stale && filtered.isSame && filtered.flights > 100,
      filtered,
    );

    const point = await hoverAt(page, 10, 50);
    check('a point has a tooltip and can be clicked', point?.title === 'points' && point.clickable, point);
    const click = await page.evaluate('window.viewer.stage.map.getCanvas().style.cursor');
    check('the pointer shows that', click === 'pointer');
    await page.mouse.down();
    await page.mouse.up();
    await page.waitForTimeout(300);
    const state = () =>
      page.evaluate(() => {
        const { flights } = window.viewer.store.get().filter;
        const { visibleCount, flights: all } = window.viewer.current;
        const [{ stale }] = window.viewer.analyses.list;
        return { label: flights?.label, chosen: flights?.ids.length, visibleCount, all: all.length, stale };
      });
    const chosen = await state();
    check(
      'a click shows the flights of the point, and its result stays valid',
      chosen.chosen > 0 &&
        chosen.visibleCount === chosen.chosen &&
        chosen.chosen < chosen.all &&
        !chosen.stale,
      chosen,
    );
    await page.mouse.down();
    await page.mouse.up();
    await page.waitForTimeout(300);
    const again = await state();
    check('a second click shows all', again.visibleCount === again.all, again);

    const line = await hoverAt(page, 9.5, 50.5 + 0.0033);
    check('a line has a tooltip', line?.title === 'lines', line);
    const area = await hoverAt(page, 9.5, 49.7);
    check(
      'an area too, without the graphics card',
      area?.title === 'areas' && area.rows[0].text === 'home',
      area,
    );
    const away = await hoverAt(page, 9.5, 49.3);
    check('nothing beside them', away === null);
    await page.evaluate(() => window.help.look({ longitude: 180, latitude: 50, zoom: 5 }));
    const far = [await hoverAt(page, 179, 50), await hoverAt(page, 182, 50)];
    check(
      'an area goes on beyond the 180th meridian',
      far.every((hover) => hover?.rows[0].text === 'far'),
    );
    await closeChecked(page);
  },

  /** What a result costs, and when it goes away. */
  async life() {
    const page = await open();
    const result = await page.evaluate(async () => {
      const { help, viewer } = window;
      const { analyses, store } = viewer;
      const out = { shown: await help.show('demo.cells', { level: 13 }), hidden: !store.get().showTracks };
      const gl = WebGL2RenderingContext.prototype;
      const { bufferData, bufferSubData } = gl;
      let uploads = 0;
      gl.bufferData = function (...values) {
        if (values[1]?.byteLength > 1000) uploads += 1;
        return bufferData.apply(this, values);
      };
      gl.bufferSubData = function (...values) {
        if (values[2]?.byteLength > 1000) uploads += 1;
        return bufferSubData.apply(this, values);
      };
      for (let i = 0; i < 10; i++) {
        analyses.setLayer('demo.cells', 'cells-hexagons', { opacity: i / 10, visible: i % 2 === 0 });
        await window.page.frames(1);
      }
      analyses.setLayer('demo.cells', 'cells-hexagons', { opacity: 0.8, visible: true });
      await window.page.frames(2);
      out.uploads = uploads;
      viewer.playback.play();
      await help.pause(500);
      out.playing = analyses.list.map(({ stale, result }) => [stale, result !== null]);
      viewer.playback.stop();
      return out;
    });
    check(
      'a result is shown and hides the tracks',
      result.shown.error === null && result.hidden,
      result.shown,
    );
    check('opacity and visibility need no new buffers', result.uploads === 0, result.uploads);
    check('the result stays during playback', String(result.playing) === 'false,true', result.playing);

    const views = await page.evaluate(
      async ([id, other]) => {
        const { help, viewer } = window;
        const { saved } = window.page;
        const layers = () => viewer.stage.overlay._deck.layerManager.getLayers().map((layer) => layer.id);
        const text = JSON.stringify(saved.sessionOf(viewer.store.get()));
        await viewer.openDataset(other);
        await window.page.loaded();
        const { analyses, showTracks } = viewer.store.get();
        const there = { layers: layers(), analyses, showTracks };
        await viewer.openDataset(id, saved.readSession(JSON.parse(text)));
        while (viewer.analyses.list.some(({ job }) => job)) await help.pause(20);
        const back = viewer.analyses.list.map(({ analysis, stale }) => `${analysis} ${stale}`);
        const { showTracks: tracks } = viewer.store.get();
        await help.closeAll();
        return { there, back, tracks, closed: layers(), showTracks: viewer.store.get().showTracks };
      },
      [basename(DATASET), basename(OTHER)],
    );
    check(
      'nothing of it is in another dataset',
      views.there.analyses.length === 0 &&
        views.there.showTracks &&
        !views.there.layers.some((id) => id.startsWith('result:')),
      views.there,
    );
    check(
      'a saved view brings it back',
      String(views.back) === 'demo.cells false' && !views.tracks,
      views.back,
    );
    check(
      'closing it leaves no layer and shows the tracks',
      views.showTracks && !views.closed.some((id) => id.startsWith('result:')),
      views.closed,
    );

    const lost = await page.evaluate(async () => {
      const { help, viewer } = window;
      await help.show('demo.grid', { level: 14, half: 100 });
      viewer.store.set({ showTracks: false });
      await help.look({ longitude: 10, latitude: 50, zoom: 9 });
      const before = await help.colorAt(10, 50);
      const { map } = viewer.stage;
      map.getCanvas().getContext('webgl2').getExtension('WEBGL_lose_context').loseContext();
      while (viewer.stage.map === map || !viewer.stage.map.loaded()) await help.pause(50);
      await window.page.loaded();
      await window.page.frames(10);
      return { before, after: await help.colorAt(10, 50) };
    });
    check('it comes back after the graphics card was lost', String(lost.before) === String(lost.after), lost);
    await closeChecked(page);
  },

  /** Modules that cannot be loaded. */
  async modules() {
    const page = await open();
    const found = await page.evaluate(async () => {
      await window.viewer.plugins.loadPanels();
      return {
        problems: window.help.problems(),
        panels: window.viewer.plugins.panels.map(({ plugin }) => plugin),
      };
    });
    const expected = {
      syntax: ['Unexpected token', 3],
      crash: ['Cannot read properties of undefined', 2],
      future: ['version 2 of the plugin interface', null],
      nothing: ['must have a default export', null],
      import: ['not-shared', null],
      name: ["does not provide an export named 'nothing'", 1],
      forever: ['did not finish loading in 15 seconds', null],
    };
    for (const [plugin, [text, line]] of Object.entries(expected)) {
      const own = found.problems.filter((problem) => problem.plugin === plugin);
      check(plugin, own.length === 1 && own[0].message.includes(text) && own[0].line === line, own);
    }
    check('the others are there', found.panels.includes('demo') && found.panels.includes('twin'));
    await closeChecked(page);
  },

  async panels() {
    const page = await open();
    /** Opens a panel for a moment and returns the text in it and what was reported. */
    const visit = (panel, code = '', ms = 150) =>
      page.evaluate(
        async ([panel, code, ms]) => {
          const { help } = window;
          const { element, close } = help.mount('demo', panel);
          window.element = element;
          await help.pause(ms);
          const text = element.textContent;
          const value = code && (await new Function(`return ${code}`)());
          await help.pause(50);
          close();
          return { text, value, problems: help.problems() };
        },
        [panel, code, ms],
      );
    const reports = ({ problems }, text, file = 'web/index.js') =>
      problems.length === 1 && problems[0].message.endsWith(text) && problems[0].file === file;

    // Until the module has loaded.
    await visit('hello', '', 1000);
    const hello = await visit('hello');
    const ended = await page.evaluate('window.helloEnded');
    check('a panel opens and closes', hello.text.startsWith('version 1') && ended === 2, hello);
    const mistake = await visit('mountMistake');
    check('a mistake in mount', mistake.text === '' && reports(mistake, 'mistake in mount'), mistake);
    const never = await visit('never');
    check('a promise that never ends', never.text === 'waiting' && never.problems.length === 0, never);
    await visit('late', '', 50);
    await page.waitForTimeout(500);
    check('a panel that closes while it loads ends all the same', await page.evaluate('window.lateEnded'));
    const button = await visit('button', 'window.element.firstChild.firstChild.click()');
    check('a mistake in a button', reports(button, 'mistake in a button'), button);
    const promise = await visit('promise');
    check('a mistake in a promise', reports(promise, 'mistake in a promise'), promise);
    const run = await visit('run', '', 1500);
    check('a panel can run an analysis', run.text === '100 rows', run);

    const calls = await visit('forgets', 'window.viewer.store.set({ theme: "dark" })');
    const forgotten = await page.evaluate(async () => {
      const { help, viewer } = window;
      const during = window.calls;
      viewer.store.set({ theme: 'light', altitude: [0, 1000] });
      viewer.store.set({ altitude: [null, null] });
      await help.pause(200);
      return { during, after: window.calls - during };
    });
    check(
      'forgotten subscriptions end with the panel',
      calls.problems.length === 0 && forgotten.during > 0 && forgotten.after === 0,
      forgotten,
    );

    const twins = await page.evaluate(async () => {
      const { help } = window;
      await help.look({ longitude: 10, latitude: 50.2, zoom: 8 });
      const panels = [help.mount('demo', 'layer'), help.mount('twin', 'layer')];
      await help.pause(800);
      const both = [await help.colorAt(9.5, 50.2), await help.colorAt(10.5, 50.2)];
      panels[0].close();
      await window.page.frames(3);
      const one = [await help.colorAt(9.5, 50.2), await help.colorAt(10.5, 50.2)];
      panels[1].close();
      await window.page.frames(3);
      return { both, one, problems: help.problems() };
    });
    check(
      'two plugins may give their layers the same name',
      String(twins.both) === '0,255,0,0,0,255' &&
        String(twins.one[0]) !== '0,255,0' &&
        twins.one[1][2] === 255,
      twins,
    );
    const layer = await visit('layerMistake', '', 500);
    check('a layer of a panel that fails', reports(layer, 'mistake in draw'), layer);

    const tracks = await page.evaluate(async () => {
      const { help, viewer } = window;
      const before = await help.pixels();
      const { close } = help.mount('demo', 'tracks');
      await help.pause(500);
      const during = await help.pixels();
      close();
      // The opacity of the tracks follows their number slowly.
      await help.pause(1500);
      const after = await help.pixels();
      const pink = ({ data }) => {
        let sum = 0;
        for (let i = 0; i < data.length; i += 4)
          sum += data[i] - data[i + 1] > 60 && data[i + 2] - data[i + 1] > 60;
        return sum / (data.length / 4);
      };
      const same = after.data.every((value, i) => Math.abs(value - before.data[i]) <= 2);
      return { before: pink(before), during: pink(during), same, visible: viewer.current.visibleCount };
    });
    check(
      'colours for the tracks, until the panel closes',
      tracks.during > tracks.before + 0.05 && tracks.same,
      tracks,
    );

    const file = join(plugins, 'demo/web/parts/hello.js');
    const text = readFileSync(file, 'utf8');
    await page.evaluate(() => (window.open = window.help.mount('demo', 'hello')));
    await page.waitForTimeout(200);
    writeFileSync(file, text.replace('version 1', 'version 2'));
    await page.waitForFunction(() => window.open.element.textContent.startsWith('version 2'), null, {
      timeout: 10_000,
    });
    check('a new version takes the place of the old one', (await page.evaluate('window.helloEnded')) === 3);
    writeFileSync(file, text);
    await closeChecked(page);
  },

  /** Layers that a plugin draws for a result. */
  async layers() {
    const page = await open();
    await page.evaluate(() => window.help.look({ longitude: 9.5, latitude: 50, zoom: 8 }));
    const plain = await page.evaluate('window.help.colorAt(9, 50)');
    const draw = (layer) =>
      page.evaluate(async (layer) => {
        const { help } = window;
        const shown = await help.show('demo.custom', { layer });
        // As long as the check for layers that draw nothing takes.
        await help.pause(1800);
        const [{ layers }] = window.viewer.analyses.list;
        // luma.gl would like to show shaders to everybody.
        const isCovered = document.elementFromPoint(500, 350).tagName !== 'CANVAS';
        return {
          isCovered,
          error: layers[0].error,
          color: await help.colorAt(9, 50),
          problems: help.problems(),
          shown,
        };
      }, layer);
    await draw('dots');
    for (const name of ['dots', 'two']) {
      const { color, problems } = await draw(name);
      check(`${name}: is on the map`, color[0] === 255 && problems.length === 0, { color, problems });
    }
    for (const [name, text, isGone] of [
      ['drawMistake', 'mistake in draw', true],
      ['updateMistake', 'mistake in updateState', true],
      ['functionMistake', 'mistake in the function', true],
      ['accessorMistake', 'mistake in an accessor', true],
      ['shaderMistake', "'nonsense' : no matching overloaded function found", true],
      ['unknown', 'web/index.js has no layer "unknown"', true],
      ['noInstances', 'draws nothing: it has 0 instances', false],
      ['noModel', 'draws nothing: it has no model', false],
    ]) {
      const { isCovered, error, color, problems } = await draw(name);
      check(
        `${name}: is reported, and the map goes on`,
        !isCovered &&
          problems.length === 1 &&
          problems[0].message.startsWith(`Layer "${name}"`) &&
          problems[0].message.includes(text) &&
          (error !== null) === isGone &&
          String(color) === String(plain),
        { problems, error },
      );
    }
    await draw('click');
    const hover = async () => {
      await hoverAt(page, 9, 50);
      await page.mouse.down();
      await page.mouse.up();
      await page.waitForTimeout(300);
    };
    await hover();
    const clicked = await page.evaluate('[window.hovered, window.clicked]');
    check('a layer hears about hover and click', String(clicked) === '0,0', clicked);
    await hoverAt(page, 9.5, 49.3);
    check('and that the pointer has left', (await page.evaluate('window.hovered')) === -1);
    await draw('clickMistake');
    await hover();
    const mistake = await page.evaluate('window.help.problems()');
    check(
      'a mistake in onClick',
      mistake.length === 1 && mistake[0].message === 'mistake in onClick',
      mistake,
    );
    await closeChecked(page);
  },
};

try {
  for (const [name, run] of Object.entries(parts)) {
    if (only && name !== only) continue;
    console.log(`-- ${name}`);
    await run();
  }
} finally {
  await browser.close();
  await vite.close();
  server.removeAllListeners('exit');
  server.kill('SIGINT');
  await new Promise((resolve) => server.on('exit', resolve));
  rmSync(folder, { recursive: true });
}
console.log(failures === 0 ? 'All checks passed.' : `${failures} checks failed.`);
process.exit(failures === 0 ? 0 : 1);
