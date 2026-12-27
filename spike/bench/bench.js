// Bare track-rendering benchmark: deck.gl 9.4.3 PathLayer fed by binary attributes taken
// straight from Arrow buffers, with per-vertex time and altitude filter values and a
// per-flight category (expanded to vertices) through DataFilterExtension.
// Host modes: deck.gl alone, MapLibre + deck.gl overlaid, MapLibre + deck.gl interleaved.
//
// URL parameters (all optional):
//   data=<name>         render file name without .arrow (see /datasets.json)        [synth_r2M_all_20s]
//   host=none|overlaid|interleaved                                                  [none]
//   scenarios=S1,S2,S3,S4,S5   (S6 = extra: zoom during playback)                   [S1..S5]
//   autorun=1           start measuring as soon as the data is drawn               [0]
//   sync=1|0            1: gl.finish() + 1 px readPixels after every draw           [1]
//   dur=<s>, durS1=<s>  duration of S2..S4 and of S1                                [10, 5]
//   aa=0|1              force MSAA off/on in every context (default: library defaults)
//   udp=<n>             deck useDevicePixels override (default: true = devicePixelRatio)
//   alpha=<0..255>, w=<px>  track opacity and width                                 [24, 1.5]
//   rep=<n>             replicate the data set n times (breaking-point search)      [1]
//   limit=<n>           use only the first n flights of the file (small smoke tests) [all]
//   pick=0              make the layer non-pickable (no picking-colour buffer)      [1]
//   filter=0            no DataFilterExtension at all (S3/S4 then show the full day)[1]
//   catmode=accessor|raw  how the per-flight category reaches the GPU               [accessor]
//                       accessor: getFilterCategory is a function called once per flight (the supported way)
//                       raw: a per-vertex Uint8Array used as is, through a two-line subclass of the extension
//   overalloc=<n>       deck.gl typed-array over-allocation factor (deck.gl default 2) [1]
//   post=1              POST results (and in-page screenshots) to the local server  [0]
//   shots=inpage|off    screenshot method when not driven by Playwright             [off]
//   tag=<text>          label copied into the result and used as results sub-folder
//   trap=1              run the category-key trap check instead of the scenarios

import * as maplibregl from './vendor/maplibre-gl-6.23.1/maplibre-gl.mjs';

const {Deck, MapView, PathLayer, DataFilterExtension, MapLibreOverlay} = globalThis.deck;
const Arrow = globalThis.Arrow;
import {TrackLayer} from './track-layer.js';
import {TrackLayer as TrackLayer2} from './track-layer-v2.js';

const Q = new URLSearchParams(location.search);
const num = (k, d) => (Q.has(k) && Q.get(k) !== '' && isFinite(+Q.get(k)) ? +Q.get(k) : d);
const P = {
  data: Q.get('data') || 'synth_r2M_all_20s',
  host: Q.get('host') || 'none',
  scenarios: (Q.get('scenarios') || 'S1,S2,S3,S4,S5').split(',').map(s => s.trim()).filter(Boolean),
  autorun: Q.get('autorun') === '1',
  sync: Q.get('sync') !== '0',
  dur: num('dur', 10),
  durS1: num('durS1', 5),
  aa: Q.has('aa') ? Q.get('aa') === '1' : undefined,
  udp: Q.has('udp') ? num('udp', 1) : true,
  alpha: num('alpha', 24),
  w: num('w', 1.5),
  rep: Math.max(1, Math.floor(num('rep', 1))),
  limit: Math.max(0, Math.floor(num('limit', 0))),
  pick: Q.get('pick') !== '0',
  filter: Q.get('filter') !== '0',
  catmode: Q.get('catmode') === 'raw' ? 'raw' : 'accessor',
  overalloc: num('overalloc', 1),
  post: Q.get('post') === '1',
  shots: Q.get('shots') || 'off',
  tag: Q.get('tag') || '',
  trap: Q.get('trap') === '1',
  layer: Q.get('layer') || 'path',
  chunkS: num('chunk', 3600), // track2: chunk length in seconds of flight start time; 0 = one chunk
  pitch: num('pitch', 0), zscale: num('zscale', 0) // track2: 3D camera and altitude exaggeration
};

// Camera: whole data box (lon 5.5..15.5, lat 47..55.5) in a 1080 px high window, and a hub.
const COUNTRY = {lon: 10.5, lat: 51.44, zoom: 5.6};
const HUB = {lon: 8.5706, lat: 50.0333, zoom: 10.5}; // Frankfurt
const DAY = 86400;
const WINDOW = 1800;
const ALL_CATS = [0, 1, 2, 3, 4];
const FULL = {range: [[-1, DAY + 1], [-1e7, 1e7]], cats: ALL_CATS};
const NOTHING = {range: [[-10, -5], [-1e7, 1e7]], cats: ALL_CATS};
const S4_ALT = [10000, 30000]; // ft
const S4_CATS = [1, 2]; // departures and arrivals

const $ = id => document.getElementById(id);
const now = () => performance.now();
const R = {
  params: P,
  url: location.href,
  started: new Date().toISOString(),
  versions: {deck: globalThis.deck.VERSION, maplibre: maplibregl.getVersion(), arrow: '21.2.0'},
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
  return `${P.data}${P.rep > 1 ? ' x' + P.rep : ''} | ${R.load.vertices ? (R.load.vertices / 1e6).toFixed(2) + 'M vertices' : ''} | host ${P.host} | ${s} | ${e.renderer || ''} | ${e.canvasPx || ''} dpr ${window.devicePixelRatio}`;
}

