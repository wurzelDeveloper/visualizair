/**
 * Drives the viewer in a real browser and checks what unit tests cannot see: pixels, frames, graphics memory.
 *
 *   visualizair serve FOLDER --port 8771 --no-open     (prints the token)
 *   VISUALIZAIR_SERVER=http://127.0.0.1:8771 VISUALIZAIR_TOKEN=... node web/sdk/dev/check.mjs [--only PART] DAY MONTH DENSE
 *
 * DAY: a dataset that fits the budget at every point. MONTH: any other one. DENSE: a day with more points than fit.
 */
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { launch } from '../../bench/browser.mjs';

const words = process.argv.slice(2);
const only = words[0] === '--only' ? words.splice(0, 2)[1] : null;
const [DAY, MONTH, DENSE] = words;
let failures = 0;

function check(name, passed, info = '') {
  if (!passed) failures += 1;
  console.log(
    `${passed ? 'ok    ' : 'FAILED'} ${name}${info === '' ? '' : `: ${typeof info === 'string' ? info : JSON.stringify(info)}`}`,
  );
}

/** Runs before the page: keeps account of the graphics memory and of the frames that were really drawn. */
function instrument() {
  const memory = { buffers: 0, bytes: 0, textures: 0 };
  const sizes = new WeakMap();
  // Weak, because a buffer keeps its graphics context alive, and that the whole viewer.
  const bound = new Map();
  const gl = WebGL2RenderingContext.prototype;
  const wrap = (name, after) => {
    const original = gl[name];
    gl[name] = function (...parameters) {
      const result = original.apply(this, parameters);
      after(result, parameters);
      return result;
    };
  };
  wrap('createBuffer', (buffer) => {
    memory.buffers += 1;
    sizes.set(buffer, 0);
  });
  wrap('bindBuffer', (_, [target, buffer]) => bound.set(target, buffer && new WeakRef(buffer)));
  wrap('bufferData', (_, [target, data]) => {
    const buffer = bound.get(target)?.deref();
    if (!buffer) return;
    const size = typeof data === 'number' ? data : (data?.byteLength ?? 0);
    memory.bytes += size - (sizes.get(buffer) ?? 0);
    sizes.set(buffer, size);
  });
  wrap('deleteBuffer', (_, [buffer]) => {
    if (!buffer || !sizes.has(buffer)) return;
    memory.buffers -= 1;
    memory.bytes -= sizes.get(buffer);
    sizes.delete(buffer);
  });
  wrap('createTexture', () => (memory.textures += 1));
  wrap('deleteTexture', (_, [texture]) => (memory.textures -= texture ? 1 : 0));
  let draws = 0;
  wrap('drawArraysInstanced', () => (draws += 1));
  wrap('drawElements', () => (draws += 1));
  window.gpu = { memory, draws: () => draws };
}

const vite = await createServer({
  configFile: fileURLToPath(new URL('vite.config.ts', import.meta.url)),
  logLevel: 'silent',
  // Somebody may be working on the files meanwhile.
  server: { hmr: false, watch: null },
});
await vite.listen();
const address = vite.resolvedUrls.local[0];
const browser = await launch();

async function open(dataset, { width = 1920, height = 1080, scale = 1 } = {}) {
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: scale });
  const page = await context.newPage();
  page.problems = [];
  page.on('console', (message) => {
    if (['error', 'warning'].includes(message.type())) page.problems.push(message.text());
  });
  page.on('pageerror', (error) => page.problems.push(String(error.stack)));
  await page.addInitScript(instrument);
  await page.goto(address + (dataset ? `?dataset=${dataset}` : ''));
  await page.waitForSelector('html[data-ready]', { state: 'attached', timeout: 20_000 }).catch((error) => {
    throw new Error(`The page did not start: ${page.problems.join('; ')}`, { cause: error });
  });
  await page.evaluate(() => {
    const map = () => window.page.viewer.stage.map;
    window.renders = 0;
    map().on('render', () => (window.renders += 1));
    window.pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    window.lastMap = map;
  });
  return page;
}

async function closeChecked(page, name) {
  const errors = await page.evaluate('window.page.errors');
  check(
    `${name}: no errors`,
    page.problems.length + errors.length === 0,
    [...page.problems, ...errors].slice(0, 5),
  );
  await page.context().close();
}

