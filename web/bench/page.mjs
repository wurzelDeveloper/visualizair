/**
 * Measures the finished page as a user gets it: served by `visualizair serve`, all panels open, 1920x1080.
 *
 *   npm run build
 *   visualizair serve FOLDER... --no-open        (prints the address with the token)
 *   node web/bench/page.mjs ADDRESS DATASET [--gpu intel|nvidia] [--runs 3] [--scenes still,pan,...]
 *        [--density KM] [--plain] [--state JSON-or-FILE] [--shot FOLDER]
 *
 * Frame rates count finished frames: after each one a pixel is read back, which waits for the graphics card. So they are
 * lower than what the browser reaches when it works on two frames at once, never higher. Each run is a new browser.
 * Before each scene the map draws for two seconds, because the graphics card of an idle laptop needs that long to reach
 * its speed; "wake" is the first second of a movement without it. In "pan" and "wake" the page may draw with fewer pixels
 * while it is slow, as for a user; the smallest share it used is printed. --plain leaves out the selected flight and with
 * it the details panel. --density opens a density map with cells of about that width first, which hides the tracks.
 * --state sets a part of the state first, for example '{"recurring": {"days": null, "from": 21600, "to": 32400, "zone": "UTC"}}',
 * or the name of a file with it: Windows PowerShell 5.1 would take the quotation marks away.
 * --shot saves one picture per scene.
 *
 * Every run begins as at the first start: what the server remembers is neither read nor changed.
 */
import { readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { launch, median, quiet } from './browser.mjs';

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    gpu: { type: 'string', default: 'intel' },
    runs: { type: 'string', default: '3' },
    scenes: { type: 'string', default: 'still,wake,pan,play,window,filter,typing,3d-still,3d-pan,3d-play' },
    density: { type: 'string' },
    plain: { type: 'boolean', default: false },
    state: { type: 'string' },
    shot: { type: 'string' },
  },
});
const [address, dataset] = positionals;
if (!dataset) throw new Error('Needed: the address with the token, and the name of a dataset');
const scenes = values.scenes.split(',').filter(Boolean);