// ---------------------------------------------------------------- frame meter
const M = {depth: 0, w0: 0, work: 0, draws: 0, recording: false, capture: null, lost: false};
let glDeck = null; // context deck.gl draws the tracks into
let glMap = null; // MapLibre's context (same object as glDeck when interleaved)
const px1 = new Uint8Array(4);

function finishGL(gl) {
  if (!gl || !P.sync) return;
  gl.finish();
  gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px1);
}
function doCapture(gl) {
  const cap = M.capture;
  if (!cap || !gl) return;
  M.capture = null;
  const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
  const buf = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  cap({w, h, buf});
}
function workBegin() {
  if (M.depth++ === 0) M.w0 = now();
}
function workEnd(kind) {
  // kind: 'deck' (end of a deck.gl draw) or 'map' (end of a MapLibre frame)
  if (kind === 'deck' && P.host !== 'interleaved') { finishGL(glDeck); doCapture(glDeck); }
  if (kind === 'map') { finishGL(glMap); if (P.host === 'interleaved') doCapture(glMap); }
  if (--M.depth === 0) {
    M.work += now() - M.w0;
    M.draws++;
  }
}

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
    // Frame rate from the spacing of requestAnimationFrame callbacks (what is actually displayed).
    fps_median: r2(1000 / med),
    fps_p5: r2(1000 / p95), // 5th-percentile fps = 95th-percentile frame interval
    fps_mean: r2(intervals.length / (elapsed / 1000)),
    interval_ms: {median: r2(med), p95: r2(p95), p99: r2(pct(si, 0.99)), max: r2(si[si.length - 1])},
    // Time spent drawing in each frame, closed by gl.finish() + 1 px readPixels when sync=1.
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

