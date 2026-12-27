// Ceiling benchmark: purpose-built track renderer (raw WebGL2 or raw WebGPU), standalone or as a MapLibre
// custom layer. Frame meter, camera, scenarios and result layout follow ../bench/bench.js (deck.gl benchmark)
// so that numbers compare; deviations are listed in REPORT.md.
//
// URL parameters (all optional):
//   data=<name>           render file name without .arrow (see /datasets.json)          [synth_r2M_all_20s]
//   api=webgl2|webgpu                                                                    [webgl2]
//   variant=line|quad|linei   native 1 px strip | instanced quads | instanced native lines [line]
//   host=none|map         standalone canvas | MapLibre GL JS custom layer                [none]
//   scenarios=S1,S2,S3,S4,S5                                                             [S1..S5]
//   autorun=1             start measuring as soon as the data is drawn                   [0]
//   sync=1|0              1: gl.finish() + 1 px readPixels after every draw (WebGPU: onSubmittedWorkDone) [1]
//   dur=<s>, durS1=<s>    duration of S2..S4 and of S1                                   [10, 5]
//   aa=0|1                MSAA (canvas antialias / 4x)                                   [0]
//   alpha=<0..255>, w=<css px>   track opacity, width of the quad variant                [24, 2]
//   rep=<n>               replicate the data set n times, shifted (breaking-point search) [1]
//   stride=<n>            keep every n-th vertex of each flight plus its last vertex     [1]
//   cull=1                sort flights by start time at load and draw only the vertex range whose flights can
//                         overlap the time window (CPU range culling on top of the GPU filter) [0]
//   fmode=clip|discard    how the line variant drops filtered vertices                   [clip]
//   noraster=1            RASTERIZER_DISCARD: vertex processing only (nothing is drawn)  [0]
//   extras=0              skip overdraw counting and the projection precision check      [1]
//   pp=high-performance|low-power   WebGPU adapter preference (selects NVIDIA or Intel here) [high-performance]
//   target=offscreen      WebGPU only: render into a texture that is not presented         [canvas]
//   post=1, shots=inpage  POST results / in-page screenshots to the local server          [0, off]
//   tag=<text>            label copied into the result

import {GLTracks, glInfo} from './gl.js';
import {GPUTracks} from './gpu.js';

const Arrow = globalThis.Arrow;
const Q = new URLSearchParams(location.search);
const num = (k, d) => (Q.has(k) && Q.get(k) !== '' && isFinite(+Q.get(k)) ? +Q.get(k) : d);
const P = {
  data: Q.get('data') || 'synth_r2M_all_20s',
  api: Q.get('api') === 'webgpu' ? 'webgpu' : 'webgl2',
  variant: ['line', 'quad', 'linei'].includes(Q.get('variant')) ? Q.get('variant') : 'line',
  host: Q.get('host') === 'map' ? 'map' : 'none',
  scenarios: (Q.get('scenarios') || 'S1,S2,S3,S4,S5').split(',').map(s => s.trim()).filter(Boolean),
  autorun: Q.get('autorun') === '1',
  sync: Q.get('sync') !== '0',
  dur: num('dur', 10),
  durS1: num('durS1', 5),
  aa: Q.get('aa') === '1',
  alpha: num('alpha', 24),
  w: num('w', 2),
  rep: Math.max(1, Math.floor(num('rep', 1))),
  stride: Math.max(1, Math.floor(num('stride', 1))),
  cull: Q.get('cull') === '1',
  fmode: Q.get('fmode') === 'discard' ? 'discard' : 'clip',
  noraster: Q.get('noraster') === '1',
  extras: Q.get('extras') !== '0',
  post: Q.get('post') === '1',
  shots: Q.get('shots') || 'off',
  tag: Q.get('tag') || ''
};

// Camera: whole data box (lon 5.5..15.5, lat 47..55.5) in a 1080 css px high window, and a hub.
// The zoom is given for a 1080 px high canvas and is shifted by log2(height / 1080) so that a smaller or
// larger canvas shows the same ground area (needed for the fill-versus-vertex experiment).
const COUNTRY = {lon: 10.5, lat: 51.44, zoom: 5.6};
const HUB = {lon: 8.5706, lat: 50.0333, zoom: 10.5}; // Frankfurt
const DAY = 86400;
const WINDOW = 1800;
const ALL_CATS = [0, 1, 2, 3, 4];
const FULL = {range: [[-1, DAY + 1], [-1e7, 1e7]], cats: ALL_CATS};
const NOTHING = {range: [[-10, -5], [-1e7, 1e7]], cats: ALL_CATS};
const S4_ALT = [10000, 30000]; // ft
const S4_CATS = [1, 2]; // departures and arrivals
const BG = [13 / 255, 17 / 255, 23 / 255];

const $ = id => document.getElementById(id);
const now = () => performance.now();
const R = {
  params: P,
  url: location.href,
  started: new Date().toISOString(),
  versions: {arrow: '21.2.0', maplibre: null},
  env: {},
  load: {},
  memory: {},
  scenarios: {},
  checks: {},
  errors: []
};
window.__benchResults = R;
window.__benchDone = false;

function log(msg) {
  const s = `[${(now() / 1000).toFixed(2)}] ${msg}`;
  $('log').textContent += s + '\n';
  console.log(s);
}
function fail(e) {
  const m = String((e && e.stack) || e);
  R.errors.push(m);
  log('ERROR ' + m);
}
window.addEventListener('error', e => fail(e.error || e.message));
window.addEventListener('unhandledrejection', e => fail(e.reason));
const status = s => { $('status').textContent = s; $('label').textContent = labelText(s); };
function labelText(s) {
  const e = R.env;
  return `${P.data}${P.stride > 1 ? ' /' + P.stride : ''}${P.rep > 1 ? ' x' + P.rep : ''} | ${R.load.vertices ? (R.load.vertices / 1e6).toFixed(2) + 'M vertices' : ''} | ${P.api} ${P.variant}${P.variant === 'quad' ? ' ' + P.w + 'px' : ''}${P.cull ? ' cull' : ''} | host ${P.host} | ${s} | ${e.renderer || ''} | ${e.canvasPx || ''} dpr ${window.devicePixelRatio}`;
}

// ---------------------------------------------------------------- frame meter (as in bench.js)
const M = {depth: 0, w0: 0, work: 0, draws: 0, lost: false};
function workBegin() { if (M.depth++ === 0) M.w0 = now(); }
function workEnd() { if (--M.depth === 0) { M.work += now() - M.w0; M.draws++; } }

