// CesiumJS 1.148.1 track-rendering benchmark. Same data, canvas, camera path, scenarios and frame
// meter as the bare deck.gl page (../bench/bench.js); the differences are listed in REPORT.md.
//
// URL parameters (all optional):
//   data=<name>        render file name without .arrow (see /datasets.json)          [synth_r2M_all_20s]
//   arm=c1|c1dyn|c2a|c2b|c2c|c3|c4|c4t|c4w                                               [c4]
//        c1    Entity API, one entity with a constant-position polyline per flight
//        c1dyn Entity API, positions through a CallbackProperty (re-evaluated every frame)
//        c2a   PolylineCollection, one Polyline per flight, one shared Material
//        c2b   one Primitive, one GeometryInstance(PolylineGeometry) per flight, per-instance colour
//        c2c   one Primitive, one GeometryInstance(SimplePolylineGeometry) per flight (GL lines)
//        c3    BufferPolylineCollection (experimental), float32 positions relative to a centre
//        c4    glTF LINES Model (gltf/<data>_<frame>.gltf, written by build_gltf.py) + CustomShader
//        c4t   the same chunks as a 3D Tiles tileset + CustomShader
//        c4w   glTF TRIANGLES Model (gltf/<data>_<frame>_wide.gltf): 4 vertices per segment, expanded to
//              w pixels in the CustomShader vertex stage (WebGL lines are 1 px only)
//   mode=3d|2d|cv      scene mode (2D and Columbus view use a WebMercatorProjection)   [3d]
//   scenarios=S1,S2,S3,S4,S5                                                          [all]
//   autorun=1          measure as soon as the data is drawn                           [0]
//   sync=1|0           gl.finish() + 1 px readPixels after every render               [1]
//   dur=<s>, durS1=<s> duration of S2..S4 and of S1                                   [10, 5]
//   alpha=<0..255>, w=<px>   track opacity and width (CSS px; GL-line arms are always 1 device px) [24, 1.5]
//   maxflights=<n>     use only the first n flights of the file                       [all]
//   oit=0|1            order-independent translucency (Cesium default is 1)           [0]
//   msaa=<n>           Scene msaaSamples (Cesium default is 4)                        [1]
//   aa=0|1             WebGL context antialias attribute (Cesium default is 1)        [0]
//   logdepth=0|1       logarithmic depth buffer (Cesium default is 1)                 [1]
//   globe=0|1          globe with a plain colour and no imagery / no globe at all     [1]
//   s3only=0|1         scene3DOnly (only meaningful for mode=3d)                      [1 when mode=3d]
//   frame=ecef|merc    c4/c4t: which glTF to load (merc is pre-projected, 2D/CV only) [ecef]
//   p2d=0|1            c4/c4t: Model projectTo2D                                       [1 when mode!=3d and frame=ecef]
//   vcull=0|1          c4/c4t: collapse filtered-out vertices in the vertex shader (no effect when p2d=1) [1]
//   async=0|1          c2b/c2c: build geometry in web workers                         [1]
//   pick=0|1           make tracks pickable                                           [1]
//   post=1, shots=inpage|off, tag=<text>   as in the deck.gl page

const Cesium = globalThis.Cesium;
const Arrow = globalThis.Arrow;

const Q = new URLSearchParams(location.search);
const num = (k, d) => (Q.has(k) && Q.get(k) !== '' && isFinite(+Q.get(k)) ? +Q.get(k) : d);
const flag = (k, d) => (Q.has(k) ? Q.get(k) === '1' : d);
const P = {
  data: Q.get('data') || 'synth_r2M_all_20s',
  arm: Q.get('arm') || 'c4',
  mode: Q.get('mode') || '3d',
  scenarios: (Q.get('scenarios') || 'S1,S2,S3,S4,S5').split(',').map(s => s.trim()).filter(Boolean),
  autorun: Q.get('autorun') === '1',
  sync: Q.get('sync') !== '0',
  dur: num('dur', 10),
  durS1: num('durS1', 5),
  alpha: num('alpha', 24),
  w: num('w', 1.5),
  maxflights: Math.floor(num('maxflights', 0)),
  oit: flag('oit', false),
  msaa: num('msaa', 1),
  aa: flag('aa', false),
  logdepth: flag('logdepth', true),
  globe: flag('globe', true),
  frame: Q.get('frame') === 'merc' ? 'merc' : 'ecef',
  vcull: flag('vcull', true),
  async: flag('async', true),
  pick: flag('pick', true),
  post: Q.get('post') === '1',
  shots: Q.get('shots') || 'off',
  tag: Q.get('tag') || '',
  unmin: Q.get('unmin') === '1'
};
P.s3only = flag('s3only', P.mode === '3d');
P.p2d = flag('p2d', P.mode !== '3d' && P.frame === 'ecef');

const COUNTRY = {lon: 10.5, lat: 51.44, zoom: 5.6};
const HUB = {lon: 8.5706, lat: 50.0333, zoom: 10.5}; // Frankfurt
const CENTER = {lon: 10.5, lat: 51.25}; // origin of the relative-to-centre coordinates (same as build_gltf.py)
const DAY = 86400;
const WINDOW = 1800;
const ALL_CATS = [0, 1, 2, 3, 4];
const FULL = {t: [-1, DAY + 1], a: [-1e7, 1e7], cats: ALL_CATS};
const NOTHING = {t: [-10, -5], a: [-1e7, 1e7], cats: ALL_CATS};
const S4_ALT = [10000, 30000];
const S4_CATS = [1, 2];
const MERC_WORLD = 2 * Math.PI * 6378137;