// Runs perFrame(u, elapsedMs) once per animation frame for durationMs and records every frame.
function runTimed(durationMs, perFrame) {
  return new Promise(resolve => {
    const intervals = [], works = [];
    let t0, last, draws0;
    function tick(t) {
      if (M.lost) return resolve({error: 'webgl context lost'});
      if (t0 === undefined) {
        t0 = t; last = t; M.work = 0; draws0 = M.draws;
      } else {
        intervals.push(t - last); works.push(M.work);
        last = t; M.work = 0;
      }
      const el = t - t0;
      if (el >= durationMs && intervals.length >= 2) return resolve(summarize(intervals, works, M.draws - draws0, el));
      perFrame(Math.min(1, el / durationMs), el);
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}

// ---------------------------------------------------------------- data: Arrow -> binary attributes
const D = {};

function flatList(table, name) {
  const v = table.getChild(name);
  if (!v) throw new Error('missing column ' + name);
  if (v.data.length !== 1) throw new Error(`${name}: expected exactly one record batch, got ${v.data.length}`);
  return v.data[0];
}

class RawCategoryFilterExtension extends DataFilterExtension {
  initializeState(context, extension) {
    super.initializeState.call(this, context, extension); // `this` is the layer
    const am = this.getAttributeManager();
    const a = am && am.attributes.filterCategoryValues;
    if (a) delete a.settings.transform;
  }
}
RawCategoryFilterExtension.extensionName = 'RawCategoryFilterExtension';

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
  const n = P.limit > 0 && P.limit < pd.length ? P.limit : pd.length;
  let offsets = pd.valueOffsets.subarray(0, n + 1); // Int32Array, n+1 entries
  let xyz = pd.children[0].children[0].values; // Float32Array, 3 per vertex, a view on the file bytes
  let ts = flatList(table, 'timestamps').children[0].values;
  let alt = flatList(table, 'alt_ft').children[0].values;
  let cat = table.getChild('category').data[0].values;
  let nv = offsets[n] - offsets[0];
  if (offsets[0] !== 0) throw new Error('offsets do not start at 0');
  if (xyz.length < 3 * nv || ts.length < nv || alt.length < nv) throw new Error('buffer shorter than offsets');
  xyz = xyz.subarray(0, 3 * nv); ts = ts.subarray(0, nv); alt = alt.subarray(0, nv);
  L.parse_ms = r2(now() - t);
  L.zero_copy = xyz.buffer === ab && ts.buffer === ab && alt.buffer === ab;
  let nFlights = n;

  status('building attributes');
  t = now();
  if (P.rep > 1) {
    // Breaking-point search only: n shifted copies of the same day.
    const r = P.rep, xyz2 = new Float32Array(3 * nv * r), ts2 = new Float32Array(nv * r), alt2 = new Float32Array(nv * r);
    const off2 = new Int32Array(n * r + 1), cat2 = new Uint8Array(n * r);
    for (let k = 0; k < r; k++) {
      const dx = 0.013 * k, dy = 0.008 * k, base = 3 * nv * k;
      for (let i = 0; i < nv; i++) { xyz2[base + 3 * i] = xyz[3 * i] + dx; xyz2[base + 3 * i + 1] = xyz[3 * i + 1] + dy; xyz2[base + 3 * i + 2] = xyz[3 * i + 2]; }
      ts2.set(ts, nv * k); alt2.set(alt, nv * k); cat2.set(cat.subarray(0, n), n * k);
      for (let f = 0; f < n; f++) off2[n * k + f] = offsets[f] + nv * k;
    }
    off2[n * r] = nv * r;
    xyz = xyz2; ts = ts2; alt = alt2; offsets = off2; cat = cat2; nv = nv * r; nFlights = n * r;
  }
  // The glue. Two passes over the vertices, no per-object JavaScript objects:
  //  - filter values: (time s, altitude ft) interleaved per vertex, as DataFilterExtension wants one attribute
  //  - category: one value per flight repeated for each of its vertices
  if (P.layer === 'track' || P.layer === 'track2') {
    const meta = new Uint32Array(nv);
    for (let f = 0; f < nFlights; f++) { const v = (f << 8 | cat[f]) >>> 0; meta.fill(v, offsets[f], offsets[f + 1]); if (offsets[f + 1] > offsets[f]) meta[offsets[f + 1] - 1] = v | 128; }
    D.track = {nv, xyz, ts, alt, meta};
    if (P.layer === 'track2') { // flights are stored in order of start time, so chunks are plain views on the buffers
      const ch = D.chunks = [];
      for (let f = 0; f < nFlights;) {
        const key = P.chunkS ? Math.floor(ts[offsets[f]] / P.chunkS) : 0; let g = f, tMax = -1, tMin = 1e9;
        while (g < nFlights && (!P.chunkS || Math.floor(ts[offsets[g]] / P.chunkS) === key)) { tMin = Math.min(tMin, ts[offsets[g]]); tMax = Math.max(tMax, ts[offsets[g + 1] - 1]); g++; }
        const a = offsets[f], z = offsets[g];
        if (z - a > 1) ch.push({nv: z - a, xyz: xyz.subarray(3 * a, 3 * z), ts: ts.subarray(a, z), alt: alt.subarray(a, z), meta: meta.subarray(a, z), tMin, tMax});
        f = g;
      }
      L.chunks = ch.length;
      D.styleFor = keep => { const s = new Uint8Array(4096 * Math.ceil(nFlights / 1024)); for (let f = 0; f < nFlights; f++) { s[4 * f] = 90; s[4 * f + 1] = 200; s[4 * f + 2] = 255; s[4 * f + 3] = keep(f) ? 255 : 0; } return s; };
      D.style = D.styleFor(() => true);
    }
    L.glue_ms = r2(now() - t); L.flights = nFlights; L.vertices = nv; L.segments = nv - nFlights;
    D.table = table; D.cat = cat; D.offsets = offsets; D.nFlights = nFlights; D.nv = nv; D.color = [90, 200, 255, P.alpha];
    return;
  }
  const attributes = {getPath: {value: xyz, size: 3}};
  let glueBytes = 0;
  if (P.filter) {
    const fv = new Float32Array(2 * nv);
    for (let i = 0, j = 0; i < nv; i++) { fv[j++] = ts[i]; fv[j++] = alt[i]; }
    attributes.getFilterValue = {value: fv, size: 2};
    glueBytes = fv.byteLength;
    if (P.catmode === 'raw') {
      const cv = new Uint8Array(nv);
      for (let f = 0; f < nFlights; f++) cv.fill(cat[f], offsets[f], offsets[f + 1]);
      attributes.getFilterCategory = {value: cv, size: 1};
      glueBytes += cv.byteLength;
    }
  }
  L.glue_ms = r2(now() - t);
  L.flights = nFlights;
  L.vertices = nv;
  L.segments = nv - nFlights;
  L.js_bytes = {arrow_file: ab.byteLength, glue_arrays: glueBytes, replicated: P.rep > 1 ? xyz.byteLength + ts.byteLength + alt.byteLength + offsets.byteLength : 0};

  D.table = table; D.cat = cat; D.offsets = offsets; D.nFlights = nFlights; D.nv = nv;
  D.data = {length: nFlights, startIndices: offsets, attributes};
  // In deck.gl 9.4.3 a binary getFilterCategory attribute is NOT used as is: the attribute has a
  // transform (category -> bit index), so deck.gl walks the paths, hands the transform one typed-array
  // slice per path and maps each distinct slice to its own bit. The supported way is an accessor
  // function, called once per flight. "raw" removes the transform so the per-vertex bytes go to the GPU.
  D.getCategory = (_, info) => cat[info.index];
  D.ext = P.filter ? [new (P.catmode === 'raw' ? RawCategoryFilterExtension : DataFilterExtension)({filterSize: 2, categorySize: 1})] : [];
  D.color = [90, 200, 255, P.alpha];
  log(`data: ${nFlights} flights, ${nv} vertices; fetch ${L.fetch_ms} ms, parse ${L.parse_ms} ms, glue ${L.glue_ms} ms, zero-copy ${L.zero_copy}`);
}

function makeLayer(st) {
  if (P.layer === 'track2') return new TrackLayer2({id: 'tracks', data: [], chunks: D.chunks, flightStyle: D.style, zScale: P.zscale, range: st.range, cats: st.cats,
    color: D.color, width: P.w, pickable: P.pick, parameters: {depthCompare: 'always', depthWriteEnabled: false}, ...(P.host === 'interleaved' ? {beforeId: 'places-dot'} : {})});
  if (P.layer === 'track') return new TrackLayer({id: 'tracks', data: [], track: D.track, range: st.range, cats: st.cats, color: D.color, width: P.w,
    pickable: P.pick, parameters: {depthCompare: 'always', depthWriteEnabled: false}, ...(P.host === 'interleaved' ? {beforeId: 'places-dot'} : {})});
  const props = {
    id: 'tracks',
    data: D.data,
    _pathType: 'open', // use the buffers as they are, no normalisation pass
    positionFormat: 'XYZ',
    getColor: D.color,
    getWidth: P.w,
    widthUnits: 'pixels',
    jointRounded: false,
    capRounded: false,
    miterLimit: 4,
    pickable: P.pick,
    parameters: {depthCompare: 'always', depthWriteEnabled: false},
    extensions: D.ext
  };
  if (P.filter) {
    props.filterEnabled = true;
    props.filterRange = st.range;
    props.filterCategories = st.cats;
    if (P.catmode !== 'raw') props.getFilterCategory = D.getCategory;
  }
  if (P.host === 'interleaved') props.beforeId = 'places-dot'; // tracks below city dots and labels
  return new PathLayer(props);
}

// ---------------------------------------------------------------- hosts
const H = {};

function basemapStyle() {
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

async function setupHost() {
  const stage = $('stage');
  const deckHooks = {
    onBeforeRender: () => workBegin(),
    onAfterRender: () => workEnd('deck'),
    onDeviceInitialized: dev => { glDeck = dev.handle; },
    onError: e => fail(e)
  };
  const deviceProps = {type: 'webgl'};
  if (P.aa !== undefined) deviceProps.webgl = {antialias: P.aa};
  const tam = {overAlloc: P.overalloc, poolSize: P.overalloc === 2 ? 100 : 0};

  if (P.host === 'none') {
    const d = await new Promise((resolve, reject) => {
      const inst = new Deck({
        parent: stage,
        views: new MapView({repeat: false}),
        initialViewState: {longitude: COUNTRY.lon, latitude: COUNTRY.lat, zoom: COUNTRY.zoom, pitch: P.pitch, bearing: 0},
        controller: true,
        layers: [],
        useDevicePixels: P.udp,
        deviceProps,
        _typedArrayManagerProps: tam,
        ...deckHooks,
        onLoad: () => resolve(inst)
      });
      setTimeout(() => reject(new Error('deck did not initialise in 20 s')), 20000);
    });
    H.deck = d;
    H.setLayers = layers => d.setProps({layers});
    H.setCamera = c => d.setProps({initialViewState: {longitude: c.lon, latitude: c.lat, zoom: c.zoom, pitch: P.pitch, bearing: 0}});
    H.pick = o => d.pickObject(o); H.deckInstance = () => d;
    H.canvases = () => [d.getCanvas()];
  } else {
    const interleaved = P.host === 'interleaved';
    const map = new maplibregl.Map({
      container: stage,
      style: basemapStyle(),
      center: [COUNTRY.lon, COUNTRY.lat],
      zoom: COUNTRY.zoom,
      attributionControl: false,
      fadeDuration: 0,
      canvasContextAttributes: P.aa === undefined ? {} : {antialias: P.aa}
    });
    map.on('error', e => fail('maplibre: ' + ((e.error && e.error.message) || e.message || e)));
    await withTimeout(new Promise(r => map.once('load', r)), 30000, 'map load');
    glMap = map.getCanvas().getContext('webgl2');
    // Time whole MapLibre frames (basemap, plus deck.gl layers when interleaved).
    if (typeof map._render === 'function') {
      const orig = map._render;
      map._render = function (...a) { workBegin(); try { return orig.apply(this, a); } finally { workEnd('map'); } };
      R.env.mapRenderWrapped = true;
    } else {
      map.on('render', () => { workBegin(); workEnd('map'); });
      R.env.mapRenderWrapped = false;
    }
    const ov = new MapLibreOverlay({interleaved, layers: [], _typedArrayManagerProps: tam, ...deckHooks, ...(interleaved ? {} : {useDevicePixels: P.udp, deviceProps})});
    map.addControl(ov);
    if (interleaved) glDeck = glMap;
    H.map = map; H.overlay = ov;
    Object.defineProperty(H, 'deck', {get: () => ov._deck});
    H.setLayers = layers => ov.setProps({layers});
    H.setCamera = c => map.jumpTo({center: [c.lon, c.lat], zoom: c.zoom, pitch: P.pitch});
    H.pick = o => ov.pickObject(o); H.deckInstance = () => ov._deck;
    H.canvases = () => (interleaved ? [map.getCanvas()] : [map.getCanvas(), ov.getCanvas()]);
    await withTimeout(new Promise(r => (map.loaded() && !map.isMoving() ? r() : map.once('idle', r))), 30000, 'map idle').catch(e => log(String(e)));
  }
  for (let i = 0; i < 200 && !glDeck; i++) await sleep(25);
  if (!glDeck) throw new Error('no WebGL context for deck.gl');
  for (const c of H.canvases()) {
    c.addEventListener('webglcontextlost', () => { M.lost = true; fail('webglcontextlost on ' + (c.id || c.className || 'canvas')); });
  }
  describeEnv();
}

function glInfo(gl) {
  const e = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    vendor: e ? gl.getParameter(e.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    version: gl.getParameter(gl.VERSION),
    maxVertexAttribs: gl.getParameter(gl.MAX_VERTEX_ATTRIBS),
    maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE),
    samples: gl.getParameter(gl.SAMPLES),
    contextAttributes: gl.getContextAttributes(),
    drawingBuffer: [gl.drawingBufferWidth, gl.drawingBufferHeight]
  };
}

function describeEnv() {
  const e = R.env;
  const g = glInfo(glDeck);
  e.renderer = g.renderer;
  e.software = /llvmpipe|swiftshader|softpipe|software|lavapipe/i.test(g.renderer);
  e.glTracks = g;
  if (glMap && glMap !== glDeck) e.glMap = glInfo(glMap);
  e.userAgent = navigator.userAgent;
  e.brands = navigator.userAgentData ? navigator.userAgentData.brands : null;
  e.window = [window.innerWidth, window.innerHeight];
  e.devicePixelRatio = window.devicePixelRatio;
  e.canvases = H.canvases().map(c => ({css: [c.clientWidth, c.clientHeight], px: [c.width, c.height]}));
  e.canvasPx = e.canvases.map(c => c.px.join('x')).join('+');
  e.crossOriginIsolated = window.crossOriginIsolated;
  e.hardwareConcurrency = navigator.hardwareConcurrency;
  e.visibility = document.visibilityState;
  $('env').innerHTML = `<b>${g.renderer}</b><br>${navigator.userAgent}<br>canvas ${e.canvasPx} px, window ${e.window.join('x')}, devicePixelRatio ${e.devicePixelRatio}, MSAA samples ${g.samples}` +
    `<br>deck.gl ${R.versions.deck}, MapLibre GL JS ${R.versions.maplibre}, Arrow JS ${R.versions.arrow}`;
  if (e.software) $('software').textContent = 'SOFTWARE RENDERING: these numbers say nothing about a GPU.';
}

async function measureRafBaseline() {
  // Animation-frame rate with nothing to draw: tells whether frame intervals are capped by a display rate.
  // A style change per frame, so the compositor has something to present.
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

// ---------------------------------------------------------------- state helpers
let current = FULL;
function setState(st) { current = st; H.setLayers([makeLayer(st)]); }
async function settle(n = 3) { for (let i = 0; i < n; i++) { H.setLayers([makeLayer(current)]); await raf(); } await raf(); }

async function capture() {
  const p = new Promise(res => { M.capture = res; });
  H.setLayers([makeLayer(current)]);
  if (H.map && P.host === 'interleaved') H.map.triggerRepaint();
  return withTimeout(p, 60000, 'capture');
}
async function coverage(st) {
  // Fraction of canvas pixels that differ between "this state" and "everything filtered out".
  const keep = current;
  setState(st); await settle();
  const a = await capture();
  if (!P.filter) { setState(keep); return {pixels: null, note: 'no filter extension: no empty reference'}; }
  setState(NOTHING); await settle();
  const b = await capture();
  setState(keep); await settle(2);
  let n = 0;
  const A = a.buf, B = b.buf;
  for (let i = 0; i < A.length; i += 4) {
    if (Math.abs(A[i] - B[i]) + Math.abs(A[i + 1] - B[i + 1]) + Math.abs(A[i + 2] - B[i + 2]) + Math.abs(A[i + 3] - B[i + 3]) > 6) n++;
  }
  return {pixels: n, fraction: r2(100 * n / (a.w * a.h)) / 100, canvas: [a.w, a.h]};
}

async function shot(name) {
  $('label').textContent = labelText(name);
  await settle(2);
  const full = `${P.tag ? P.tag + '__' : ''}${P.data}${P.rep > 1 ? 'x' + P.rep : ''}__${P.host}__${name}`;
  try {
    if (typeof window.__benchShot === 'function') {
      await window.__benchShot(full);
    } else if (P.shots === 'inpage') {
      await inpageShot(full);
    }
  } catch (e) { fail(e); }
}
async function inpageShot(full) {
  const W = window.innerWidth, Ht = window.innerHeight;
  const c = document.createElement('canvas');
  c.width = W; c.height = Ht;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#0d1117'; ctx.fillRect(0, 0, W, Ht);
  if (H.map) {
    // MapLibre does not preserve its drawing buffer: copy it inside a render event.
    await new Promise(res => { H.map.once('render', () => { ctx.drawImage(H.map.getCanvas(), 0, 0, W, Ht); res(); }); H.map.triggerRepaint(); });
  }
  if (P.host !== 'interleaved') {
    const dc = H.canvases()[H.canvases().length - 1];
    ctx.drawImage(dc, 0, 0, W, Ht);
  }
  ctx.fillStyle = 'rgba(13,17,23,.8)'; ctx.fillRect(0, Ht - 22, W, 22);
  ctx.fillStyle = '#c9d1d9'; ctx.font = '12px monospace'; ctx.fillText($('label').textContent, 6, Ht - 7);
  const blob = await new Promise(res => c.toBlob(res, 'image/png'));
  await fetch(`shot?name=${encodeURIComponent(full)}`, {method: 'POST', body: blob});
}

// ---------------------------------------------------------------- scenarios
const zoomPath = u => {
  // u: 0 -> 1 -> 0 over the scenario; ease in and out; centre moves so that the hub stays ahead.
  const k = u < 0.5 ? u * 2 : (1 - u) * 2;
  const s = k * k * (3 - 2 * k);
  const zoom = COUNTRY.zoom + (HUB.zoom - COUNTRY.zoom) * s;
  const f0 = Math.pow(2, COUNTRY.zoom - zoom), f1 = Math.pow(2, COUNTRY.zoom - HUB.zoom);
  const wgt = (f0 - f1) / (1 - f1);
  return {lon: HUB.lon + (COUNTRY.lon - HUB.lon) * wgt, lat: HUB.lat + (COUNTRY.lat - HUB.lat) * wgt, zoom};
};
const s3State = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], [-1e7, 1e7]], cats: ALL_CATS}; };
const s4State = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], S4_ALT], cats: S4_CATS}; };