const sortNum = a => Float64Array.from(a).sort();
function pct(sorted, p) {
  if (!sorted.length) return null;
  const i = (sorted.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
}
const r2 = x => (x == null ? null : Math.round(x * 100) / 100);

function summarize(intervals, works, draws, elapsed) {
  const si = sortNum(intervals), sw = sortNum(works);
  const med = pct(si, 0.5), p95 = pct(si, 0.95);
  const wmed = pct(sw, 0.5), w95 = pct(sw, 0.95);
  return {
    frames: intervals.length,
    seconds: r2(elapsed / 1000),
    draws,
    fps_median: r2(1000 / med),
    fps_p5: r2(1000 / p95), // 5th-percentile fps = 95th-percentile frame interval
    fps_mean: r2(intervals.length / (elapsed / 1000)),
    interval_ms: {median: r2(med), p95: r2(p95), p99: r2(pct(si, 0.99)), max: r2(si[si.length - 1])},
    work_ms: {median: r2(wmed), p95: r2(w95), max: r2(sw[sw.length - 1])},
    fps_from_work_median: wmed > 0 ? r2(1000 / wmed) : null,
    fps_from_work_p5: w95 > 0 ? r2(1000 / w95) : null
  };
}

const raf = () => new Promise(r => requestAnimationFrame(r));
async function frames(n) { for (let i = 0; i < n; i++) await raf(); }
const sleep = ms => new Promise(r => setTimeout(r, ms));
function withTimeout(p, ms, what) {
  return Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error('timeout: ' + what)), ms))]);
}

// Runs perFrame(u) once per animation frame for durationMs, then H.frame() (which draws now, or asks the map to),
// and records every frame interval.
const mc = new MessageChannel();
let mcCb = null;
mc.port1.onmessage = () => { const f = mcCb; mcCb = null; if (f) f(performance.now()); };
// Next frame: requestAnimationFrame, except for an offscreen WebGPU target. Nothing is presented there, so the
// browser falls back to about 60 animation frames per second whatever the draw costs; the loop then runs as
// fast as "submit, wait for onSubmittedWorkDone" allows (a macrotask per frame).
function nextFrame(cb) {
  if (T && T.offscreen) { mcCb = cb; mc.port2.postMessage(0); } else requestAnimationFrame(cb);
}
function runTimed(durationMs, perFrame) {
  return new Promise(resolve => {
    const intervals = [], works = [];
    let t0, last, draws0;
    function tick(t) {
      if (M.lost) return resolve({error: 'context lost'});
      if (t0 === undefined) {
        t0 = t; last = t; M.work = 0; draws0 = M.draws;
      } else {
        intervals.push(t - last); works.push(M.work);
        last = t; M.work = 0;
      }
      const el = t - t0;
      if (el >= durationMs && intervals.length >= 2) return resolve(summarize(intervals, works, M.draws - draws0, el));
      perFrame(Math.min(1, el / durationMs), el);
      let p;
      try { p = H.frame(); } catch (e) { fail(e); return resolve({error: String(e)}); }
      if (p && p.then) p.then(() => nextFrame(tick), e => { fail(e); resolve({error: String(e)}); });
      else nextFrame(tick);
    }
    nextFrame(tick);
  });
}

// ---------------------------------------------------------------- data: Arrow -> typed arrays
const D = {};

function flatList(table, name) {
  const v = table.getChild(name);
  if (!v) throw new Error('missing column ' + name);
  if (v.data.length !== 1) throw new Error(`${name}: expected exactly one record batch, got ${v.data.length}`);
  return v.data[0];
}