const $ = id => document.getElementById(id);
const now = () => performance.now();
const R = {
  params: P,
  url: location.href,
  started: new Date().toISOString(),
  versions: {cesium: Cesium.VERSION, arrow: '21.2.0'},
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
  R.errors.push(m.slice(0, 1500));
  log('ERROR ' + m);
}
window.addEventListener('error', e => fail(e.error || e.message));
window.addEventListener('unhandledrejection', e => fail(e.reason));
const status = s => { $('status').textContent = s; $('label').textContent = labelText(s); };
function labelText(s) {
  const e = R.env;
  return `Cesium ${Cesium.VERSION} ${P.arm} ${P.mode}${P.arm.startsWith('c4') ? ' ' + P.frame + (P.p2d ? ' projectTo2D' : '') : ''} | ${P.data}${P.maxflights ? ' first ' + P.maxflights + ' flights' : ''} | ${R.load.vertices ? (R.load.vertices / 1e6).toFixed(2) + 'M vertices' : ''} | ${s} | ${e.renderer || ''} | ${e.canvasPx || ''} dpr ${window.devicePixelRatio}`;
}

// ---------------------------------------------------------------- frame meter (as bench.js)
const M = {work: 0, draws: 0, capture: null, lost: false};
let gl = null;
let widget = null, scene = null, camera = null;
const px1 = new Uint8Array(4);

function finishGL() {
  if (!gl || !P.sync) return;
  gl.finish();
  gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px1);
}
function renderOnce() {
  const t = now();
  widget.render(); // clock tick (entities) + scene.render(), unconditionally: a full redraw every call
  finishGL();
  if (M.capture) {
    const cap = M.capture;
    M.capture = null;
    const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
    const buf = new Uint8Array(w * h * 4);
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
    cap({w, h, buf});
  }
  M.work = now() - t;
  M.draws++;
}

const sortNum = a => Float64Array.from(a).sort();
function pct(sorted, p) {
  if (!sorted.length) return null;
  const i = (sorted.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
}
const r2 = x => (x == null ? null : Math.round(x * 100) / 100);

function summarize(intervals, works, upd, elapsed) {
  const si = sortNum(intervals), sw = sortNum(works), su = sortNum(upd);
  const med = pct(si, 0.5), p95 = pct(si, 0.95);
  const wmed = pct(sw, 0.5), w95 = pct(sw, 0.95);
  return {
    frames: intervals.length,
    seconds: r2(elapsed / 1000),
    draws: works.length,
    // Frame rate from the spacing of requestAnimationFrame callbacks (what is actually displayed).
    fps_median: r2(1000 / med),
    fps_p5: r2(1000 / p95), // 5th-percentile fps = 95th-percentile frame interval
    fps_mean: r2(intervals.length / (elapsed / 1000)),
    interval_ms: {median: r2(med), p95: r2(p95), p99: r2(pct(si, 0.99)), max: r2(si[si.length - 1])},
    // Time inside widget.render(), closed by gl.finish() + 1 px readPixels when sync=1.
    work_ms: {median: r2(wmed), p95: r2(w95), max: r2(sw[sw.length - 1])},
    // Time spent in this page's own per-frame update (camera, uniforms, show flags) before the render.
    update_ms: {median: r2(pct(su, 0.5)), p95: r2(pct(su, 0.95)), max: r2(su[su.length - 1])},
    fps_from_work_median: wmed > 0 ? r2(1000 / wmed) : null,
    fps_from_work_p5: w95 > 0 ? r2(1000 / w95) : null
  };
}

const raf = () => new Promise(r => requestAnimationFrame(r));
const sleep = ms => new Promise(r => setTimeout(r, ms));
function withTimeout(p, ms, what) {
  return Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error('timeout: ' + what)), ms))]);
}