const SCN = {
  async S1() {
    setState(FULL); H.setCamera(COUNTRY); await settle(6);
    const r = await runTimed(P.durS1 * 1000, () => H.setLayers([makeLayer(FULL)]));
    r.what = 'static country view, full day, redraw forced every animation frame';
    r.coverage = await coverage(FULL);
    await shot('S1');
    return r;
  },
  async S2() {
    setState(FULL); H.setCamera(COUNTRY); await settle(6);
    // Camera only: layer props stay untouched, as in a real pan. (Changing layers and camera in the
    // same frame makes the overlaid host draw the tracks twice per frame; S6 measures that.)
    const r = await runTimed(P.dur * 1000, u => H.setCamera(zoomPath(u)));
    r.what = `pan and zoom, country view (zoom ${COUNTRY.zoom}) into Frankfurt (zoom ${HUB.zoom}) and back`;
    H.setCamera(zoomPath(0.5)); await settle(6);
    if (H.map) await withTimeout(new Promise(res => (H.map.areTilesLoaded() ? res() : H.map.once('idle', res))), 5000, 'tiles').catch(() => {});
    await shot('S2');
    H.setCamera(COUNTRY); await settle(4);
    return r;
  },
  async S3() {
    H.setCamera(COUNTRY); setState(s3State(0)); await settle(6);
    const r = await runTimed(P.dur * 1000, u => setState(s3State(u)));
    r.what = '30-minute window swept across the day by GPU filter on per-vertex time, country view';
    r.coverage = await coverage(s3State(0.5));
    setState(s3State(0.5));
    await shot('S3');
    return r;
  },
  async S4() {
    H.setCamera(COUNTRY); setState(s4State(0)); await settle(6);
    const r = await runTimed(P.dur * 1000, u => setState(s4State(u)));
    r.what = `as S3 plus altitude band ${S4_ALT.join('-')} ft and categories ${S4_CATS.join(',')}`;
    r.coverage = await coverage(s4State(0.5));
    setState(s4State(0.5));
    // Check that the category filter keeps the right flights: everything pickable must be category 1 or 2.
    if (P.pick) {
      await settle(3);
      const seen = {};
      let bad = 0, hits = 0;
      for (const p of pickPoints()) {
        const info = H.pick({x: p[0], y: p[1], radius: 12});
        if (info && info.index >= 0) { hits++; const c = D.cat[info.index % D.cat.length]; seen[c] = (seen[c] || 0) + 1; if (!S4_CATS.includes(c)) bad++; }
      }
      r.category_check = {picks_hit: hits, categories_seen: seen, wrong_category: bad};
    }
    await shot('S4');
    return r;
  },
  async S7() {
    // Flight filter changed on every frame: rewrite the per-flight texture (as when typing in a search box).
    H.setCamera(COUNTRY); setState(FULL); await settle(6);
    const r = await runTimed(P.dur * 1000, u => { const k = Math.floor(u * 10) % 10; D.style = D.styleFor(f => f % 10 === k); setState(FULL); });
    D.style = D.styleFor(f => f % 10 === 3); setState(FULL); await settle(3);
    let bad = 0, hits = 0;
    for (const p of pickPoints()) { const i = H.pick({x: p[0], y: p[1], radius: 12}); if (i && i.index >= 0) { hits++; if (i.index % 10 !== 3) bad++; } }
    r.what = 'one flight in ten visible, a different tenth on each step; style texture rewritten every frame'; r.flight_check = {hits, wrong_flight: bad};
    await shot('S7'); D.style = D.styleFor(() => true); setState(FULL); await settle(2);
    return r;
  },
  async S8() {
    // Pick identity: show one flight at a time, project one of its points to the screen, pick there, compare the flight.
    H.setCamera(COUNTRY); setState(FULL); await settle(6);
    const d = H.deckInstance(), T = D.track, res = {tested: 0, right: 0, wrong: 0, missed: 0, offscreen: 0, misses: []};
    for (let k = 0; k < 60; k++) {
      const f = Math.floor((k + 0.5) * D.nFlights / 60), a = D.offsets[f], z = D.offsets[f + 1]; if (z - a < 3) continue;
      const i = (a + z) >> 1, vp = d.getViewports()[0];
      const p = vp.project([T.xyz[3 * i], T.xyz[3 * i + 1], T.xyz[3 * i + 2] * P.zscale]);
      if (p[0] < 5 || p[1] < 5 || p[0] > window.innerWidth - 5 || p[1] > window.innerHeight - 5) { res.offscreen++; continue; }
      D.style = D.styleFor(g => g === f); setState(FULL); await settle(2);
      const o = H.pick({x: p[0], y: p[1], radius: 3}); res.tested++;
      if (o && o.index === f) res.right++; else if (o && o.index >= 0) res.wrong++; else { res.missed++; res.misses.push([f, Math.round(p[0]), Math.round(p[1])]); }
    }
    D.style = D.styleFor(() => true); setState(FULL); await settle(3); await shot('S8');
    return {what: 'pick identity', pick_identity: res};
  },
  async S6() {
    H.setCamera(COUNTRY); setState(s3State(0)); await settle(6);
    const r = await runTimed(P.dur * 1000, u => { H.setCamera(zoomPath(u)); setState(s3State(u)); });
    r.what = 'extra: S2 camera path and S3 time sweep at the same time (playback while zooming)';
    H.setCamera(COUNTRY); setState(FULL); await settle(4);
    return r;
  },
  async S5() {
    H.setCamera(COUNTRY); setState(FULL); await settle(6);
    if (!P.pick) return {skipped: 'layer is not pickable (pick=0)'};
    const pts = pickPoints();
    H.pick({x: pts[0][0], y: pts[0][1], radius: 3}); // first pick creates the picking framebuffer
    const times = [], hits = [];
    for (const p of pts) {
      const t = now();
      const info = H.pick({x: p[0], y: p[1], radius: 3});
      times.push(now() - t);
      hits.push(info && info.index >= 0 ? info.index : -1);
    }
    const s = sortNum(times);
    const r = {
      what: '20 pickObject calls (radius 3 px) at fixed screen positions, country view, full day',
      picks: times.length,
      hit: hits.filter(i => i >= 0).length,
      pick_ms: {median: r2(pct(s, 0.5)), p95: r2(pct(s, 0.95)), min: r2(s[0]), max: r2(s[s.length - 1])},
      positions: pts,
      indices: hits
    };
    await shot('S5');
    return r;
  }
};