async function loadData() {
  const L = R.load;
  status('fetching');
  let t = now();
  const resp = await fetch(`data/${P.data}.arrow`);
  if (!resp.ok) throw new Error(`fetch ${P.data}: HTTP ${resp.status}`);
  const ab = await resp.arrayBuffer();
  L.fetch_ms = r2(now() - t);
  L.file_bytes = ab.byteLength;

  status('parsing');
  t = now();
  const table = Arrow.tableFromIPC(ab);
  const pd = flatList(table, 'positions');
  let n = pd.length;
  let offsets = pd.valueOffsets.subarray(0, n + 1);
  let xyz = pd.children[0].children[0].values;
  let ts = flatList(table, 'timestamps').children[0].values;
  let alt = flatList(table, 'alt_ft').children[0].values;
  let cat = table.getChild('category').data[0].values.subarray(0, n);
  let nv = offsets[n] - offsets[0];
  if (offsets[0] !== 0) throw new Error('offsets do not start at 0');
  if (xyz.length < 3 * nv || ts.length < nv || alt.length < nv) throw new Error('buffer shorter than offsets');
  xyz = xyz.subarray(0, 3 * nv); ts = ts.subarray(0, nv); alt = alt.subarray(0, nv);
  L.parse_ms = r2(now() - t);
  L.zero_copy = xyz.buffer === ab && ts.buffer === ab && alt.buffer === ab;
  L.file_vertices = nv;

  status('building');
  t = now();
  if (P.stride > 1) {
    // every stride-th vertex of each flight, plus its last vertex
    const k = P.stride, off2 = new Int32Array(n + 1);
    let m = 0;
    for (let f = 0; f < n; f++) { const len = offsets[f + 1] - offsets[f]; off2[f] = m; m += Math.floor((len - 1) / k) + 1 + ((len - 1) % k ? 1 : 0); }
    off2[n] = m;
    const xyz2 = new Float32Array(3 * m), ts2 = new Float32Array(m), alt2 = new Float32Array(m);
    let j = 0;
    for (let f = 0; f < n; f++) {
      const a = offsets[f], b = offsets[f + 1];
      for (let i = a; i < b; i += k) { xyz2[3 * j] = xyz[3 * i]; xyz2[3 * j + 1] = xyz[3 * i + 1]; xyz2[3 * j + 2] = xyz[3 * i + 2]; ts2[j] = ts[i]; alt2[j] = alt[i]; j++; }
      if ((b - 1 - a) % k) { const i = b - 1; xyz2[3 * j] = xyz[3 * i]; xyz2[3 * j + 1] = xyz[3 * i + 1]; xyz2[3 * j + 2] = xyz[3 * i + 2]; ts2[j] = ts[i]; alt2[j] = alt[i]; j++; }
    }
    if (j !== m) throw new Error('stride: count mismatch');
    xyz = xyz2; ts = ts2; alt = alt2; offsets = off2; nv = m;
  }
  if (P.rep > 1) {
    // Breaking-point search only: rep shifted copies of the same day.
    const r = P.rep, xyz2 = new Float32Array(3 * nv * r), ts2 = new Float32Array(nv * r), alt2 = new Float32Array(nv * r);
    const off2 = new Int32Array(n * r + 1), cat2 = new Uint8Array(n * r);
    for (let k = 0; k < r; k++) {
      const dx = 0.013 * k, dy = 0.008 * k, base = 3 * nv * k;
      if (k === 0) xyz2.set(xyz, 0);
      else for (let i = 0; i < nv; i++) { xyz2[base + 3 * i] = xyz[3 * i] + dx; xyz2[base + 3 * i + 1] = xyz[3 * i + 1] + dy; xyz2[base + 3 * i + 2] = xyz[3 * i + 2]; }
      ts2.set(ts, nv * k); alt2.set(alt, nv * k); cat2.set(cat, n * k);
      for (let f = 0; f < n; f++) off2[n * k + f] = offsets[f] + nv * k;
    }
    off2[n * r] = nv * r;
    xyz = xyz2; ts = ts2; alt = alt2; offsets = off2; cat = cat2; nv = nv * r; n = n * r;
  }
  let cull = null;
  if (P.cull) {
    // Physically reorder flights: first the long ones (always drawn), then the rest sorted by start time.
    const LONG = 7200;
    const tS = new Float32Array(n), tE = new Float32Array(n);
    for (let f = 0; f < n; f++) { tS[f] = ts[offsets[f]]; tE[f] = ts[offsets[f + 1] - 1]; }
    const long = [], rest = [];
    for (let f = 0; f < n; f++) (tE[f] - tS[f] > LONG ? long : rest).push(f);
    rest.sort((a, b) => tS[a] - tS[b]);
    const order = long.concat(rest);
    const xyz2 = new Float32Array(3 * nv), ts2 = new Float32Array(nv), alt2 = new Float32Array(nv), off2 = new Int32Array(n + 1), cat2 = new Uint8Array(n);
    let j = 0;
    for (let k = 0; k < n; k++) {
      const f = order[k], a = offsets[f], b = offsets[f + 1];
      off2[k] = j; cat2[k] = cat[f];
      xyz2.set(xyz.subarray(3 * a, 3 * b), 3 * j); ts2.set(ts.subarray(a, b), j); alt2.set(alt.subarray(a, b), j);
      j += b - a;
    }
    off2[n] = j;
    const nr = rest.length, tStart = new Float32Array(nr), pme = new Float32Array(nr), fOff = off2.subarray(long.length, n + 1);
    let mx = -Infinity;
    for (let k = 0; k < nr; k++) { const f = rest[k]; tStart[k] = tS[f]; mx = Math.max(mx, tE[f]); pme[k] = mx; }
    cull = {vLong: off2[long.length], nLong: long.length, n: nr, tStart, prefixMaxEnd: pme, fOff, order: Int32Array.from(order)};
    xyz = xyz2; ts = ts2; alt = alt2; offsets = off2; cat = cat2;
  }
  // flag byte per vertex: category in bits 0..2, bit 7 on the last vertex of each flight
  const flag = new Uint8Array(nv);
  for (let f = 0; f < n; f++) { flag.fill(cat[f], offsets[f], offsets[f + 1]); flag[offsets[f + 1] - 1] |= 128; }
  let index = null;
  if (P.variant === 'line') {
    index = new Uint32Array(nv + n);
    let k = 0;
    for (let f = 0; f < n; f++) { const b = offsets[f + 1]; for (let i = offsets[f]; i < b; i++) index[k++] = i; index[k++] = 0xFFFFFFFF; }
  }
  L.build_ms = r2(now() - t);
  L.flights = n;
  L.vertices = nv;
  L.segments = nv - n;
  L.js_bytes = {arrow_file: ab.byteLength, built: flag.byteLength + (index ? index.byteLength : 0) + (xyz.buffer === ab ? 0 : xyz.byteLength + ts.byteLength + alt.byteLength)};
  Object.assign(D, {nv, nFlights: n, xyz, ts, alt, flag, index, cull, offsets, cat});
  D.flightOfVertex = v => { let lo = 0, hi = D.nFlights; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (D.offsets[m] <= v) lo = m; else hi = m; } return lo; };
  log(`data: ${n} flights, ${nv} vertices; fetch ${L.fetch_ms} ms, parse ${L.parse_ms} ms, build ${L.build_ms} ms, zero-copy ${L.zero_copy}`);
}

function releaseCpuCopies() {
  // After the upload the page needs only the per-flight offsets and categories (for picking).
  D.sample = {xyz: D.xyz.slice(0, 3 * Math.min(D.nv, 200000))};
  D.offsets = D.offsets.slice(); D.cat = D.cat.slice();
  D.xyz = D.ts = D.alt = D.flag = D.index = null;
  if (typeof window.gc === 'function') { try { window.gc(); } catch (e) { /* optional */ } }
}

// ---------------------------------------------------------------- hosts
const H = {};
let T = null; // the renderer
let cam = COUNTRY;
let current = FULL;
const dpr = () => window.devicePixelRatio || 1;

function standaloneView(c) {
  const cv = H.canvas, cssW = cv.clientWidth, cssH = cv.clientHeight;
  const zoom = c.zoom + Math.log2(cssH / 1080);
  const s = 512 * Math.pow(2, zoom) / (2 * Math.PI); // css px per Mercator radian
  const m = new Float32Array(16);
  m[0] = 2 * s / cssW; m[5] = 2 * s / cssH; m[10] = 1; m[15] = 1;
  return {matrix: m, center: [c.lon, c.lat], size: [cv.width, cv.height]};
}
function mapView(M4, center, gl) {
  // MapLibre's matrix maps Mercator [0,1]^2 (y down) to clip space. Re-centre it in float64.
  const cx = (center.lng + 180) / 360;
  const cy = 0.5 - Math.asinh(Math.tan(center.lat * Math.PI / 180)) / (2 * Math.PI);
  const m = new Float32Array(16), k = 1 / (2 * Math.PI);
  for (let i = 0; i < 4; i++) {
    m[i] = M4[i] * k;
    m[4 + i] = -M4[4 + i] * k;
    m[8 + i] = M4[8 + i];
    m[12 + i] = M4[i] * cx + M4[4 + i] * cy + M4[12 + i];
  }
  return {matrix: m, center: [center.lng, center.lat], size: [gl.drawingBufferWidth, gl.drawingBufferHeight]};
}