// Runs perFrame(u) and then one full render per animation frame for durationMs; records every frame.
function runTimed(durationMs, perFrame) {
  return new Promise(resolve => {
    const intervals = [], works = [], upd = [];
    let t0, last;
    function tick(t) {
      if (M.lost) return resolve({error: 'webgl context lost'});
      if (t0 === undefined) { t0 = t; last = t; } else { intervals.push(t - last); last = t; }
      const el = t - t0;
      if (el >= durationMs && intervals.length >= 2) return resolve(summarize(intervals, works, upd, el));
      try {
        const a = now();
        perFrame(Math.min(1, el / durationMs), el);
        upd.push(now() - a);
        renderOnce();
        works.push(M.work);
      } catch (e) {
        fail(e);
        return resolve({error: String(e)});
      }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}
async function settle(n = 3) { for (let i = 0; i < n; i++) { renderOnce(); await raf(); } }

// ---------------------------------------------------------------- data: Arrow -> typed arrays
const D = {};

function flatList(table, name) {
  const v = table.getChild(name);
  if (!v) throw new Error('missing column ' + name);
  if (v.data.length !== 1) throw new Error(`${name}: expected exactly one record batch, got ${v.data.length}`);
  return v.data[0];
}

async function loadArrow() {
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
  if (P.maxflights && P.maxflights < n) n = P.maxflights;
  const offsets = pd.valueOffsets.subarray(0, n + 1);
  const nv = offsets[n] - offsets[0];
  if (offsets[0] !== 0) throw new Error('offsets do not start at 0');
  D.xyz = pd.children[0].children[0].values.subarray(0, 3 * nv); // lon, lat, altitude m
  D.ts = flatList(table, 'timestamps').children[0].values.subarray(0, nv);
  D.alt = flatList(table, 'alt_ft').children[0].values.subarray(0, nv);
  D.cat = table.getChild('category').data[0].values.subarray(0, n);
  D.offsets = offsets; D.nFlights = n; D.nv = nv;
  L.parse_ms = r2(now() - t);
  flightSummary();
  L.flights = n; L.vertices = nv; L.segments = nv - n;
  log(`arrow: ${n} flights, ${nv} vertices; fetch ${L.fetch_ms} ms, parse ${L.parse_ms} ms`);
}

// Per-flight time span and altitude span, for the arms that can only show or hide whole flights.
function flightSummary() {
  const n = D.nFlights, o = D.offsets;
  const t0 = new Float32Array(n), t1 = new Float32Array(n), a0 = new Float32Array(n), a1 = new Float32Array(n);
  for (let f = 0; f < n; f++) {
    let lo = Infinity, hi = -Infinity;
    for (let i = o[f]; i < o[f + 1]; i++) { const a = D.alt[i]; if (a < lo) lo = a; if (a > hi) hi = a; }
    t0[f] = D.ts[o[f]]; t1[f] = D.ts[o[f + 1] - 1]; a0[f] = lo; a1[f] = hi;
  }
  D.ft0 = t0; D.ft1 = t1; D.fa0 = a0; D.fa1 = a1;
}

const WGS_A = 6378137, WGS_E2 = 6.69437999014e-3;
function ecefOf(lonDeg, latDeg, h) {
  const lon = lonDeg * Math.PI / 180, lat = latDeg * Math.PI / 180;
  const s = Math.sin(lat), c = Math.cos(lat), nn = WGS_A / Math.sqrt(1 - WGS_E2 * s * s);
  return [(nn + h) * c * Math.cos(lon), (nn + h) * c * Math.sin(lon), (nn * (1 - WGS_E2) + h) * s];
}
// float32 earth-centred coordinates relative to the centre of the box (for c3)
function ecefRelative() {
  const nv = D.nv, xyz = D.xyz, out = new Float32Array(3 * nv);
  const [cx, cy, cz] = ecefOf(CENTER.lon, CENTER.lat, 0);
  const k = Math.PI / 180;
  for (let i = 0, j = 0; i < nv; i++, j += 3) {
    const lon = xyz[j] * k, lat = xyz[j + 1] * k, h = xyz[j + 2];
    const s = Math.sin(lat), c = Math.cos(lat), nn = WGS_A / Math.sqrt(1 - WGS_E2 * s * s);
    out[j] = (nn + h) * c * Math.cos(lon) - cx;
    out[j + 1] = (nn + h) * c * Math.sin(lon) - cy;
    out[j + 2] = (nn * (1 - WGS_E2) + h) * s - cz;
  }
  return out;
}
// one Array<Cartesian3> per flight (what the Entity, PolylineCollection and Geometry APIs take)
function cartesianPerFlight() {
  const out = new Array(D.nFlights), o = D.offsets;
  for (let f = 0; f < D.nFlights; f++) out[f] = Cesium.Cartesian3.fromDegreesArrayHeights(D.xyz.subarray(3 * o[f], 3 * o[f + 1]));
  return out;
}

// ---------------------------------------------------------------- Cesium host
function setupCesium() {
  const mode = {'3d': Cesium.SceneMode.SCENE3D, '2d': Cesium.SceneMode.SCENE2D, cv: Cesium.SceneMode.COLUMBUS_VIEW}[P.mode];
  if (mode === undefined) throw new Error('unknown mode ' + P.mode);
  widget = new Cesium.CesiumWidget('stage', {
    baseLayer: false, // no imagery, no outside requests
    globe: P.globe ? undefined : false,
    skyBox: false,
    skyAtmosphere: false,
    sceneMode: mode,
    scene3DOnly: P.mode === '3d' && P.s3only,
    mapProjection: new Cesium.WebMercatorProjection(),
    orderIndependentTranslucency: P.oit,
    useDefaultRenderLoop: false,
    useBrowserRecommendedResolution: false, // render at devicePixelRatio
    showRenderLoopErrors: false,
    msaaSamples: P.msaa,
    creditContainer: $('credits'),
    contextOptions: {webgl: {antialias: P.aa, powerPreference: 'high-performance'}}
  });
  scene = widget.scene; camera = scene.camera;
  gl = scene.context._gl;
  scene.backgroundColor = Cesium.Color.fromCssColorString('#0d1117');
  scene.logarithmicDepthBuffer = P.logdepth;
  scene.highDynamicRange = false;
  scene.fog.enabled = false;
  if (scene.sun) scene.sun.show = false;
  if (scene.moon) scene.moon.show = false;
  if (scene.postProcessStages && scene.postProcessStages.fxaa) scene.postProcessStages.fxaa.enabled = false;
  if (scene.globe) {
    scene.globe.baseColor = Cesium.Color.fromCssColorString('#161b22');
    scene.globe.showGroundAtmosphere = false;
    scene.globe.enableLighting = false;
  }
  scene.renderError.addEventListener((s, e) => fail('renderError: ' + ((e && e.stack) || e)));
  widget.canvas.addEventListener('webglcontextlost', () => { M.lost = true; fail('webglcontextlost'); });
  widget.resize();
  setCamera(COUNTRY);
  describeEnv();
}

// Camera equivalent to a MapLibre / deck.gl MapView at (lon, lat, zoom): the window shows the same
// east-west extent at the centre latitude. 2D: orthographic, exact. Columbus view and 3D: 60 degree
// perspective looking straight down, exact at the centre of the window.
function setCamera(c) {
  const mpp = MERC_WORLD / (512 * Math.pow(2, c.zoom)); // projected metres per CSS pixel
  const widthProj = window.innerWidth * mpp;
  const down = {heading: 0, pitch: -Math.PI / 2, roll: 0};
  if (P.mode === '2d') {
    camera.setView({destination: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, widthProj)}); // 2D: frustum width = height
  } else {
    const fov = camera.frustum.fov || Math.PI / 3;
    const half = Math.tan(fov / 2);
    const w = P.mode === 'cv' ? widthProj : widthProj * Math.cos(c.lat * Math.PI / 180);
    camera.setView({destination: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, w / (2 * half)), orientation: down});
  }
}

function glInfo() {
  const e = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    vendor: e ? gl.getParameter(e.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    version: gl.getParameter(gl.VERSION),
    maxVertexAttribs: gl.getParameter(gl.MAX_VERTEX_ATTRIBS),
    maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE),
    samples: gl.getParameter(gl.SAMPLES),
    lineWidthRange: Array.from(gl.getParameter(gl.ALIASED_LINE_WIDTH_RANGE)),
    contextAttributes: gl.getContextAttributes(),
    drawingBuffer: [gl.drawingBufferWidth, gl.drawingBufferHeight]
  };
}
function describeEnv() {
  const e = R.env, g = glInfo(), c = widget.canvas;
  e.renderer = g.renderer;
  e.software = /llvmpipe|swiftshader|softpipe|software|lavapipe/i.test(g.renderer);
  e.gl = g;
  e.userAgent = navigator.userAgent;
  e.brands = navigator.userAgentData ? navigator.userAgentData.brands : null;
  e.window = [window.innerWidth, window.innerHeight];
  e.devicePixelRatio = window.devicePixelRatio;
  e.canvases = [{css: [c.clientWidth, c.clientHeight], px: [c.width, c.height]}];
  e.canvasPx = `${c.width}x${c.height}`;
  e.crossOriginIsolated = window.crossOriginIsolated;
  e.hardwareConcurrency = navigator.hardwareConcurrency;
  e.visibility = document.visibilityState;
  e.cesium = {
    webgl2: scene.context.webgl2, sceneMode: P.mode, msaaSamples: scene.msaaSamples, oit: scene.orderIndependentTranslucency,
    logarithmicDepthBuffer: scene.logarithmicDepthBuffer, scene3DOnly: scene.scene3DOnly, globe: Boolean(scene.globe),
    mapProjection: 'WebMercatorProjection', frustum: camera.frustum.constructor.name
  };
  $('env').innerHTML = `<b>${g.renderer}</b><br>${navigator.userAgent}<br>canvas ${e.canvasPx} px, window ${e.window.join('x')}, devicePixelRatio ${e.devicePixelRatio}, MSAA samples ${g.samples}` +
    `<br>CesiumJS ${Cesium.VERSION}, arm ${P.arm}, mode ${P.mode}, Arrow JS ${R.versions.arrow}`;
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

// ---------------------------------------------------------------- arms
// Every arm returns {setState(st), filter: 'gpu-vertex' | 'flight-show', pickIndex(picked), ...}.
const color = () => new Cesium.Color(90 / 255, 200 / 255, 1, P.alpha / 255);
const lineWidth = () => P.w * window.devicePixelRatio;
const centerCartesian = () => Cesium.Cartesian3.fromDegrees(CENTER.lon, CENTER.lat, 0);

// Show or hide whole flights: a flight is shown when its time span intersects the window, its
// altitude span intersects the band and its category is selected. Only changed flights are touched.
function flightFilter(setShow) {
  const n = D.nFlights, vis = new Uint8Array(n).fill(1);
  return st => {
    let mask = 0, changed = 0;
    for (const c of st.cats) mask |= 1 << c;
    const {ft0, ft1, fa0, fa1, cat} = D;
    for (let f = 0; f < n; f++) {
      const want = ft1[f] >= st.t[0] && ft0[f] <= st.t[1] && fa1[f] >= st.a[0] && fa0[f] <= st.a[1] && ((mask >> cat[f]) & 1) ? 1 : 0;
      if (want !== vis[f]) { vis[f] = want; setShow(f, want === 1); changed++; }
    }
    return changed;
  };
}

async function waitFor(cond, what, ms = 600000) {
  const t = now();
  while (!cond()) {
    renderOnce();
    await raf();
    if (M.lost) throw new Error('webgl context lost while waiting for ' + what);
    if (now() - t > ms) throw new Error(`timeout (${ms / 1000} s) waiting for ${what}`);
  }
}

const ARMS = {
  async c1(dynamic) {
    await loadArrow();
    const L = R.load;
    let t = now();
    const cart = cartesianPerFlight();
    L.prep_ms = r2(now() - t);
    t = now();
    const ents = new Array(D.nFlights), col = color(), wpx = lineWidth();
    widget.entities.suspendEvents();
    for (let f = 0; f < D.nFlights; f++) {
      const pos = cart[f];
      ents[f] = widget.entities.add({
        id: 'f' + f,
        polyline: {positions: dynamic ? new Cesium.CallbackProperty(() => pos, false) : pos, width: wpx, material: col, arcType: Cesium.ArcType.NONE}
      });
    }
    widget.entities.resumeEvents();
    L.build_ms = r2(now() - t);
    t = now();
    await waitFor(() => widget.dataSourceDisplay.ready && scene.frameState.commandList.length > 0, 'entity visualizers', 900000);
    await settle(3);
    L.first_frame_ms = r2(now() - t);
    return {
      filter: 'flight-show', api: 'entity.show',
      setState: flightFilter((f, on) => { ents[f].show = on; }),
      pickIndex: p => (p && p.id && typeof p.id.id === 'string' ? +p.id.id.slice(1) : p ? -2 : -1)
    };
  },
  c1dyn() { return ARMS.c1(true); },

  async c2a() {
    await loadArrow();
    const L = R.load;
    let t = now();
    const cart = cartesianPerFlight();
    L.prep_ms = r2(now() - t);
    t = now();
    const pc = new Cesium.PolylineCollection();
    const material = Cesium.Material.fromType('Color', {color: color()});
    const pls = new Array(D.nFlights), wpx = lineWidth();
    for (let f = 0; f < D.nFlights; f++) pls[f] = pc.add({positions: cart[f], width: wpx, material, id: f});
    L.build_ms = r2(now() - t);
    t = now();
    scene.primitives.add(pc);
    await settle(3);
    L.first_frame_ms = r2(now() - t);
    return {
      filter: 'flight-show', api: 'Polyline.show',
      setState: flightFilter((f, on) => { pls[f].show = on; }),
      pickIndex: p => (p && typeof p.id === 'number' ? p.id : p ? -2 : -1)
    };
  },

  async c2geom(simple) {
    await loadArrow();
    const L = R.load;
    let t = now();
    const cart = cartesianPerFlight();
    L.prep_ms = r2(now() - t);
    t = now();
    const inst = new Array(D.nFlights), wpx = lineWidth(), col = color();
    for (let f = 0; f < D.nFlights; f++) {
      inst[f] = new Cesium.GeometryInstance({
        id: f,
        geometry: simple
          ? new Cesium.SimplePolylineGeometry({positions: cart[f], arcType: Cesium.ArcType.NONE})
          : new Cesium.PolylineGeometry({positions: cart[f], width: wpx, arcType: Cesium.ArcType.NONE, vertexFormat: Cesium.PolylineColorAppearance.VERTEX_FORMAT}),
        attributes: {color: Cesium.ColorGeometryInstanceAttribute.fromColor(col), show: new Cesium.ShowGeometryInstanceAttribute(true)}
      });
    }
    const prim = new Cesium.Primitive({
      geometryInstances: inst,
      appearance: simple ? new Cesium.PerInstanceColorAppearance({flat: true, translucent: true}) : new Cesium.PolylineColorAppearance({translucent: true}),
      asynchronous: P.async,
      allowPicking: P.pick,
      releaseGeometryInstances: true,
      cull: false
    });
    L.build_ms = r2(now() - t);
    t = now();
    scene.primitives.add(prim);
    await waitFor(() => prim.ready, 'Primitive geometry', 900000);
    await settle(3);
    L.first_frame_ms = r2(now() - t); // geometry processing (workers when async=1) + combine + upload + first draw
    const attrs = new Array(D.nFlights);
    t = now();
    for (let f = 0; f < D.nFlights; f++) attrs[f] = prim.getGeometryInstanceAttributes(f);
    L.instance_attribute_lookup_ms = r2(now() - t);
    const SHOW = [Cesium.ShowGeometryInstanceAttribute.toValue(false), Cesium.ShowGeometryInstanceAttribute.toValue(true)];
    return {
      filter: 'flight-show', api: 'per-instance show attribute',
      setState: flightFilter((f, on) => { attrs[f].show = SHOW[on ? 1 : 0]; }),
      pickIndex: p => (p && typeof p.id === 'number' ? p.id : p ? -2 : -1)
    };
  },
  c2b() { return ARMS.c2geom(false); },
  c2c() { return ARMS.c2geom(true); },

  async c3() {
    if (!Cesium.BufferPolylineCollection) throw new Error('this Cesium build has no BufferPolylineCollection');
    await loadArrow();
    const L = R.load;
    let t = now();
    const rel = ecefRelative();
    L.prep_ms = r2(now() - t);
    t = now();
    const centre = centerCartesian();
    const colArgs = {
      primitiveCountMax: D.nFlights, vertexCountMax: D.nv,
      positionDatatype: Cesium.ComponentDatatype.FLOAT,
      modelMatrix: Cesium.Matrix4.fromTranslation(centre),
      boundingVolume: new Cesium.BoundingSphere(centre, 800000),
      allowPicking: P.pick,
      blendOption: Cesium.BlendOption.TRANSLUCENT
    };
    const bc = new Cesium.BufferPolylineCollection(colArgs);
    const mat = new Cesium.BufferPolylineMaterial({color: color(), width: lineWidth()});
    const pl = new Cesium.BufferPolyline(), o = D.offsets, opt = {positions: null, material: mat, featureId: 0};
    for (let f = 0; f < D.nFlights; f++) { opt.positions = rel.subarray(3 * o[f], 3 * o[f + 1]); opt.featureId = f; bc.add(opt, pl); }
    L.build_ms = r2(now() - t);
    t = now();
    scene.primitives.add(bc);
    await settle(3);
    L.first_frame_ms = r2(now() - t);
    L.collection_byteLength = bc.byteLength;
    return {
      filter: 'flight-show', api: 'BufferPolyline.show',
      setState: flightFilter((f, on) => { bc.get(f, pl); pl.show = on; }),
      pickIndex: p => {
        if (!p) return -1;
        if (typeof p.index === 'number') return p.index; // default pick object: {collection, index, primitive}
        return -2;
      }
    };
  },

  async c4(tiles, wide) {
    const L = R.load;
    const name = Q.get("gltf") || `${P.data}_${P.frame}${wide ? '_wide' : ''}`;
    const meta = await (await fetch(`gltf/${name}.meta.json`)).json();
    L.gltf = meta;
    L.flights = meta.flights; L.vertices = meta.vertices; L.segments = meta.segments;
    D.nFlights = meta.flights; D.nv = meta.vertices;
    const tr = new Cesium.Cartesian2(FULL.t[0], FULL.t[1]), ar = new Cesium.Cartesian2(FULL.a[0], FULL.a[1]);
    const vcull = P.vcull && !P.p2d;
    const shader = new Cesium.CustomShader({
      lightingModel: Cesium.LightingModel.UNLIT,
      translucencyMode: Cesium.CustomShaderTranslucencyMode.TRANSLUCENT,
      uniforms: {
        u_trange: {type: Cesium.UniformType.VEC2, value: tr},
        u_arange: {type: Cesium.UniformType.VEC2, value: ar},
        u_catmask: {type: Cesium.UniformType.INT, value: 31},
        u_color: {type: Cesium.UniformType.VEC4, value: new Cesium.Cartesian4(90 / 255, 200 / 255, 1, P.alpha / 255)},
        u_width: {type: Cesium.UniformType.FLOAT, value: lineWidth()}
      },
      varyings: {v_keep: Cesium.VaryingType.FLOAT},
      vertexShaderText: `
        void vertexMain(VertexInput vsInput, inout czm_modelVertexOutput vsOutput) {
          float t = vsInput.attributes.t_sec;
          float alt = vsInput.attributes.alt_ft;
          int c = int(vsInput.attributes.cat + 0.5);
          bool keep = t >= u_trange.x && t <= u_trange.y && alt >= u_arange.x && alt <= u_arange.y && ((u_catmask >> c) & 1) == 1;
          v_keep = keep ? 1.0 : 0.0;
          ${wide ? `
          // pixel-wide line: move this corner sideways, perpendicular to the segment on screen
          vec3 p = vsInput.attributes.positionMC;
          vec4 pe = czm_modelView * vec4(p, 1.0);
          vec4 qe = czm_modelView * vec4(vsInput.attributes.other, 1.0);
          vec4 pc = czm_projection * pe;
          vec4 qc = czm_projection * qe;
          vec2 d = (qc.xy / qc.w - pc.xy / pc.w) * czm_viewport.zw;
          float len = length(d);
          d = len > 1.0e-6 ? d / len : vec2(1.0, 0.0);
          vec2 nrm = vec2(-d.y, d.x) * vsInput.attributes.side;
          vec3 off = vec3(nrm * (0.5 * u_width * max(0.0, czm_metersPerPixel(pe))), 0.0);
          vsOutput.positionMC = p + (czm_inverseModelView * vec4(off, 0.0)).xyz;` : ''}
          ${vcull ? 'if (!keep) { vsOutput.positionMC = vec3(0.0); }' : ''}
        }`,
      fragmentShaderText: `
        void fragmentMain(FragmentInput fsInput, inout czm_modelMaterial material) {
          if (v_keep < 0.999) { discard; }
          material.diffuse = u_color.rgb;
          material.alpha = u_color.a;
        }`
    });
    const centre = centerCartesian();
    const modelMatrix = P.frame === 'merc' ? Cesium.Transforms.eastNorthUpToFixedFrame(centre) : Cesium.Matrix4.fromTranslation(centre);
    const t = now();
    let prim, facts;
    if (tiles) {
      if (!meta.tileset) throw new Error('no tileset was built for ' + name);
      prim = await Cesium.Cesium3DTileset.fromUrl(`gltf/${meta.tileset}`, {
        modelMatrix, customShader: shader, projectTo2D: P.p2d, maximumScreenSpaceError: 16,
        cullRequestsWhileMoving: false, dynamicScreenSpaceError: false, foveatedScreenSpaceError: false, skipLevelOfDetail: false,
        cacheBytes: 8 * 1024 * 1024 * 1024, maximumCacheOverflowBytes: 8 * 1024 * 1024 * 1024, backFaceCulling: false
      });
      scene.primitives.add(prim);
      await waitFor(() => prim.tilesLoaded && prim.statistics && prim.statistics.numberOfTilesWithContentReady >= meta.chunks, '3D Tiles content', 900000);
      facts = () => ({tiles_ready: prim.statistics.numberOfTilesWithContentReady, totalMemoryUsageInBytes: prim.totalMemoryUsageInBytes, geometryByteLength: prim.statistics.geometryByteLength});
    } else {
      prim = await Cesium.Model.fromGltfAsync({
        url: `gltf/${name}.gltf`, modelMatrix, upAxis: Cesium.Axis.Z, forwardAxis: Cesium.Axis.X,
        customShader: shader, projectTo2D: P.p2d, asynchronous: false, cull: false, allowPicking: P.pick,
        backFaceCulling: false, shadows: Cesium.ShadowMode.DISABLED, incrementallyLoadTextures: false
      });
      L.promise_ms = r2(now() - t);
      scene.primitives.add(prim);
      await waitFor(() => prim.ready, 'Model', 900000);
      facts = () => { const s = prim.statistics || prim._statistics; return s ? {geometryByteLength: s.geometryByteLength, batchTexturesByteLength: s.batchTexturesByteLength, trianglesLength: s.trianglesLength, pointsLength: s.pointsLength} : {}; };
    }
    await settle(3);
    L.first_frame_ms = r2(now() - t); // fetch + parse + (projectTo2D) + GPU upload + shader compile + first draws
    const res = performance.getEntriesByType('resource').filter(e => e.name.includes('/gltf/') && /\.(bin|gltf)$/.test(e.name));
    L.fetch_ms = r2(Math.max(0, ...res.map(e => e.responseEnd)) - Math.min(...res.map(e => e.startTime)));
    L.file_bytes = res.reduce((s, e) => s + (e.decodedBodySize || 0), 0);
    L.model = facts();
    L.vcull = vcull;
    let cats = null;
    return {
      filter: 'gpu-vertex', api: tiles ? 'Cesium3DTileset + CustomShader uniforms' : 'Model + CustomShader uniforms',
      setState: st => {
        tr.x = st.t[0]; tr.y = st.t[1]; ar.x = st.a[0]; ar.y = st.a[1];
        shader.setUniform('u_trange', tr); shader.setUniform('u_arange', ar);
        if (st.cats !== cats) { cats = st.cats; let m = 0; for (const c of cats) m |= 1 << c; shader.setUniform('u_catmask', m); }
        return 0;
      },
      pickIndex: p => (p && typeof p.featureId === 'number' ? p.featureId : p ? -2 : -1),
      // category of a picked feature, read back from the glTF property table
      pickCategory: p => { try { return p && p.getProperty ? p.getProperty('category') : undefined; } catch (e) { return undefined; } }
    };
  },
  c4t() { return ARMS.c4(true, false); },
  c4w() { return ARMS.c4(false, true); }
};

// ---------------------------------------------------------------- state helpers
let arm = null;
let current = FULL;
function setState(st) { current = st; return arm.setState(st); }

async function capture() {
  const p = new Promise(res => { M.capture = res; });
  renderOnce();
  return withTimeout(p, 60000, 'capture');
}
async function coverage(st) {
  // Fraction of canvas pixels that differ between "this state" and "everything filtered out".
  const keep = current;
  setState(st); await settle();
  const a = await capture();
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
  const full = `${P.tag ? P.tag + '__' : ''}${P.data}${P.maxflights ? '-n' + P.maxflights : ''}__${P.arm}-${P.mode}${P.arm.startsWith('c4') && P.frame === 'merc' ? '-merc' : ''}__${name}`;
  try {
    if (typeof window.__benchShot === 'function') {
      // The screenshot is taken by the driver between frames: keep presenting the same picture meanwhile.
      let going = true;
      const pump = async () => { while (going) { renderOnce(); await raf(); } };
      const pumping = pump();
      await sleep(60);
      await window.__benchShot(full);
      going = false;
      await pumping;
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
  renderOnce();
  ctx.drawImage(widget.canvas, 0, 0, W, Ht); // same task as the render: the drawing buffer is still valid
  ctx.fillStyle = 'rgba(13,17,23,.8)'; ctx.fillRect(0, Ht - 22, W, 22);
  ctx.fillStyle = '#c9d1d9'; ctx.font = '12px monospace'; ctx.fillText($('label').textContent, 6, Ht - 7);
  const blob = await new Promise(res => c.toBlob(res, 'image/png'));
  await fetch(`shot?name=${encodeURIComponent(full)}`, {method: 'POST', body: blob});
}

// ---------------------------------------------------------------- scenarios (as bench.js)
const zoomPath = u => {
  const k = u < 0.5 ? u * 2 : (1 - u) * 2;
  const s = k * k * (3 - 2 * k);
  const zoom = COUNTRY.zoom + (HUB.zoom - COUNTRY.zoom) * s;
  const f0 = Math.pow(2, COUNTRY.zoom - zoom), f1 = Math.pow(2, COUNTRY.zoom - HUB.zoom);
  const wgt = (f0 - f1) / (1 - f1);
  return {lon: HUB.lon + (COUNTRY.lon - HUB.lon) * wgt, lat: HUB.lat + (COUNTRY.lat - HUB.lat) * wgt, zoom};
};
const s3State = u => { const t = u * (DAY - WINDOW); return {t: [t, t + WINDOW], a: [-1e7, 1e7], cats: ALL_CATS}; };
const s4State = u => { const t = u * (DAY - WINDOW); return {t: [t, t + WINDOW], a: S4_ALT, cats: S4_CATS}; };
const filterNote = () => (arm.filter === 'gpu-vertex'
  ? 'GPU filter on per-vertex attributes through CustomShader uniforms, no re-upload'
  : `whole flights shown or hidden through ${arm.api} (a flight is shown when it intersects the window / band / category set): coarser than a per-vertex filter`);

function pickPoints() {
  const W = window.innerWidth, Ht = window.innerHeight, pts = [];
  for (const fy of [0.2, 0.4, 0.6, 0.8]) for (const fx of [-0.14, -0.07, 0, 0.07, 0.14]) pts.push([Math.round(W * (0.5 + fx)), Math.round(Ht * fy)]);
  return pts;
}
const pickAt = (p, size) => scene.pick(new Cesium.Cartesian2(p[0], p[1]), size, size);

const SCN = {
  async S1() {
    setState(FULL); setCamera(COUNTRY); await settle(6);
    const r = await runTimed(P.durS1 * 1000, () => {});
    r.what = 'static country view, full day, full redraw forced every animation frame';
    r.commands = scene.frameState.commandList.length;
    r.coverage = await coverage(FULL);
    await shot('S1');
    return r;
  },
  async S2() {
    setState(FULL); setCamera(COUNTRY); await settle(6);
    const r = await runTimed(P.dur * 1000, u => setCamera(zoomPath(u)));
    r.what = `pan and zoom, country view (zoom ${COUNTRY.zoom}) into Frankfurt (zoom ${HUB.zoom}) and back`;
    setCamera(zoomPath(0.5)); await settle(6);
    await shot('S2');
    setCamera(COUNTRY); await settle(4);
    return r;
  },
  async S3() {
    setCamera(COUNTRY); setState(s3State(0)); await settle(6);
    let changed = 0;
    const r = await runTimed(P.dur * 1000, u => { changed += setState(s3State(u)) || 0; });
    r.what = '30-minute window swept across the day, country view; ' + filterNote();
    r.filter = arm.filter;
    r.show_flag_changes = changed;
    r.coverage = await coverage(s3State(0.5));
    setState(s3State(0.5));
    await shot('S3');
    return r;
  },
  async S4() {
    setCamera(COUNTRY); setState(s4State(0)); await settle(6);
    let changed = 0;
    const r = await runTimed(P.dur * 1000, u => { changed += setState(s4State(u)) || 0; });
    r.what = `as S3 plus altitude band ${S4_ALT.join('-')} ft and categories ${S4_CATS.join(',')}; ` + filterNote();
    r.filter = arm.filter;
    r.show_flag_changes = changed;
    r.coverage = await coverage(s4State(0.5));
    setState(s4State(0.5));
    if (P.pick) {
      await settle(3);
      const seen = {};
      let bad = 0, hits = 0;
      for (const p of pickPoints()) {
        const obj = pickAt(p, 25);
        const i = arm.pickIndex(obj);
        if (i >= 0) {
          hits++;
          const c = D.cat ? D.cat[i] : arm.pickCategory ? arm.pickCategory(obj) : undefined;
          seen[c] = (seen[c] || 0) + 1;
          if (!S4_CATS.includes(c)) bad++;
        }
      }
      r.category_check = {picks_hit: hits, categories_seen: seen, wrong_category: bad};
    }
    await shot('S4');
    return r;
  },
  async S5() {
    setCamera(COUNTRY); setState(FULL); await settle(6);
    if (!P.pick) return {skipped: 'not pickable (pick=0)'};
    const pts = pickPoints();
    const t0 = now();
    const first = pickAt(pts[0], 7); // first pick creates the pick framebuffer and derived commands
    const firstMs = now() - t0;
    const times = [], hits = [];
    for (const p of pts) {
      const t = now();
      const obj = pickAt(p, 7);
      times.push(now() - t);
      hits.push(arm.pickIndex(obj));
    }
    const s = sortNum(times);
    const r = {
      what: '20 scene.pick calls (7 x 7 px window = radius 3) at fixed screen positions, country view, full day',
      picks: times.length,
      hit: hits.filter(i => i !== -1).length,
      resolved_to_flight: hits.filter(i => i >= 0).length,
      first_pick_ms: r2(firstMs),
      pick_ms: {median: r2(pct(s, 0.5)), p95: r2(pct(s, 0.95)), min: r2(s[0]), max: r2(s[s.length - 1])},
      positions: pts,
      indices: hits,
      first_pick_type: first ? (first.constructor && first.constructor.name) + ' keys:' + Object.keys(first).slice(0, 8).join(',') : null
    };
    await shot('S5');
    return r;
  }
};

// ---------------------------------------------------------------- memory, table, main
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
    return `<tr><td>${k}</td><td>${s.frames}</td><td class="${cls}">${s.fps_median}${capped ? ' (cap)' : ''}</td><td>${s.fps_p5}</td><td>${s.work_ms.median}</td><td>${s.fps_from_work_median}</td><td>${s.coverage && s.coverage.fraction != null ? (100 * s.coverage.fraction).toFixed(1) + '%' : ''}</td></tr>`;
  });
  const L = R.load;
  $('table').innerHTML = `<table><tr><th>scenario</th><th>frames</th><th>fps median</th><th>fps p5</th><th>render ms median</th><th>1000/render ms</th><th>pixels drawn</th></tr>${rows.join('')}</table>` +
    (L.vertices ? `<div>${L.flights} flights, ${L.vertices} vertices; load total ${L.total_ms} ms (fetch ${L.fetch_ms}, parse ${L.parse_ms ?? '-'}, prep ${L.prep_ms ?? '-'}, build ${L.build_ms ?? '-'}, to first frame ${L.first_frame_ms})</div>` : '') +
    `<div>fps median/p5: from requestAnimationFrame spacing${R.env.frameCapHz ? `, capped at ${R.env.frameCapHz} Hz here; "(cap)" means the real limit is the 1000/render ms column` : ' (uncapped)'}. render ms: widget.render()${P.sync ? ' closed by gl.finish()' : ', not GPU-synchronised (sync=0)'}.</div>`;
}