function pickPoints() {
  // 5 x 4 grid over the part of the window the data box covers at the country view.
  const W = window.innerWidth, Ht = window.innerHeight, pts = [];
  for (const fy of [0.2, 0.4, 0.6, 0.8]) for (const fx of [-0.14, -0.07, 0, 0.07, 0.14]) pts.push([Math.round(W * (0.5 + fx)), Math.round(Ht * fy)]);
  return pts;
}

// ---------------------------------------------------------------- memory and layer facts
function memSnapshot(label) {
  const m = {};
  if (performance.memory) { m.usedJSHeapSize = performance.memory.usedJSHeapSize; m.totalJSHeapSize = performance.memory.totalJSHeapSize; }
  try {
    const dm = H.deck && H.deck.metrics;
    if (dm) for (const k of ['gpuMemory', 'bufferMemory', 'textureMemory', 'renderbufferMemory']) if (dm[k] !== undefined) m['deck_' + k] = dm[k];
  } catch (e) { /* metrics are optional */ }
  R.memory[label] = m;
}
function layerFacts() {
  try {
    const layer = H.deck.props.layers.length && H.deck.layerManager.getLayers().find(l => l.id === 'tracks');
    if (!layer) return;
    const attrs = layer.getAttributeManager().getAttributes();
    const out = {};
    let total = 0;
    for (const [k, a] of Object.entries(attrs)) {
      const bytes = a.buffer && a.buffer.byteLength ? a.buffer.byteLength : 0;
      const constant = Boolean(a.state && a.state.constant);
      out[k] = {size: a.size, type: a.getAccessor ? a.getAccessor().type : (a.settings && a.settings.type), constant, gpu_bytes: constant ? 0 : bytes};
      if (!constant) total += bytes;
    }
    R.load.layer_attributes = out;
    R.load.gpu_buffer_bytes = total;
    R.load.gpu_bytes_per_vertex = r2(total / D.nv);
    const model = layer.getModels()[0];
    const sl = model && model.pipeline && model.pipeline.shaderLayout;
    if (sl && sl.attributes) R.load.shader_attributes = {count: sl.attributes.length, names: sl.attributes.map(a => a.name)};
  } catch (e) { log('layerFacts: ' + e); }
}