function basemapStyle() {
  // Same local style as ../bench (Natural Earth extracts as GeoJSON, glyphs served locally).
  const src = n => ({type: 'geojson', data: new URL(`basemap/${n}.geojson`, location.href).href});
  return {
    version: 8,
    glyphs: new URL('basemap/glyphs/', location.href).href + '{fontstack}/{range}.pbf',
    sources: {countries: src('countries'), urban: src('urban'), lakes: src('lakes'), rivers: src('rivers'),
      admin1: src('admin1'), roads: src('roads'), borders: src('borders'), places: src('places')},
    layers: [
      {id: 'sea', type: 'background', paint: {'background-color': '#0a1826'}},
      {id: 'land', type: 'fill', source: 'countries', paint: {'fill-color': '#161b22'}},
      {id: 'urban', type: 'fill', source: 'urban', paint: {'fill-color': '#242b35'}},
      {id: 'lakes', type: 'fill', source: 'lakes', paint: {'fill-color': '#0a1826'}},
      {id: 'rivers', type: 'line', source: 'rivers', paint: {'line-color': '#143049', 'line-width': 1}},
      {id: 'admin1', type: 'line', source: 'admin1', paint: {'line-color': '#2b333d', 'line-width': 0.7, 'line-dasharray': [3, 2]}},
      {id: 'roads', type: 'line', source: 'roads', paint: {'line-color': '#333c48', 'line-width': ['interpolate', ['linear'], ['zoom'], 5, 0.5, 11, 2]}},
      {id: 'borders', type: 'line', source: 'borders', paint: {'line-color': '#6e7b89', 'line-width': 1.2}},
      {id: 'places-dot', type: 'circle', source: 'places', paint: {'circle-radius': 2.5, 'circle-color': '#9aa7b4'}},
      {id: 'places-label', type: 'symbol', source: 'places',
        layout: {'text-field': ['get', 'name'], 'text-font': ['Noto Sans Regular'], 'text-size': 12, 'text-anchor': 'top', 'text-offset': [0, 0.5],
          'symbol-sort-key': ['get', 'scalerank']},
        paint: {'text-color': '#d0d7de', 'text-halo-color': '#0d1117', 'text-halo-width': 1.3}}
    ]
  };
}

function rendererOpts(shared) {
  return {variant: P.variant, width: P.w * dpr(), color: [90 / 255, 200 / 255, 1, P.alpha / 255], fmode: P.fmode, cull: P.cull,
    noraster: P.noraster, background: BG, shared, aa: P.aa, powerPreference: Q.get('pp') || 'high-performance', offscreen: Q.get('target') === 'offscreen'};
}

async function setupHost() {
  const stage = $('stage');
  if (P.host === 'none') {
    const cv = document.createElement('canvas');
    cv.className = 'raw';
    stage.appendChild(cv);
    cv.width = Math.round(cv.clientWidth * dpr()); cv.height = Math.round(cv.clientHeight * dpr());
    H.canvas = cv;
    if (P.api === 'webgl2') {
      const gl = cv.getContext('webgl2', {alpha: false, antialias: P.aa, depth: false, stencil: false, preserveDrawingBuffer: false,
        powerPreference: 'high-performance', failIfMajorPerformanceCaveat: false});
      if (!gl) throw new Error('no WebGL2 context');
      H.gl = gl;
      cv.addEventListener('webglcontextlost', ev => { ev.preventDefault(); M.lost = true; fail('webglcontextlost'); });
      T = new GLTracks(gl, rendererOpts(false));
      H.frame = () => { workBegin(); T.draw(standaloneView(cam), current); if (P.sync) T.sync(); workEnd(); };
    } else {
      T = new GPUTracks(cv, rendererOpts(false));
      await T.init();
      R.env.webgpu = T.info;
      R.env.frameLoop = T.offscreen ? 'offscreen target: submit + onSubmittedWorkDone, then a macrotask (no requestAnimationFrame, nothing presented)' : 'requestAnimationFrame';
      T.device.lost.then(i => { M.lost = true; fail('WebGPU device lost: ' + i.reason + ' ' + i.message); });
      T.device.addEventListener('uncapturederror', ev => fail('WebGPU: ' + ev.error.message));
      H.frame = () => {
        workBegin();
        T.draw(standaloneView(cam), current);
        if (!P.sync) { workEnd(); return null; }
        return T.sync().then(() => workEnd());
      };
    }
    H.inGL = async fn => fn(standaloneView(cam));
    H.setCamera = c => { cam = c; };
  } else {
    if (P.api !== 'webgl2') throw new Error('MapLibre GL JS draws with WebGL2: api=webgpu cannot be a custom layer');
    const maplibregl = await import('./vendor/maplibre-gl-6.23.1/maplibre-gl.mjs');
    R.versions.maplibre = maplibregl.getVersion();
    const map = new maplibregl.Map({
      container: stage,
      style: basemapStyle(),
      center: [COUNTRY.lon, COUNTRY.lat],
      zoom: COUNTRY.zoom + Math.log2(stage.clientHeight / 1080),
      attributionControl: false,
      fadeDuration: 0,
      canvasContextAttributes: {antialias: P.aa}
    });
    map.on('error', e => fail('maplibre: ' + ((e.error && e.error.message) || e.message || e)));
    await withTimeout(new Promise(r => map.once('load', r)), 30000, 'map load');
    H.map = map;
    H.canvas = map.getCanvas();
    H.canvas.addEventListener('webglcontextlost', () => { M.lost = true; fail('webglcontextlost (map)'); });
    const queue = [];
    let lastView = null;
    const layer = {
      id: 'tracks',
      type: 'custom',
      renderingMode: '2d',
      onAdd(m, gl) {
        H.gl = gl;
        T = new GLTracks(gl, rendererOpts(true));
      },
      render(gl, args) {
        const M4 = args.defaultProjectionData.mainMatrix;
        if (!R.env.mapMatrixType) R.env.mapMatrixType = M4.constructor.name;
        const view = mapView(M4, map.getCenter(), gl);
        lastView = view;
        if (T.ready) T.draw(view, current);
        // GL work that must happen while MapLibre lets us own the state (uploads, picking, read-backs)
        while (queue.length) {
          const q = queue.shift();
          try { q.res(q.fn(view)); } catch (e) { q.rej(e); }
        }
      }
    };
    map.addLayer(layer, 'places-dot'); // tracks below city dots and labels, above everything else
    // Time whole MapLibre frames (basemap + custom layer), closed by gl.finish().
    const orig = map._render;
    if (typeof orig !== 'function') throw new Error('map._render not found');
    map._render = function (...a) {
      workBegin();
      try { return orig.apply(this, a); } finally { if (P.sync && T) T.sync(); workEnd(); }
    };
    H.frame = () => { map.triggerRepaint(); };
    H.inGL = fn => new Promise((res, rej) => { queue.push({fn, res, rej}); map.triggerRepaint(); });
    H.setCamera = c => { cam = c; map.jumpTo({center: [c.lon, c.lat], zoom: c.zoom + Math.log2(stage.clientHeight / 1080)}); };
    await withTimeout(new Promise(r => (map.loaded() && !map.isMoving() ? r() : map.once('idle', r))), 30000, 'map idle').catch(e => log(String(e)));
    for (let i = 0; i < 200 && !T; i++) await sleep(25);
    if (!T) throw new Error('custom layer was not added');
  }
  describeEnv();
}