const parts = {
  /** While chunks arrive and are replaced, the picture only becomes fuller. */
  async loading() {
    for (const dataset of [DAY, DENSE, MONTH]) {
      const page = await open(null);
      const result = await page.evaluate(async (id) => {
        const { viewer } = window.page;
        const map = window.lastMap();
        const canvas = new OffscreenCanvas(384, 216);
        const picture = canvas.getContext('2d', { willReadFrequently: true });
        const frames = [];
        // Chunks that have been on the map at some time, and those that are missing again later.
        const seen = new Set();
        const vanished = new Set();
        let complete = -1;
        map.on('render', () => {
          const now = new Set(viewer.chunks.map((chunk) => chunk.key));
          for (const key of seen) if (!now.has(key)) vanished.add(key);
          for (const key of now) seen.add(key);
          if (complete < 0 && seen.size === viewer.current?.detail.chunks.length) complete = frames.length;
          picture.drawImage(map.getCanvas(), 0, 0, 384, 216);
          frames.push(picture.getImageData(0, 0, 384, 216).data);
        });
        const begin = performance.now();
        await viewer.openDataset(id);
        const tableMs = performance.now() - begin;
        while (!(window.page.progress()?.loaded['30s'] > 0)) await window.pause(5);
        const firstMs = performance.now() - begin;
        await window.page.loaded();
        const loadMs = performance.now() - begin;
        await window.pause(300);
        // How much of the final picture is there? A pixel counts if it is as in the end or nearly so. This finds only
        // big gaps: one chunk of many that is missing changes about 1 % of the pixels, so `vanished` counts those.
        const end = frames.at(-1);
        const share = frames.map((frame) => {
          let same = 0;
          for (let i = 0; i < end.length; i += 4) {
            const difference =
              Math.abs(frame[i] - end[i]) +
              Math.abs(frame[i + 1] - end[i + 1]) +
              Math.abs(frame[i + 2] - end[i + 2]);
            if (difference < 60) same += 1;
          }
          return same / (end.length / 4);
        });
        // Before every chunk has been there once, pictures come nearer to the end and go away from it by chance.
        let worstDrop = 0;
        for (let i = complete + 1; i < share.length; i++)
          worstDrop = Math.max(worstDrop, share[i - 1] - share[i]);
        return {
          tableMs: Math.round(tableMs),
          firstMs: Math.round(firstMs),
          loadMs: Math.round(loadMs),
          frames: frames.length,
          measured: frames.length - complete,
          vanished: vanished.size,
          worstDrop: +worstDrop.toFixed(4),
          progress: window.page.progress(),
          requests: window.page.requests.length,
        };
      }, dataset);
      check(
        `${dataset}: loads completely`,
        result.progress.fraction === 1 && result.progress.points <= 10e6,
        result,
      );
      const { worstDrop, vanished, measured } = result;
      check(
        `${dataset}: no flicker while chunks are replaced`,
        worstDrop < 0.02 && vanished === 0 && measured >= 5,
        { worstDrop, vanished, measured },
      );
      await closeChecked(page, `${dataset} loading`);
    }
  },

  async idle() {
    const page = await open(DAY);
    const result = await page.evaluate(async () => {
      await window.page.loaded();
      await window.pause(500);
      const before = [window.renders, window.gpu.draws()];
      await window.pause(3000);
      return [window.renders - before[0], window.gpu.draws() - before[1]];
    });
    check(
      'an idle page draws nothing (frames, draw calls)',
      result.every((n) => n === 0),
      result,
    );
    await closeChecked(page, 'idle');
  },

  async camera() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    await page.evaluate(() => {
      window.calls = 0;
      window.page.viewer.store.subscribe(['camera'], () => (window.calls += 1));
    });
    const state = () =>
      page.evaluate(() => {
        const map = window.lastMap();
        const { camera } = window.page.viewer.store.get();
        const same =
          Math.abs(map.getCenter().lng - camera.longitude) < 1e-9 &&
          Math.abs(map.getCenter().lat - camera.latitude) < 1e-9 &&
          map.getZoom() === camera.zoom &&
          map.getPitch() === camera.pitch;
        return { same, camera, calls: window.calls, renders: window.renders };
      });
    const start = await state();
    await page.mouse.move(900, 500);
    await page.mouse.down();
    await page.mouse.move(700, 420, { steps: 8 });
    await page.mouse.up();
    await page.mouse.wheel(0, -400);
    await page.waitForTimeout(1500);
    const moved = await state();
    check('the state follows the mouse', moved.same && moved.camera.zoom > start.camera.zoom, moved.camera);
    check('a flat map cannot be tilted', moved.camera.pitch === 0 && moved.camera.bearing === 0);
    await page.evaluate(() => (window.calls = 0));
    await page.evaluate(() => {
      const { store } = window.page.viewer;
      store.set({
        camera: { ...store.get().camera, longitude: 11.123456789, latitude: 50.987654321, zoom: 7.123 },
      });
    });
    await page.waitForTimeout(500);
    const jumped = await state();
    check('the map follows the state once', jumped.same && jumped.calls === 1, { calls: jumped.calls });
    check(
      'and does not change it',
      jumped.camera.zoom === 7.123 && Math.abs(jumped.camera.longitude - 11.123456789) < 1e-9,
    );
    await page.waitForTimeout(500);
    const later = await state();
    check('nothing goes on moving', later.calls === jumped.calls && later.renders === jumped.renders);
    await closeChecked(page, 'camera');
  },

  async tilt() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    const switchTo = async (mode) => {
      await page.evaluate((m) => {
        const { store } = window.page.viewer;
        store.set({ view: { ...store.get().view, mode: m } });
      }, mode);
      await page.waitForTimeout(1500);
      return page.evaluate(async () => {
        const { viewer } = window.page;
        const { renders } = window;
        await window.pause(500);
        return {
          pitch: viewer.store.get().camera.pitch,
          scale: viewer.altitudeScale,
          still: window.renders === renders,
        };
      });
    };
    const flat = await page.screenshot();
    const deep = await switchTo('3d');
    check(
      '3D tilts the map and raises the tracks',
      deep.pitch === 50 && deep.scale === 10 && deep.still,
      deep,
    );
    await page.mouse.move(900, 500);
    await page.mouse.down({ button: 'right' });
    await page.mouse.move(1000, 460, { steps: 5 });
    await page.mouse.up({ button: 'right' });
    await page.waitForTimeout(300);
    const turned = await page.evaluate('window.page.viewer.store.get().camera.bearing');
    check('and can be turned', Math.abs(turned) > 1, turned);
    const back = await switchTo('2d');
    check('2D is flat again', back.pitch === 0 && back.scale === 0 && back.still, back);
    await page.evaluate(
      'window.page.viewer.stage.jumpTo({longitude: 10, latitude: 50, zoom: 6, pitch: 0, bearing: 0}); window.page.viewer.fitDataset()',
    );
    await page.waitForTimeout(2500);
    check('and north is up', (await page.evaluate('window.page.viewer.store.get().camera.bearing')) === 0);
    check('there was a picture', flat.length > 100_000);
    await closeChecked(page, 'tilt');
  },

  async playback() {
    for (const [name, dataset, budget] of [
      ['raw', DAY, 10e6],
      ['30s', DAY, 2e6],
      ['dense', DENSE, 10e6],
    ]) {
      const page = await open(dataset);
      const result = await page.evaluate(
        async ([points, expected]) => {
          const { viewer, requests } = window.page;
          viewer.budget = points;
          await window.page.loaded();
          const { start } = viewer.current.detail;
          viewer.store.set({ timeWindow: [start + 9 * 3600, start + 10 * 3600] });
          viewer.playback.trail = 1800;
          viewer.playback.speed = 60;
          await window.pause(400);
          await window.page.loaded();
          const level = viewer.chunks.find((chunk) => chunk.key.endsWith('/09')).level;
          let stateChanges = 0;
          const stopCounting = viewer.store.subscribe(null, () => (stateChanges += 1));
          const cursors = [];
          viewer.playback.onTick((cursor) => cursors.push(cursor));
          const times = [];
          window.lastMap().on('render', () => times.push(performance.now()));
          viewer.playback.play();
          await window.pause(4000);
          viewer.playback.pause();
          stopCounting();
          const steps = times
            .slice(1)
            .map((time, i) => time - times[i])
            .sort((a, b) => a - b);
          const ticks = cursors.slice(1).map((cursor, i) => cursor - cursors[i]);
          // Then fast: how much is loaded on the way?
          const before = requests.length;
          viewer.playback.speed = 600;
          viewer.playback.play();
          await window.pause(6000);
          viewer.playback.stop();
          return {
            level,
            expected,
            fps: Math.round(1000 / steps[Math.floor(steps.length / 2)]),
            p95: Math.round(steps[Math.floor(steps.length * 0.95)]),
            longest: Math.round(steps.at(-1)),
            backwards: ticks.filter((tick) => tick < 0).length,
            stateChanges,
            requestsInAnHour: requests.length - before,
            window: viewer.store.get().timeWindow.map((time) => (time - start) / 3600),
            cursor: viewer.store.get().cursor,
          };
        },
        [budget, name],
      );
      const levelFits = name === 'dense' || result.level === name;
      check(`playback ${name}: level, 40 frames per second or more`, levelFits && result.fps >= 40, result);
      check(
        `playback ${name}: runs forwards, state follows seldom`,
        result.backwards === 0 && result.stateChanges <= 20,
      );
      check(
        `playback ${name}: stop brings the window back`,
        result.cursor === null && Math.abs(result.window[0] - 9) < 1e-6,
      );
      await closeChecked(page, `playback ${name}`);
    }
  },

  async picking() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    // Points of random flights; the flight that is found has to pass within the radius of the pointer.
    const result = await page.evaluate(async () => {
      const { viewer } = window.page;
      const map = window.lastMap();
      const { flights, detail } = viewer.current;
      viewer.store.set({ camera: { longitude: 10.2, latitude: 50.4, zoom: 8.5, pitch: 0, bearing: 0 } });
      await window.page.frames(3);
      const [width, height] = viewer.stage.size;
      const tried = [];
      let seed = 7;
      const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
      const lineDistance = (point, chunk) => {
        let nearest = Infinity;
        for (let i = 0; i < chunk.length; i++) {
          const q = map.project([chunk.position[2 * i], chunk.position[2 * i + 1]]);
          nearest = Math.min(nearest, Math.hypot(q.x - point.x, q.y - point.y));
          if (i === 0 || chunk.meta[i] & 2) continue;
          const p = map.project([chunk.position[2 * i - 2], chunk.position[2 * i - 1]]);
          const [dx, dy] = [q.x - p.x, q.y - p.y];
          const t = Math.min(
            1,
            Math.max(0, ((point.x - p.x) * dx + (point.y - p.y) * dy) / (dx * dx + dy * dy || 1)),
          );
          nearest = Math.min(nearest, Math.hypot(p.x + t * dx - point.x, p.y + t * dy - point.y));
        }
        return nearest;
      };
      const flightAt = (x, y) => viewer.pointer.at(x, y)?.index ?? null;
      const fromServer = new Map();
      while (tried.length < 30) {
        const chunk = viewer.chunks[Math.floor(random() * viewer.chunks.length)];
        const row = Math.floor(random() * chunk.length);
        const point = map.project([chunk.position[2 * row], chunk.position[2 * row + 1]]);
        if (point.x < 10 || point.y < 10 || point.x > width - 10 || point.y > height - 10) continue;
        const begin = performance.now();
        const index = flightAt(point.x, point.y);
        const ms = performance.now() - begin;
        if (index === null) {
          tried.push({ distance: Infinity, ms });
          continue;
        }
        // Compared with the chunk of the server, not with what the viewer has in memory.
        const info = detail.chunks.find((entry) => index >= entry.firstFlight && index < entry.endFlight);
        if (!fromServer.has(info.key))
          fromServer.set(info.key, await viewer.api.chunk(detail.id, info.key, 'raw'));
        const all = fromServer.get(info.key);
        const first = all.meta.findIndex((meta) => meta >>> 2 === index);
        const last = all.meta.findLastIndex((meta) => meta >>> 2 === index);
        const rows = {
          length: last - first + 1,
          position: all.position.subarray(2 * first),
          meta: all.meta.subarray(first),
        };
        const raw = await viewer.detail(flights.idOf(index));
        tried.push({ distance: lineDistance(point, rows), ms, known: raw.length > 0 });
      }
      let empty = null;
      viewer.store.set({ camera: { longitude: 20, latitude: 35, zoom: 7, pitch: 0, bearing: 0 } });
      await window.page.frames(3);
      empty = flightAt(900, 500);
      const ms = tried.map((entry) => entry.ms).sort((a, b) => a - b);
      return {
        farthest: Math.max(...tried.map((entry) => entry.distance)),
        known: tried.every((entry) => entry.known),
        empty,
        medianMs: +ms[15].toFixed(1),
      };
    });
    check(
      'picking finds the flight that is there',
      result.farthest <= 7 && result.known && result.empty === null,
      result,
    );

    // With the mouse: hover and click.
    const spot = await page.evaluate(async () => {
      const { viewer } = window.page;
      const chunk = viewer.chunks[12];
      const row = Math.floor(chunk.length / 3);
      const [longitude, latitude] = chunk.position.subarray(2 * row, 2 * row + 2);
      viewer.store.set({ camera: { longitude, latitude, zoom: 11, pitch: 0, bearing: 0 } });
      window.hovers = [];
      viewer.on('hover', (hover) => window.hovers.push(hover));
      await window.page.frames(3);
      const { x, y } = window.lastMap().project([longitude, latitude]);
      return { x, y };
    });
    await page.mouse.move(spot.x - 30, spot.y);
    await page.mouse.move(spot.x, spot.y, { steps: 4 });
    // The slower a pick, the longer the pause after it, so on a busy computer the last place takes a while.
    // The browser gives the mouse whole pixels.
    const hover = await page.evaluate(async ({ x, y }) => {
      const begin = performance.now();
      const last = () => window.hovers.at(-1);
      const there = () => last() && Math.hypot(last().x - x, last().y - y) <= 1.5;
      while (!there() && performance.now() - begin < 2000) await window.pause(10);
      return { there: there(), index: last()?.index, ms: Math.round(performance.now() - begin) };
    }, spot);
    check('hover tells the flight and the place', hover.there && hover.index >= 0, hover);
    await page.mouse.click(spot.x, spot.y);
    await page.waitForTimeout(400);
    const selected = await page.evaluate(() => {
      const { viewer } = window.page;
      return {
        ids: viewer.store.get().selection,
        index: viewer.current.flights.indexOf(viewer.store.get().selection[0]),
      };
    });
    check('click selects one flight', selected.ids.length === 1 && selected.index >= 0);
    // Moving the mouse over the still map may draw a picture when another flight is found, but not all the time.
    const cost = await page.evaluate(() => (window.renders = 0));
    await page.mouse.move(spot.x + 200, spot.y + 150, { steps: 60 });
    await page.waitForTimeout(500);
    check('hovering draws only for new flights', (await page.evaluate('window.renders')) < 60, { cost });
    await page.mouse.move(5, 5);
    await page.evaluate(() => {
      window.page.viewer.store.set({
        camera: { longitude: 20, latitude: 35, zoom: 7, pitch: 0, bearing: 0 },
      });
    });
    await page.waitForTimeout(300);
    await page.mouse.click(700, 500);
    check(
      'a click beside all flights clears the selection',
      (await page.evaluate('window.page.viewer.store.get().selection.length')) === 0,
    );
    await closeChecked(page, 'picking');
  },

  async area() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    const corners = [
      [800, 400],
      [1100, 420],
      [1050, 700],
      [820, 650],
    ];
    const drawn = page.evaluate('window.page.viewer.drawPolygon()');
    await page.waitForTimeout(100);
    for (const [x, y] of corners.slice(0, 3)) {
      await page.mouse.move(x, y, { steps: 3 });
      await page.mouse.click(x, y);
      await page.waitForTimeout(350);
    }
    await page.keyboard.press('Backspace');
    await page.mouse.click(1050, 700);
    await page.waitForTimeout(350);
    await page.mouse.dblclick(820, 650);
    const polygon = await drawn;
    check('drawing gives the four corners', polygon?.length === 4, polygon?.length);
    const result = await page.evaluate(async (area) => {
      const { viewer } = window.page;
      const filtered = new Promise((resolve) => {
        const stop = viewer.on('filtered', (open) => {
          if (!open.areaIds) return;
          stop();
          resolve(open);
        });
      });
      const begin = performance.now();
      viewer.store.set({ filter: { ...viewer.store.get().filter, area: { polygon: area } } });
      const open = await filtered;
      const ms = Math.round(performance.now() - begin);
      const ids = await viewer.api.search(open.detail.id, { polygon: area });
      const right = ids.every((id) => open.visible[open.flights.indexOf(id)] === 1);
      const map = window.lastMap();
      const places = area
        .map((corner) => map.project(corner))
        .map(({ x, y }) => [Math.round(x), Math.round(y)]);
      return { count: open.visibleCount, asked: ids.length, right, ms, all: open.flights.length, places };
    }, polygon);
    check(
      'the corners are where the clicks were',
      result.places.every(([x, y], i) => Math.hypot(x - corners[i][0], y - corners[i][1]) <= 1),
      result.places,
    );
    check(
      'the area shows exactly the flights that the server found',
      result.count === result.asked && result.right && result.count > 100 && result.count < result.all,
      result,
    );
    const cancelled = page.evaluate('window.page.viewer.drawPolygon()');
    await page.waitForTimeout(100);
    await page.mouse.click(900, 500);
    await page.keyboard.press('Escape');
    check('Escape cancels', (await cancelled) === null);
    check(
      'drawing selects nothing',
      (await page.evaluate('window.page.viewer.store.get().selection.length')) === 0,
    );
    await closeChecked(page, 'area');
  },

  async memory() {
    const page = await open(DAY);
    const cdp = await page.context().newCDPSession(page);
    const used = async () => {
      await cdp.send('HeapProfiler.collectGarbage');
      const heap = await cdp.send('Runtime.getHeapUsage');
      const { jsEventListeners } = await cdp.send('Memory.getDOMCounters');
      const memory = await page.evaluate('({...window.gpu.memory})');
      return {
        gpuMB: Math.round(memory.bytes / 1e6),
        buffers: memory.buffers,
        textures: memory.textures,
        heapMB: Math.round(((heap.usedSize ?? 0) + (heap.backingStorageSize ?? 0)) / 1e6),
        listeners: jsEventListeners,
      };
    };
    await page.evaluate('window.page.loaded()');
    const history = [await used()];
    for (let i = 0; i < 10; i++) {
      for (const dataset of [MONTH, DAY]) {
        await page.evaluate(async (id) => {
          await window.page.viewer.openDataset(id);
          await window.pause(50);
          await window.page.loaded();
        }, dataset);
      }
      history.push(await used());
    }
    const [, second] = history;
    const last = history.at(-1);
    check(
      'ten changes of the dataset leave nothing on the graphics card',
      last.gpuMB <= second.gpuMB + 2 &&
        last.buffers <= second.buffers + 4 &&
        last.textures <= second.textures + 4,
      { first: history[0], second, last },
    );
    check(
      'and nothing in memory',
      last.heapMB <= second.heapMB * 1.15 && last.listeners <= second.listeners + 5,
    );

    await page.evaluate(async () => {
      window.page.viewer.destroy();
      window.page.viewer.destroy();
      const { length } = window.page.requests;
      const { renders } = window;
      await window.pause(1000);
      window.quiet = window.page.requests.length === length && window.renders === renders;
      window.empty = document.getElementById('map').childElementCount === 0;
    });
    const quiet = await page.evaluate('[window.quiet, window.empty]');
    check('destroy() ends requests and frames and empties the element', quiet.every(Boolean), quiet);
    const gone = await used();
    check('destroy() gives the memory back', gone.heapMB < 60, gone);
    const cycles = [];
    for (let i = 0; i < 5; i++) {
      await page.evaluate(async (id) => {
        window.page.viewer = await window.page.create();
        await window.page.viewer.openDataset(id);
        await window.pause(300);
        window.page.viewer.destroy();
      }, DAY);
      cycles.push(await used());
    }
    check(
      'viewers that come and go leave no listeners and no memory',
      cycles.at(-1).listeners <= cycles[0].listeners + 3 && cycles.at(-1).heapMB <= cycles[0].heapMB + 15,
      cycles,
    );
    await closeChecked(page, 'memory');
  },

  async card() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    const lose = () =>
      page.evaluate(async () => {
        const canvas = window.lastMap().getCanvas();
        canvas.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext();
        await window.pause(2000);
        const now = window.page.viewer.stage?.map.getCanvas();
        return { again: now !== undefined && now !== canvas, errors: window.page.errors };
      });
    const before = await page.screenshot();
    const first = await lose();
    const after = await page.screenshot();
    check(
      'the map comes back after the graphics card was lost',
      first.again && first.errors.length === 0,
      first,
    );
    check(
      'and looks the same',
      before.equals(after) || Math.abs(before.length - after.length) < before.length * 0.01,
    );
    const second = await lose();
    check('the second time the user is told', !second.again && second.errors.length === 1, second.errors);
    await page.context().close();
  },

  /** What the page around the map asks for: go to a flight beside a panel, picture, saved views. */
  async around() {
    const page = await open(DAY);
    await page.evaluate('window.page.loaded()');
    const flown = await page.evaluate(async () => {
      const { viewer } = window.page;
      const { flights } = viewer.current;
      const map = window.lastMap();
      const sides = ['west', 'south', 'east', 'north'];
      const width = (i) => flights.value('east', i) - flights.value('west', i);
      const index = Array.from({ length: flights.length }, (_, i) => i).find((i) => width(i) > 3);
      const [west, south, east, north] = sides.map((side) => flights.value(side, index));
      const go = async (insets) => {
        viewer.insets = insets;
        viewer.flyToFlight(flights.idOf(index));
        await window.pause(2600);
        const a = map.project([west, north]);
        const b = map.project([east, south]);
        const { longitude } = viewer.store.get().camera;
        const middle = map.project([longitude, viewer.store.get().camera.latitude]);
        return { left: a.x, top: a.y, right: b.x, bottom: b.y, middle: middle.x };
      };
      return {
        whole: await go({ top: 0, right: 0, bottom: 0, left: 0 }),
        beside: await go({ top: 0, right: 700, bottom: 0, left: 0 }),
      };
    });
    const centre = ({ left, right }) => (left + right) / 2;
    check('goes to a flight, in the middle', Math.abs(centre(flown.whole) - 960) < 2, flown.whole);
    check(
      'and beside a panel',
      Math.abs(centre(flown.beside) - 610) < 2 && flown.beside.left > 0 && flown.beside.right < 1220,
      flown.beside,
    );
    check('the camera of the state stays the middle of the map', Math.abs(flown.beside.middle - 960) < 1);

    const picture = await page.evaluate(async () => {
      const blob = await window.page.viewer.screenshot();
      const image = await createImageBitmap(blob);
      const canvas = new OffscreenCanvas(image.width, image.height);
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0);
      const colors = new Set(
        new Uint32Array(context.getImageData(0, 0, image.width, image.height).data.buffer),
      );
      return { type: blob.type, width: image.width, height: image.height, colors: colors.size };
    });
    check(
      'the screenshot shows the map',
      picture.type === 'image/png' && picture.width === 3840 && picture.colors > 100,
      picture,
    );

    const saved = await page.evaluate(async () => {
      const { viewer, saved } = window.page;
      const { api } = viewer;
      const { id, start } = viewer.current.detail;
      const name = 'check of the SDK';
      viewer.store.set({
        timeWindow: [start + 3600, start + 7200],
        selection: [viewer.current.flights.idOf(5)],
        filter: { text: 'a', columns: {}, area: null, flights: null },
      });
      const before = structuredClone(viewer.store.get());
      await api.saveSession(id, name, saved.sessionOf(before));
      try {
        const listed = (await api.sessions(id)).some((view) => view.name === name);
        await viewer.openDataset(id);
        const reset = viewer.store.get().selection.length === 0;
        await viewer.openDataset(id, saved.readSession(await api.session(id, name)));
        await window.pause(300);
        const after = viewer.store.get();
        const changed = Object.keys(before).filter(
          (key) => key !== 'camera' && !saved.equal(before[key], after[key]),
        );
        const moved = Object.keys(before.camera).filter(
          (key) => Math.abs(before.camera[key] - after.camera[key]) > 1e-6,
        );
        return { listed, reset, different: [...changed, ...moved] };
      } finally {
        await api.deleteSession(id, name);
      }
    });
    check('a saved view comes back', saved.listed && saved.reset && saved.different.length === 0, saved);
    await closeChecked(page, 'around');
  },

  /** A screen with two device pixels per CSS pixel. */
  async fine() {
    const page = await open(DAY, { width: 1280, height: 800, scale: 2 });
    const result = await page.evaluate(async () => {
      await window.page.loaded();
      await window.pause(600);
      const map = window.lastMap();
      const ratios = new Set();
      const still = map.getPixelRatio();
      map.on('render', () => ratios.add(map.getPixelRatio()));
      map.easeTo({ zoom: map.getZoom() + 1, duration: 2500, easing: (t) => t });
      await window.pause(3500);
      const { renders } = window;
      await window.pause(700);
      return { still, moving: [...ratios], after: map.getPixelRatio(), quiet: window.renders === renders };
    });
    check(
      'a fine screen is sharp when still',
      result.still === 2 && result.after === 2 && result.quiet,
      result,
    );
    await closeChecked(page, 'fine');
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
}
console.log(failures === 0 ? 'All checks passed.' : `${failures} checks failed.`);
process.exit(failures === 0 ? 0 : 1);