// ---------------------------------------------------------------- category-key trap check
async function trapCheck() {
  // With a binary category attribute, DataFilterExtension still maps the values in
  // filterCategories to bit positions in order of first use. If the first list drawn is not
  // 0,1,2,... in order, the bits no longer match the raw codes in the buffer.
  const out = {};
  const count = async (cats, first) => {
    // fresh layer id so the category map starts empty
    const id = 'trap-' + Math.random().toString(36).slice(2);
    const mk = c => new PathLayer({...makeLayer({range: FULL.range, cats: c}).props, id, data: D.data});
    H.setLayers([mk(first)]); await frames(4);
    H.setLayers([mk(cats)]); await frames(4);
    const seen = {};
    for (const p of pickPoints()) {
      const info = H.pick({x: p[0], y: p[1], radius: 12});
      if (info && info.index >= 0) { const c = D.cat[info.index % D.cat.length]; seen[c] = (seen[c] || 0) + 1; }
    }
    H.setLayers([]); await frames(3);
    return seen;
  };
  out.identity_first_then_cat2 = await count([2], ALL_CATS); // expected: only category 2 picked
  out.cat2_first = await count([2], [2]); // if the trap is real: category 0 is picked instead of 2
  R.checks.category_trap = out;
  log('category trap: ' + JSON.stringify(out));
}