function describeEnv() {
  const e = R.env;
  if (H.gl) {
    const g = glInfo(H.gl);
    e.renderer = g.renderer;
    e.gl = g;
  } else if (T && T.info) {
    e.renderer = 'WebGPU: ' + [T.info.vendor, T.info.architecture, T.info.device, T.info.description].filter(Boolean).join(' / ');
  }
  e.software = /llvmpipe|swiftshader|softpipe|software|lavapipe/i.test(e.renderer || '');
  e.userAgent = navigator.userAgent;
  e.brands = navigator.userAgentData ? navigator.userAgentData.brands : null;
  e.window = [window.innerWidth, window.innerHeight];
  e.devicePixelRatio = window.devicePixelRatio;
  const c = H.canvas;
  e.canvas = {css: [c.clientWidth, c.clientHeight], px: [c.width, c.height]};
  e.canvasPx = c.width + 'x' + c.height;
  e.crossOriginIsolated = window.crossOriginIsolated;
  e.hardwareConcurrency = navigator.hardwareConcurrency;
  e.visibility = document.visibilityState;
  $('env').innerHTML = `<b>${e.renderer}</b><br>${navigator.userAgent}<br>canvas ${e.canvasPx} px, window ${e.window.join('x')}, devicePixelRatio ${e.devicePixelRatio}` +
    (e.gl ? `, MSAA samples ${e.gl.samples}` : '') + (R.versions.maplibre ? `<br>MapLibre GL JS ${R.versions.maplibre}` : '') + `, Arrow JS ${R.versions.arrow}`;
  if (e.software) $('software').textContent = 'SOFTWARE RENDERING: these numbers say nothing about a GPU.';
}

async function measureRafBaseline() {
  const ts = [];
  const t0 = now();
  const el = $('label');
  while (now() - t0 < 600) { ts.push(await raf()); el.style.opacity = ts.length % 2 ? '0.99' : '1'; }
  el.style.opacity = '1';
  const d = [];
  for (let i = 1; i < ts.length; i++) d.push(ts[i] - ts[i - 1]);
  const med = pct(sortNum(d), 0.5);
  R.env.rafBaselineHz = r2(1000 / med);
  R.env.frameCapHz = R.env.rafBaselineHz < 400 ? Math.round(R.env.rafBaselineHz) : null;
  log(`idle requestAnimationFrame rate: ${R.env.rafBaselineHz} Hz${R.env.frameCapHz ? ' (frame intervals are capped at this rate)' : ' (uncapped)'}`);
}

// ---------------------------------------------------------------- helpers
function setState(st) { current = st; }
async function settle(n = 3) { for (let i = 0; i < n; i++) { const p = H.frame(); if (p && p.then) await p; await raf(); } await raf(); }

// Draw `st` and read the frame back in the same task (the drawing buffer is not preserved).
async function capture(st) {
  const keep = current;
  current = st;
  if (P.host === 'map') {
    const out = await withTimeout(H.inGL(() => T.readFrame()), 60000, 'capture');
    current = keep;
    return out;
  }
  const view = standaloneView(cam);
  T.draw(view, st);
  const out = await T.readFrame();
  current = keep;
  return out;
}
async function coverage(st) {
  // Fraction of canvas pixels that differ between "this state" and "everything filtered out".
  if (P.noraster) return {pixels: 0, note: 'rasteriser discard'};
  const a = await capture(st);
  const b = await capture(NOTHING);
  let n = 0;
  const A = a.buf, B = b.buf;
  for (let i = 0; i < A.length; i += 4) {
    if (Math.abs(A[i] - B[i]) + Math.abs(A[i + 1] - B[i + 1]) + Math.abs(A[i + 2] - B[i + 2]) > 6) n++;
  }
  return {pixels: n, fraction: Math.round(1e4 * n / (a.w * a.h)) / 1e4, canvas: [a.w, a.h]};
}
async function overdraw(st) {
  if (!P.extras || P.api !== 'webgl2' || P.noraster) return undefined;
  try {
    const o = await H.inGL(view => T.overdraw(view, st));
    if (o && o.fragments != null) { o.fragments = Math.round(o.fragments); o.mean_overdraw_on_covered = r2(o.mean_overdraw_on_covered); o.fragments_per_canvas_pixel = r2(o.fragments / (o.canvas[0] * o.canvas[1])); }
    return o;
  } catch (e) { return {error: String(e)}; }
}