/** Runs before the page. It finds the viewer in the tree of React, so the page needs no door for this script. */
function instrument() {
  const times = {};
  const find = () => {
    const root = document.getElementById('root');
    const key = root && Object.keys(root).find((name) => name.startsWith('__reactContainer'));
    const open = key ? [root[key]] : [];
    while (open.length > 0) {
      const fiber = open.pop();
      const viewer = fiber.memoizedProps?.value?.viewer;
      if (viewer) return viewer;
      for (const next of [fiber.sibling, fiber.child, fiber.alternate?.child]) if (next) open.push(next);
      if (open.length > 10_000) return null;
    }
    return null;
  };
  const watch = () => {
    const viewer = find();
    if (!viewer) return requestAnimationFrame(watch);
    const { map } = viewer.stage;
    const gl = map.getCanvas().getContext('webgl2');
    const pixel = new Uint8Array(4);
    let fraction = 0;
    viewer.on('progress', (progress) => (fraction = progress.fraction));
    map.on('render', () => {
      gl.readPixels(9, 9, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      if (viewer.chunks.length === 0) return;
      times.first ??= performance.now();
      if (fraction === 1) times.complete ??= performance.now();
    });
    window.bench = { viewer, map, gl, times };
  };
  requestAnimationFrame(watch);
}

/** In the page: draws for some seconds, with `scene` changing something before each frame. */
async function measure({ scene, duration }) {
  const { viewer, map } = window.bench;
  const { store, playback, current } = viewer;
  const before = store.get();
  const { start, end } = current.detail;
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  const { camera } = before;
  const search = document.querySelector('input[type="search"], input[placeholder^="Callsign"]');
  const type = (text) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(search, text);
    search.dispatchEvent(new Event('input', { bubbles: true }));
  };
  let side = 1;
  const steps = {
    still: () => {},
    pan: () => {
      if (map.isMoving()) return;
      side = -side;
      const reach = 2 ** (6 - camera.zoom);
      map.easeTo({
        center: [camera.longitude + side * reach, camera.latitude + 0.3 * side * reach],
        zoom: camera.zoom + 0.5 * side,
        duration: 1000,
        essential: true,
      });
    },
    play: () => {},
    // The hand moves a window of a quarter of the period.
    window: (i) => {
      const length = (end - start) / 4;
      const from = start + (0.5 + 0.5 * Math.sin(i / 40)) * (end - start - length);
      store.set({ timeWindow: [from, from + length] });
    },
    // A new filter for every frame, much faster than anybody types.
    filter: (i) => type(['', '1', '1 a', '1', '', 'a', 'a 1', 'a'][i % 8]),
  };
  const step = steps[scene === 'wake' ? 'pan' : scene];
  if (scene === 'play') {
    const middle = start + (end - start) * 0.45;
    playback.speed = 600;
    playback.trail = 1800;
    store.set({ timeWindow: [middle, middle + 1800] });
    playback.play();
  }
  if (scene === 'wake') await new Promise((resolve) => setTimeout(resolve, 4000));
  else
    for (const begin = performance.now(); performance.now() - begin < 2000;) {
      map.triggerRepaint();
      await frame();
    }
  const times = [];
  let share = 1;
  const begin = performance.now();
  for (let i = 0; performance.now() - begin < duration; i++) {
    step(i);
    map.triggerRepaint();
    times.push(await frame());
    share = Math.min(share, map.getPixelRatio() / devicePixelRatio);
  }
  map.stop();
  if (scene === 'play') playback.stop();
  if (scene === 'filter') type('');
  store.set({ timeWindow: before.timeWindow, cursor: null, camera });
  await frame();
  const gaps = times.slice(1).map((time, i) => time - times[i]);
  gaps.sort((a, b) => a - b);
  return {
    fps: (1000 * gaps.length) / (times.at(-1) - times[0]),
    // What a stutter looks like: 95 of 100 frames are faster.
    slow: gaps[Math.floor(gaps.length * 0.95)],
    share,
  };
}

/** Real keys into the search field. The time from a key to the finished frame that shows its result. */
async function typing(page) {
  const field = page.getByPlaceholder(/^Callsign/);
  await field.click();
  await page.evaluate(() => {
    window.keys = [];
    let pressed = null;
    addEventListener('keydown', () => (pressed = performance.now()), true);
    const { viewer, map } = window.bench;
    let filtered = false;
    viewer.on('filtered', () => (filtered = true));
    map.on('render', () => {
      if (pressed === null || !filtered) return;
      window.keys.push(performance.now() - pressed);
      pressed = null;
      filtered = false;
    });
  });
  for (const key of 'dlh1dlh2ryr') {
    await page.keyboard.press(key);
    await page.waitForTimeout(150);
  }
  for (let i = 0; i < 11; i++) {
    await page.keyboard.press('Backspace');
    await page.waitForTimeout(150);
  }
  return page.evaluate(() => window.keys);
}

/** Runs before the page. Otherwise a run would go on with the filters of the one before. */
function forget() {
  const ask = window.fetch;
  window.fetch = (input, init) => {
    const { pathname } = new URL(input instanceof Request ? input.url : input, location.href);
    if (!/^\/api\/last(\/|$)/.test(pathname)) return ask(input, init);
    if (init?.method === 'PUT') return Promise.resolve(new Response(null, { status: 204 }));
    const nothing = pathname.endsWith('/state')
      ? null
      : { run: '', place: null, dataset: null, general: null };
    return Promise.resolve(Response.json(nothing));
  };
}

/** The camera and the switch to 3D move for a moment. */
const settle = (page) =>
  page.evaluate(async () => {
    const { map, viewer } = window.bench;
    await new Promise((resolve) => setTimeout(resolve, 900));
    while (map.isMoving() || viewer.tilt) await new Promise((resolve) => setTimeout(resolve, 50));
  });