// ---------------------------------------------------------------- main
function renderTable() {
  const rows = Object.entries(R.scenarios).map(([k, s]) => {
    if (s.error || s.skipped) return `<tr><td>${k}</td><td colspan="6" class="bad">${s.error || s.skipped}</td></tr>`;
    if (k === 'S8') return `<tr><td>S8</td><td colspan="6">${JSON.stringify(s.pick_identity)}</td></tr>`;
    if (k === 'S5') return `<tr><td>S5</td><td colspan="6">pick median ${s.pick_ms.median} ms, p95 ${s.pick_ms.p95} ms, ${s.hit}/${s.picks} hit</td></tr>`;
    const capped = R.env.frameCapHz && s.fps_median > 0.93 * R.env.frameCapHz;
    const cls = s.fps_median >= 30 ? 'ok' : 'bad';
    return `<tr><td>${k}</td><td>${s.frames}</td><td class="${cls}">${s.fps_median}${capped ? ' (cap)' : ''}</td><td>${s.fps_p5}</td><td>${s.work_ms.median}</td><td>${s.fps_from_work_median}</td><td>${s.coverage && s.coverage.fraction != null ? (100 * s.coverage.fraction).toFixed(1) + '%' : ''}</td></tr>`;
  });
  $('table').innerHTML = `<table><tr><th>scenario</th><th>frames</th><th>fps median</th><th>fps p5</th><th>draw ms median</th><th>1000/draw ms</th><th>pixels drawn</th></tr>${rows.join('')}</table>` +
    (R.load.vertices ? `<div>${R.load.flights} flights, ${R.load.vertices} vertices; fetch ${R.load.fetch_ms} ms, parse ${R.load.parse_ms} ms, glue ${R.load.glue_ms} ms, first frame ${R.load.first_frame_ms} ms</div>` : '') +
    `<div>fps median/p5: from requestAnimationFrame spacing${R.env.frameCapHz ? `, capped at ${R.env.frameCapHz} Hz here; "(cap)" means the real limit is the 1000/draw ms column` : ' (uncapped)'}. draw ms: deck.gl/MapLibre draw${P.sync ? ' closed by gl.finish()' : ', not GPU-synchronised (sync=0)'}.</div>`;
}