async function shot(name) {
  $('label').textContent = labelText(name);
  await settle(2);
  if (T.offscreen) { T.draw(standaloneView(cam), current); await T.blitTo2D(); await raf(); await raf(); }
  const full = `${P.tag ? P.tag + '__' : ''}${runName()}__${name}`;
  try {
    if (typeof window.__benchShot === 'function') {
      await window.__benchShot(full);
    } else if (P.shots === 'inpage') {
      await inpageShot(full);
    }
  } catch (e) { fail(e); }
}
function runName() {
  return `${P.data}${P.stride > 1 ? 's' + P.stride : ''}${P.rep > 1 ? 'x' + P.rep : ''}__${P.api}-${P.variant}__${P.host}`;
}
async function inpageShot(full) {
  const W = window.innerWidth, Ht = window.innerHeight;
  const c = document.createElement('canvas');
  c.width = W; c.height = Ht;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#0d1117'; ctx.fillRect(0, 0, W, Ht);
  if (H.map) {
    await new Promise(res => { H.map.once('render', () => { ctx.drawImage(H.map.getCanvas(), 0, 0, W, Ht); res(); }); H.map.triggerRepaint(); });
  } else {
    const p = H.frame(); if (p && p.then) await p;
    ctx.drawImage(H.canvas, 0, 0, W, Ht);
  }
  ctx.fillStyle = 'rgba(13,17,23,.8)'; ctx.fillRect(0, Ht - 22, W, 22);
  ctx.fillStyle = '#c9d1d9'; ctx.font = '12px monospace'; ctx.fillText($('label').textContent, 6, Ht - 7);
  const blob = await new Promise(res => c.toBlob(res, 'image/png'));
  await fetch(`shot?name=${encodeURIComponent(full)}`, {method: 'POST', body: blob});
}

// Cost of a frame without the tracks (clear, GPU sync, presentation; in the map host: the basemap), 1 s.
async function measureFloor() {
  H.setCamera(COUNTRY); setState(FULL); await settle(3);
  T.skip = true;
  await settle(3);
  const r = await runTimed(1000, () => {});
  T.skip = false;
  await settle(2);
  R.env.floor = r.error ? r : {fps_median: r.fps_median, interval_ms_median: r.interval_ms.median, work_ms_median: r.work_ms.median, frames: r.frames,
    what: 'same loop with the track draw call skipped'};
  log('frame without tracks: ' + JSON.stringify(R.env.floor));
}
// GPU-reported time of the track draw (timer query), over n frames. WebGL2 only.
async function gpuTime(n = 15) {
  if (P.api !== 'webgl2' || !T.timerExt || !T.timerExt()) return undefined;
  T.timing = true;
  for (let i = 0; i < n; i++) { H.frame(); await raf(); }
  await raf();
  T.timing = false;
  for (let i = 0; i < 40 && T.collectTimers() > 0; i++) { H.frame(); await raf(); }
  const a = sortNum(T.timerResults.splice(0));
  if (!a.length) return {error: 'no timer result (disjoint or not available)'};
  return {median: r2(pct(a, 0.5)), max: r2(a[a.length - 1]), n: a.length, what: 'EXT_disjoint_timer_query_webgl2 TIME_ELAPSED around the track draw call(s)'};
}

// ---------------------------------------------------------------- scenarios
const zoomPath = u => {
  const k = u < 0.5 ? u * 2 : (1 - u) * 2;
  const s = k * k * (3 - 2 * k);
  const zoom = COUNTRY.zoom + (HUB.zoom - COUNTRY.zoom) * s;
  const f0 = Math.pow(2, COUNTRY.zoom - zoom), f1 = Math.pow(2, COUNTRY.zoom - HUB.zoom);
  const wgt = (f0 - f1) / (1 - f1);
  return {lon: HUB.lon + (COUNTRY.lon - HUB.lon) * wgt, lat: HUB.lat + (COUNTRY.lat - HUB.lat) * wgt, zoom};
};
const s3State = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], [-1e7, 1e7]], cats: ALL_CATS}; };
const s4State = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], S4_ALT], cats: S4_CATS}; };

function pickPoints() {
  // 5 x 4 grid over the part of the window the data box covers at the country view (css px), as in bench.js.
  const W = window.innerWidth, Ht = window.innerHeight, pts = [];
  for (const fy of [0.2, 0.4, 0.6, 0.8]) for (const fx of [-0.14, -0.07, 0, 0.07, 0.14]) pts.push([Math.round(W * (0.5 + fx)), Math.round(Ht * fy)]);
  return pts;
}
// One pick: returns {ms, vertex}. ms covers the id pass and the read-back of the (2r+1)^2 window.
async function pickAt(st, x, y, rCss) {
  const k = dpr();
  if (P.api === 'webgpu') {
    const t = now();
    const v = await T.pick(standaloneView(cam), st, x * k, y * k, Math.round(rCss * k));
    return {ms: now() - t, vertex: v};
  }
  return H.inGL(view => {
    const t = now();
    const v = T.pick(view, st, x * k, y * k, Math.round(rCss * k));
    return {ms: now() - t, vertex: v};
  });
}