const collected = {};
const note = (name, value, digits = 1) => (collected[name] ??= []).push(+value.toFixed(digits));

for (let run = 0; run < Number(values.runs); run++) {
  await quiet();
  const browser = await launch({ gpu: values.gpu, free: true });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, colorScheme: 'dark' });
  page.on('pageerror', (error) => console.log(error.stack));
  page.on('console', (message) => {
    if (['error', 'warning'].includes(message.type())) console.log(message.text().slice(0, 600));
  });
  await page.addInitScript(instrument);
  await page.addInitScript(forget);
  await page.goto(`${address}#${dataset}`);
  await page.waitForFunction(() => window.bench?.times.complete, null, { timeout: 60_000 });
  const about = await page.evaluate(() => {
    const { gl, times, viewer } = window.bench;
    const info = gl.getExtension('WEBGL_debug_renderer_info');
    const levels = Object.groupBy(viewer.chunks, ({ level }) => level);
    return {
      gpu: gl.getParameter(info.UNMASKED_RENDERER_WEBGL),
      times,
      dataset: viewer.current.detail.id,
      levels: Object.entries(levels).map(([level, chunks]) => {
        const points = chunks.reduce((sum, { length }) => sum + length, 0);
        return `${level}: ${chunks.length} chunks, ${(points / 1e6).toFixed(1)}M points`;
      }),
    };
  });
  if (about.dataset !== dataset) throw new Error(`The page opened ${about.dataset}`);
  if (run === 0) console.log(`${dataset}, ${about.levels.join('; ')}\n${about.gpu}`);
  note('address to first tracks [ms]', about.times.first, 0);
  note('address to everything [ms]', about.times.complete, 0);

  if (!values.plain) {
    // A long flight, so that its details are complete and its line crosses the map.
    await page.evaluate(() => {
      const { viewer } = window.bench;
      const { flights } = viewer.current;
      const distance = flights.column('distance_km');
      const longest = distance.reduce((best, km, i) => (km > distance[best] ? i : best), 0);
      viewer.store.set({ selection: [flights.idOf(longest)] });
    });
    await page.getByRole('group', { name: /Altitude and ground speed/ }).waitFor();
  }
  if (values.state) {
    const text = values.state.startsWith('{') ? values.state : readFileSync(values.state, 'utf8');
    await page.evaluate((state) => window.bench.viewer.store.set(state), JSON.parse(text));
  }
  if (values.density) {
    const cells = await page.evaluate(async (width) => {
      const { analyses } = window.bench.viewer;
      analyses.run('density.map', { width_km: width });
      while (!analyses.list[0]?.result) await new Promise((resolve) => setTimeout(resolve, 50));
      return analyses.list[0].result.info.tables[0].rows;
    }, Number(values.density));
    if (run === 0) console.log(`Density map with ${cells} cells`);
  }
  for (const name of scenes) {
    const mode = name.startsWith('3d-') ? '3D' : '2D';
    await page.getByRole('button', { name: mode, exact: true }).click();
    await settle(page);
    if (name === 'typing') {
      for (const ms of await typing(page)) note('typing, key to picture [ms]', ms);
      continue;
    }
    const scene = name.replace('3d-', '');
    const duration = scene === 'wake' ? 1000 : 3000;
    const { fps, slow, share } = await page.evaluate(measure, { scene, duration });
    note(`${name} [fps]`, fps);
    note(`${name}, slow frames [ms]`, slow);
    if (share < 1) note(`${name}, share of the resolution`, share, 2);
    if (values.shot && run === 0) await page.screenshot({ path: `${values.shot}/${dataset}-${name}.png` });
  }
  await browser.close();
}

for (const [name, numbers] of Object.entries(collected)) {
  const all = numbers.length <= 9 ? numbers.join(' ') : `${Math.min(...numbers)} to ${Math.max(...numbers)}`;
  console.log(`${name.padEnd(36)} ${String(median(numbers)).padStart(7)}   (${all})`);
}