async function populateForm() {
  $('f_host').value = P.host;
  $('f_scn').value = P.scenarios.join(',');
  try {
    const ds = await (await fetch('datasets.json')).json();
    $('f_data').innerHTML = ds.map(d => `<option value="${d.name}">${d.name} (${(d.bytes / 20e6).toFixed(1)}M)</option>`).join('');
    $('f_data').value = P.data;
  } catch (e) { $('f_data').innerHTML = `<option>${P.data}</option>`; }
  $('form').addEventListener('submit', ev => {
    ev.preventDefault();
    const q = new URLSearchParams(location.search);
    q.set('data', $('f_data').value); q.set('host', $('f_host').value); q.set('scenarios', $('f_scn').value); q.set('autorun', '1');
    location.search = q.toString();
  });
}

async function finishRun() {
  R.finished = new Date().toISOString();
  renderTable();
  const blob = new Blob([JSON.stringify(R, null, 1)], {type: 'application/json'});
  const a = $('dl');
  a.href = URL.createObjectURL(blob);
  a.download = `bench__${P.tag ? P.tag + '__' : ''}${P.data}__${P.host}.json`;
  a.style.display = '';
  if (P.post) {
    try {
      await fetch(`result?name=${encodeURIComponent(`${P.data}${P.rep > 1 ? 'x' + P.rep : ''}__${P.host}`)}${P.tag ? '&dir=' + encodeURIComponent(P.tag) : ''}`, {method: 'POST', body: blob});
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
    status('first draw');
    const t = now();
    setState(FULL);
    // First frame: attribute generation in deck.gl, buffer upload, shader compile; closed by gl.finish().
    const d0 = M.draws;
    const drawn = () => M.draws > d0 && H.deck.layerManager.getLayers().some(l => l.id === 'tracks');
    while (!drawn()) { await raf(); if (now() - t > 180000) throw new Error('first frame did not arrive in 180 s'); if (M.lost) throw new Error('webgl context lost during first draw'); }
    await settle(2);
    finishGL(glDeck);
    R.load.first_frame_ms = r2(now() - t);
    describeEnv(); // again: canvases have their final size now
    R.load.gl_error_after_load = glDeck.getError();
    R.load.total_ms = r2(R.load.fetch_ms + R.load.parse_ms + R.load.glue_ms + R.load.first_frame_ms);
    layerFacts();
    memSnapshot('after_load');
    log(`first frame ${R.load.first_frame_ms} ms; GPU buffers ${(R.load.gpu_buffer_bytes / 1e6 || 0).toFixed(1)} MB; shader attributes ${R.load.shader_attributes ? R.load.shader_attributes.count : '?'} of ${R.env.glTracks.maxVertexAttribs}`);
    renderTable();
    status('ready');
    if (P.trap) { await trapCheck(); await finishRun(); return; }
    if (!P.autorun) { status('ready (interactive). Press Run to measure.'); window.__benchReady = true; return; }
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
    R.load.gl_error_after_run = M.lost ? 'context lost' : glDeck.getError();
    status('done');
  } catch (e) {
    fail(e);
    R.fatal = String(e);
    status('failed: ' + e);
  }
  await finishRun();
}

main();