const SCN = {
  async S1() {
    setState(FULL); H.setCamera(COUNTRY); await settle(6);
    const r = await runTimed(P.durS1 * 1000, () => {});
    r.what = 'static country view, full day, redraw forced every animation frame';
    r.gpu_time_ms = await gpuTime();
    r.coverage = await coverage(FULL);
    r.overdraw = await overdraw(FULL);
    await shot('S1');
    return r;
  },
  async S2() {
    setState(FULL); H.setCamera(COUNTRY); await settle(6);
    const r = await runTimed(P.dur * 1000, u => H.setCamera(zoomPath(u)));
    r.what = `pan and zoom, country view (zoom ${COUNTRY.zoom}) into Frankfurt (zoom ${HUB.zoom}) and back`;
    H.setCamera(zoomPath(0.5)); await settle(6);
    if (H.map) await withTimeout(new Promise(res => (H.map.areTilesLoaded() ? res() : H.map.once('idle', res))), 5000, 'tiles').catch(() => {});
    r.coverage_hub = await coverage(FULL);
    r.overdraw_hub = await overdraw(FULL);
    await shot('S2');
    H.setCamera(COUNTRY); await settle(4);
    return r;
  },
  async S3() {
    H.setCamera(COUNTRY); setState(s3State(0)); await settle(6);
    let vsum = 0, vn = 0;
    const r = await runTimed(P.dur * 1000, u => { setState(s3State(u)); if (T.lastRangeVertices != null) { vsum += T.lastRangeVertices; vn++; } });
    r.what = '30-minute window swept across the day by GPU filter on per-vertex time, country view';
    if (P.cull && vn) r.mean_vertices_submitted = Math.round(vsum / vn);
    setState(s3State(0.5));
    r.gpu_time_ms = await gpuTime();
    r.coverage = await coverage(s3State(0.5));
    r.overdraw = await overdraw(s3State(0.5));
    setState(s3State(0.5));
    await shot('S3');
    return r;
  },
  async S4() {
    H.setCamera(COUNTRY); setState(s4State(0)); await settle(6);
    const r = await runTimed(P.dur * 1000, u => setState(s4State(u)));
    r.what = `as S3 plus altitude band ${S4_ALT.join('-')} ft and categories ${S4_CATS.join(',')}`;
    r.coverage = await coverage(s4State(0.5));
    r.overdraw = await overdraw(s4State(0.5));
    setState(s4State(0.5));
    // Check that the category filter keeps the right flights: everything pickable must be category 1 or 2.
    if (!P.noraster) {
      const seen = {};
      let bad = 0, hits = 0, altBad = 0;
      for (const p of pickPoints()) {
        const o = await pickAt(s4State(0.5), p[0], p[1], 12);
        if (o.vertex >= 0) { hits++; const c = D.cat[D.flightOfVertex(o.vertex)]; seen[c] = (seen[c] || 0) + 1; if (!S4_CATS.includes(c)) bad++; }
      }
      r.category_check = {picks_hit: hits, categories_seen: seen, wrong_category: bad};
    }
    await shot('S4');
    return r;
  },
  async S5() {
    H.setCamera(COUNTRY); setState(FULL); await settle(6);
    if (P.noraster) return {skipped: 'rasteriser discard'};
    const pts = pickPoints();
    await pickAt(FULL, pts[0][0], pts[0][1], 3); // first pick creates the id framebuffer
    const times = [], hits = [], round = [];
    for (const p of pts) {
      const t = now();
      const o = await pickAt(FULL, p[0], p[1], 3);
      round.push(now() - t);
      times.push(o.ms);
      hits.push(o.vertex >= 0 ? D.flightOfVertex(o.vertex) : -1);
    }
    const s = sortNum(times), sr = sortNum(round);
    const r = {
      what: '20 picks at fixed screen positions, country view, full day: colour-id pass into an R32UI target scissored to 7x7 css px, read back; flight found by binary search on the offsets',
      picks: times.length,
      hit: hits.filter(i => i >= 0).length,
      pick_ms: {median: r2(pct(s, 0.5)), p95: r2(pct(s, 0.95)), min: r2(s[0]), max: r2(s[s.length - 1])},
      roundtrip_ms: {median: r2(pct(sr, 0.5)), p95: r2(pct(sr, 0.95))},
      positions: pts,
      flights: hits
    };
    await shot('S5');
    return r;
  }
};

// ---------------------------------------------------------------- checks
async function precisionCheck() {
  // Shader projection (transform feedback of gl_Position) against the same formula in float64.
  if (P.api !== 'webgl2' || !P.extras || !D.sample) return;
  try {
    const xyz = D.sample.xyz, count = Math.min(xyz.length / 3, 200000);
    const cv = H.canvas, cssW = cv.clientWidth, cssH = cv.clientHeight;
    const k0 = Math.floor(count / 2);
    const centre = [xyz[3 * k0] + 1.234567e-4, xyz[3 * k0 + 1] + 0.987654e-4];
    const out = {};
    for (const zoom of [5.6, 10.5, 14, 17, 20]) {
      const s = 512 * Math.pow(2, zoom) / (2 * Math.PI);
      const m = new Float32Array(16);
      m[0] = 2 * s / cssW; m[5] = 2 * s / cssH; m[10] = 1; m[15] = 1;
      const view = {matrix: m, center: centre, size: [cv.width, cv.height]};
      const got = await H.inGL(() => T.projectSample(view, 0, count));
      const y0 = Math.asinh(Math.tan(centre[1] * Math.PI / 180));
      let maxErr = 0, onScreen = 0;
      for (let i = 0; i < count; i++) {
        const dx = (xyz[3 * i] - centre[0]) * Math.PI / 180;
        const dy = Math.asinh(Math.tan(xyz[3 * i + 1] * Math.PI / 180)) - y0;
        const px = dx * s, py = dy * s; // css px from the centre
        if (Math.abs(px) > cssW || Math.abs(py) > cssH) continue; // only vertices within one screen of the view
        onScreen++;
        const ex = got[4 * i] * cssW / 2 - px, ey = got[4 * i + 1] * cssH / 2 - py;
        maxErr = Math.max(maxErr, Math.hypot(ex, ey));
      }
      out['zoom_' + zoom] = {vertices_near_view: onScreen, max_error_css_px: Math.round(maxErr * 1e5) / 1e5};
    }
    R.checks.projection_precision = out;
    log('projection precision: ' + JSON.stringify(out));
  } catch (e) { R.checks.projection_precision = {error: String(e)}; log('precision check failed: ' + e); }
}

// ---------------------------------------------------------------- main
function memSnapshot(label) {
  const m = {};
  if (performance.memory) { m.usedJSHeapSize = performance.memory.usedJSHeapSize; m.totalJSHeapSize = performance.memory.totalJSHeapSize; }
  R.memory[label] = m;
}
function renderTable() {
  const rows = Object.entries(R.scenarios).map(([k, s]) => {
    if (s.error || s.skipped) return `<tr><td>${k}</td><td colspan="6" class="bad">${s.error || s.skipped}</td></tr>`;
    if (k === 'S5') return `<tr><td>S5</td><td colspan="6">pick median ${s.pick_ms.median} ms, p95 ${s.pick_ms.p95} ms, ${s.hit}/${s.picks} hit</td></tr>`;
    const capped = R.env.frameCapHz && s.fps_median > 0.93 * R.env.frameCapHz;
    const cls = s.fps_median >= 30 ? 'ok' : 'bad';
    const cov = s.coverage || s.coverage_hub;
    return `<tr><td>${k}</td><td>${s.frames}</td><td class="${cls}">${s.fps_median}${capped ? ' (cap)' : ''}</td><td>${s.fps_p5}</td><td>${s.work_ms.median}</td><td>${s.fps_from_work_median}</td><td>${cov && cov.fraction != null ? (100 * cov.fraction).toFixed(1) + '%' : ''}</td></tr>`;
  });
  $('table').innerHTML = `<table><tr><th>scenario</th><th>frames</th><th>fps median</th><th>fps p5</th><th>draw ms median</th><th>1000/draw ms</th><th>pixels drawn</th></tr>${rows.join('')}</table>` +
    (R.load.vertices ? `<div>${R.load.flights} flights, ${R.load.vertices} vertices; fetch ${R.load.fetch_ms} ms, parse ${R.load.parse_ms} ms, build ${R.load.build_ms} ms, upload ${R.load.upload_ms} ms, first draw ${R.load.first_draw_ms} ms; GPU buffers ${((R.load.gpu_buffer_bytes || 0) / 1e6).toFixed(0)} MB</div>` : '') +
    `<div>fps median/p5: from requestAnimationFrame spacing${R.env.frameCapHz ? `, capped at ${R.env.frameCapHz} Hz here; "(cap)" means the real limit is the 1000/draw ms column` : ' (uncapped)'}. draw ms: one draw${P.sync ? ' closed by a GPU sync' : ', not GPU-synchronised (sync=0)'}.</div>`;
}