async function populateForm() {
  $('f_arm').value = P.arm; $('f_mode').value = P.mode; $('f_scn').value = P.scenarios.join(',');
  try {
    const ds = await (await fetch('datasets.json')).json();
    $('f_data').innerHTML = ds.map(d => `<option value="${d.name}">${d.name} (${(d.bytes / 20e6).toFixed(1)}M)</option>`).join('');
    $('f_data').value = P.data;
  } catch (e) { $('f_data').innerHTML = `<option>${P.data}</option>`; }
  $('form').addEventListener('submit', ev => {
    ev.preventDefault();
    const q = new URLSearchParams(location.search);
    q.set('data', $('f_data').value); q.set('arm', $('f_arm').value); q.set('mode', $('f_mode').value); q.set('scenarios', $('f_scn').value); q.set('autorun', '1');
    location.search = q.toString();
  });
}

async function finishRun() {
  R.finished = new Date().toISOString();
  try { renderTable(); } catch (e) { /* table is cosmetic */ }
  const blob = new Blob([JSON.stringify(R, null, 1)], {type: 'application/json'});
  const a = $('dl');
  a.href = URL.createObjectURL(blob);
  a.download = `cesium__${P.tag ? P.tag + '__' : ''}${P.data}__${P.arm}-${P.mode}.json`;
  a.style.display = '';
  if (P.post) {
    try {
      await fetch(`result?name=${encodeURIComponent(`${P.data}__${P.arm}-${P.mode}${P.arm.startsWith('c4') && P.frame === 'merc' ? '-merc' : ''}`)}${P.tag ? '&dir=' + encodeURIComponent(P.tag) : ''}`, {method: 'POST', body: blob});
    } catch (e) { fail(e); }
  }
  $('hud').classList.remove('hidden');
  window.__benchDone = true;
}

async function main() {
  populateForm();
  try {
    setupCesium();
    await measureRafBaseline();
    if (!ARMS[P.arm]) throw new Error('unknown arm ' + P.arm);
    memSnapshot('before_load');
    status('loading');
    const t = now();
    arm = await ARMS[P.arm]();
    finishGL();
    const L = R.load;
    L.wall_ms = r2(now() - t);
    L.total_ms = L.wall_ms;
    describeEnv();
    L.gl_error_after_load = gl.getError();
    L.commands = scene.frameState.commandList.length;
    L.filter = arm.filter;
    memSnapshot('after_load');
    log(`loaded in ${L.wall_ms} ms; draw commands per frame ${L.commands}`);
    try { renderTable(); } catch (e) { /* cosmetic */ }
    status('ready');
    window.__benchArm = arm; window.__benchScene = scene;
    if (!P.autorun) { status('ready (interactive: drag to pan, wheel to zoom). Press Run to measure.'); widget.useDefaultRenderLoop = true; window.__benchReady = true; return; }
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
    L.gl_error_after_run = M.lost ? 'context lost' : gl.getError();
    status('done');
  } catch (e) {
    fail(e);
    R.fatal = String(e);
    status('failed: ' + e);
  }
  await finishRun();
}

main();