async function populateForm() {
  $('f_host').value = P.host; $('f_api').value = P.api; $('f_variant').value = P.variant;
  $('f_scn').value = P.scenarios.join(',');
  try {
    const ds = await (await fetch('datasets.json')).json();
    $('f_data').innerHTML = ds.map(d => `<option value="${d.name}">${d.name} (${(d.bytes / 20e6).toFixed(1)}M)</option>`).join('');
    $('f_data').value = P.data;
  } catch (e) { $('f_data').innerHTML = `<option>${P.data}</option>`; }
  $('form').addEventListener('submit', ev => {
    ev.preventDefault();
    const q = new URLSearchParams(location.search);
    q.set('data', $('f_data').value); q.set('host', $('f_host').value); q.set('api', $('f_api').value); q.set('variant', $('f_variant').value);
    q.set('scenarios', $('f_scn').value); q.set('autorun', '1');
    location.search = q.toString();
  });
}

async function finishRun() {
  R.finished = new Date().toISOString();
  renderTable();
  const blob = new Blob([JSON.stringify(R, null, 1)], {type: 'application/json'});
  const a = $('dl');
  a.href = URL.createObjectURL(blob);
  a.download = `rawgpu__${P.tag ? P.tag + '__' : ''}${runName()}.json`;
  a.style.display = '';
  if (P.post) {
    try {
      await fetch(`result?name=${encodeURIComponent(runName())}${P.tag ? '&dir=' + encodeURIComponent(P.tag) : ''}`, {method: 'POST', body: blob});
    } catch (e) { fail(e); }
  }
  $('hud').classList.remove('hidden');
  window.__benchDone = true;
}

async function main() {
  populateForm();
  try {
    await setupHost();
    await measureRafBaseline();
    await loadData();
    const L = R.load;
    status('compiling and uploading');
    // Shader compile, buffer upload and first draw, each closed by a GPU sync.
    let t = now();
    await H.inGL(async () => { await T.compile(); });
    if (P.api === 'webgl2') await H.inGL(() => T.sync());
    L.compile_ms = r2(now() - t);
    t = now();
    const bytes = await H.inGL(() => { const b = T.upload(D); if (P.api === 'webgl2') { T.sync(); L.gl_error_after_upload = H.gl.getError(); } return b; });
    if (P.api === 'webgpu') await T.sync();
    L.upload_ms = r2(now() - t);
    L.gpu_buffers = bytes;
    L.gpu_buffer_bytes = bytes.total;
    L.gpu_bytes_per_vertex = r2(bytes.total / D.nv);
    T.ready = true;
    memSnapshot('after_upload');
    releaseCpuCopies();
    t = now();
    setState(FULL);
    { const p = H.frame(); if (p && p.then) await p; }
    if (P.host === 'map') { await raf(); await raf(); }
    L.first_draw_ms = r2(now() - t);
    await settle(2);
    describeEnv();
    if (H.gl) L.gl_error_after_load = H.gl.getError();
    L.total_ms = r2(L.fetch_ms + L.parse_ms + L.build_ms + L.compile_ms + L.upload_ms + L.first_draw_ms);
    memSnapshot('after_load');
    log(`compile ${L.compile_ms} ms, upload ${L.upload_ms} ms, first draw ${L.first_draw_ms} ms; GPU buffers ${(L.gpu_buffer_bytes / 1e6).toFixed(1)} MB (${L.gpu_bytes_per_vertex} B/vertex)`);
    await precisionCheck();
    renderTable();
    status('ready');
    if (P.autorun) await measureFloor();
    if (!P.autorun) { status('ready (interactive). Press Run to measure.'); window.__benchReady = true; interactive(); return; }
    $('hud').classList.add('hidden');
    for (const name of P.scenarios) {
      if (!SCN[name]) { R.scenarios[name] = {error: 'unknown scenario'}; continue; }
      status(name);
      try {
        R.scenarios[name] = await SCN[name]();
      } catch (e) {
        fail(e);
        R.scenarios[name] = {error: String(e)};
      }
      if (M.lost) break;
    }
    memSnapshot('after_run');
    if (H.gl) R.load.gl_error_after_run = M.lost ? 'context lost' : H.gl.getError();
    status('done');
  } catch (e) {
    fail(e);
    R.fatal = String(e);
    status('failed: ' + e);
  }
  await finishRun();
}

// Minimal mouse interaction for a human looking at the page (standalone host; the map host has MapLibre's own).
function interactive() {
  if (P.host !== 'none') return;
  let c = {...COUNTRY}, drag = null;
  const redraw = () => { cam = c; requestAnimationFrame(() => H.frame()); };
  const pxPerDeg = () => 512 * Math.pow(2, c.zoom + Math.log2(H.canvas.clientHeight / 1080)) / 360;
  H.canvas.addEventListener('wheel', ev => { ev.preventDefault(); c.zoom = Math.max(3, Math.min(20, c.zoom - ev.deltaY * 0.002)); redraw(); }, {passive: false});
  H.canvas.addEventListener('pointerdown', ev => { drag = [ev.clientX, ev.clientY]; H.canvas.setPointerCapture(ev.pointerId); });
  H.canvas.addEventListener('pointerup', () => { drag = null; });
  H.canvas.addEventListener('pointermove', ev => {
    if (!drag) return;
    const k = pxPerDeg();
    c.lon -= (ev.clientX - drag[0]) / k;
    c.lat += (ev.clientY - drag[1]) / k * Math.cos(c.lat * Math.PI / 180);
    drag = [ev.clientX, ev.clientY];
    redraw();
  });
  window.addEventListener('resize', () => { H.canvas.width = Math.round(H.canvas.clientWidth * dpr()); H.canvas.height = Math.round(H.canvas.clientHeight * dpr()); redraw(); });
}

main();
