// deck.gl 10.0.0 standalone, PathLayer + DataFilterExtension on its WebGPU device (or WebGL2 for comparison).
// Same data, camera, scenarios and layer props as ../bench/bench.js (host "none"); the frame is closed by
// queue.onSubmittedWorkDone() on WebGPU and by gl.finish() on WebGL2.
// URL: deck10.html?data=<name>&api=webgpu|webgl2&scenarios=S1,S2,S3,S4&autorun=1&pp=low-power|high-performance
import {Deck, MapView, VERSION} from '@deck.gl/core';
import {PathLayer} from '@deck.gl/layers';
import {DataFilterExtension} from '@deck.gl/extensions';
import {webgpuAdapter} from '@luma.gl/core/webgpu';

const Arrow = globalThis.Arrow;
const Q = new URLSearchParams(location.search);
const num = (k, d) => (Q.has(k) && isFinite(+Q.get(k)) ? +Q.get(k) : d);
const P = {data: Q.get('data') || 'synth_r2M_all_20s', api: Q.get('api') === 'webgl2' ? 'webgl2' : 'webgpu',
  scenarios: (Q.get('scenarios') || 'S1,S2,S3,S4').split(','), dur: num('dur', 10), durS1: num('durS1', 5),
  alpha: num('alpha', 24), w: num('w', 1.5), filter: Q.get('filter') !== '0', pp: Q.get('pp') || 'high-performance', tag: Q.get('tag') || '',
  variant: 'pathlayer', host: 'none'};
const COUNTRY = {lon: 10.5, lat: 51.44, zoom: 5.6}, HUB = {lon: 8.5706, lat: 50.0333, zoom: 10.5};
const DAY = 86400, WINDOW = 1800, ALL = [0, 1, 2, 3, 4];
const FULL = {range: [[-1, DAY + 1], [-1e7, 1e7]], cats: ALL};
const now = () => performance.now();
const r2 = x => (x == null ? null : Math.round(x * 100) / 100);
const R = {params: P, url: location.href, versions: {deck: VERSION}, env: {}, load: {}, memory: {}, scenarios: {}, errors: [], checks: {}};
window.__benchResults = R; window.__benchDone = false;
const logEl = document.getElementById('log');
const log = m => { logEl.textContent += m + '\n'; console.log(m); };
const fail = e => { const m = String((e && e.stack) || e); R.errors.push(m); log('ERROR ' + m); };
window.addEventListener('error', e => fail(e.error || e.message));
window.addEventListener('unhandledrejection', e => fail(e.reason));
const raf = () => new Promise(r => requestAnimationFrame(r));
const sortNum = a => Float64Array.from(a).sort();
const pct = (s, p) => { const i = (s.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i); return s[lo] + (s[hi] - s[lo]) * (i - lo); };

let deck, device, gpu = null, gl = null, D = {}, current = FULL, lost = false, afterRender = null, work = 0, workCpu = 0, grabNext = null;
const px1 = new Uint8Array(4);

function flat(table, name) { const v = table.getChild(name); if (v.data.length !== 1) throw new Error('one batch expected'); return v.data[0]; }
async function loadData() {
  let t = now();
  const ab = await (await fetch(`data/${P.data}.arrow`)).arrayBuffer();
  R.load.fetch_ms = r2(now() - t); t = now();
  const table = Arrow.tableFromIPC(ab);
  const pd = flat(table, 'positions'), n = Math.min(pd.length, num('maxflights', 1e9)), offsets = pd.valueOffsets.subarray(0, n + 1), nv = offsets[n];
  const xyz = pd.children[0].children[0].values.subarray(0, 3 * nv);
  const ts = flat(table, 'timestamps').children[0].values, alt = flat(table, 'alt_ft').children[0].values;
  const cat = table.getChild('category').data[0].values;
  R.load.parse_ms = r2(now() - t); t = now();
  const attributes = {getPath: {value: xyz, size: 3}};
  if (P.filter) {
    const fv = new Float32Array(2 * nv);
    for (let i = 0, j = 0; i < nv; i++) { fv[j++] = ts[i]; fv[j++] = alt[i]; }
    attributes.getFilterValue = {value: fv, size: 2};
  }
  R.load.glue_ms = r2(now() - t);
  Object.assign(R.load, {flights: n, vertices: nv});
  D = {data: {length: n, startIndices: offsets, attributes}, cat, ext: P.filter ? [new DataFilterExtension({filterSize: 2, categorySize: 1})] : []};
}
function makeLayer(st) {
  const props = {id: 'tracks', data: D.data, _pathType: 'open', positionFormat: 'XYZ', getColor: [90, 200, 255, P.alpha], getWidth: P.w,
    widthUnits: 'pixels', jointRounded: false, capRounded: false, miterLimit: 4, pickable: false,
    parameters: {depthCompare: 'always', depthWriteEnabled: false}, extensions: D.ext};
  if (P.filter) Object.assign(props, {filterEnabled: true, filterRange: st.range, filterCategories: st.cats, getFilterCategory: (_, info) => D.cat[info.index]});
  return new PathLayer(props);
}
function setCamera(c) { deck.setProps({initialViewState: {longitude: c.lon, latitude: c.lat, zoom: c.zoom, pitch: 0, bearing: 0}}); }
// One frame: new layer instance (forces a redraw), wait for deck.gl's own draw, then for the GPU to finish it.
function frame() {
  const t = now();
  return new Promise(res => { afterRender = res; deck.setProps({layers: [makeLayer(current)]}); setTimeout(() => { if (afterRender === res) { afterRender = null; res('timeout'); } }, 5000); })
    .then(() => { workCpu = now() - t; return (gpu ? gpu.queue.onSubmittedWorkDone() : (gl.finish(), gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px1))); })
    .then(() => { work = now() - t; });
}
async function settle(n = 4) { for (let i = 0; i < n; i++) { await frame(); await raf(); } }
function runTimed(ms, perFrame) {
  return new Promise(resolve => {
    const iv = [], wk = [], wc = [];
    let t0, last;
    function tick(t) {
      if (lost) return resolve({error: 'device lost'});
      if (t0 === undefined) { t0 = t; last = t; } else { iv.push(t - last); wk.push(work); wc.push(workCpu); last = t; }
      const el = t - t0;
      if (el >= ms && iv.length >= 2) {
        const si = sortNum(iv), sw = sortNum(wk), sc = sortNum(wc);
        return resolve({frames: iv.length, seconds: r2(el / 1000), fps_median: r2(1000 / pct(si, 0.5)), fps_p5: r2(1000 / pct(si, 0.95)),
          interval_ms: {median: r2(pct(si, 0.5)), p95: r2(pct(si, 0.95))}, work_ms: {median: r2(pct(sw, 0.5)), p95: r2(pct(sw, 0.95))}, setprops_to_afterrender_ms: {median: r2(pct(sc, 0.5)), p95: r2(pct(sc, 0.95))}});
      }
      perFrame(Math.min(1, el / ms));
      frame().then(() => requestAnimationFrame(tick), e => { fail(e); resolve({error: String(e)}); });
    }
    requestAnimationFrame(tick);
  });
}
// Coverage: copy the canvas to a 2D canvas right after a frame and count pixels that are not background.
async function coverage(st) {
  // The copy has to happen in the task that rendered (a WebGPU canvas texture is gone once presented).
  const grab = async s => {
    current = s; await frame();
    const c = document.createElement('canvas'), cv = deck.getCanvas();
    c.width = cv.width; c.height = cv.height;
    const x = c.getContext('2d', {willReadFrequently: true});
    const done = new Promise(res => { grabNext = () => { x.drawImage(cv, 0, 0); res(); }; });
    await frame(); await done;
    return x.getImageData(0, 0, c.width, c.height).data;
  };
  const a = await grab(st), b = await grab({range: [[-10, -5], [-1e7, 1e7]], cats: ALL});
  let n = 0;
  for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 6) n++;
  current = st;
  return {pixels: n, fraction: Math.round(1e4 * n / (a.length / 4)) / 1e4};
}
const zoomPath = u => {
  const k = u < 0.5 ? u * 2 : (1 - u) * 2, s = k * k * (3 - 2 * k), zoom = COUNTRY.zoom + (HUB.zoom - COUNTRY.zoom) * s;
  const f0 = Math.pow(2, COUNTRY.zoom - zoom), f1 = Math.pow(2, COUNTRY.zoom - HUB.zoom), w = (f0 - f1) / (1 - f1);
  return {lon: HUB.lon + (COUNTRY.lon - HUB.lon) * w, lat: HUB.lat + (COUNTRY.lat - HUB.lat) * w, zoom};
};
const s3 = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], [-1e7, 1e7]], cats: ALL}; };
const s4 = u => { const t = u * (DAY - WINDOW); return {range: [[t, t + WINDOW], [10000, 30000]], cats: [1, 2]}; };
async function shot(name) {
  document.getElementById('label').textContent = `${P.data} | ${(R.load.vertices / 1e6).toFixed(2)}M vertices | deck.gl ${VERSION} PathLayer ${P.api} | ${name} | ${R.env.renderer} | ${R.env.canvasPx} dpr ${devicePixelRatio}`;
  await settle(2);
  if (window.__benchShot) await window.__benchShot(`${P.tag}__${P.data}__deck10-${P.api}__${name}`);
}
const SCN = {
  async S1() { current = FULL; setCamera(COUNTRY); await settle(6); const r = await runTimed(P.durS1 * 1000, () => {}); r.coverage = await coverage(FULL); await shot('S1'); return r; },
  async S2() { current = FULL; setCamera(COUNTRY); await settle(6); const r = await runTimed(P.dur * 1000, u => setCamera(zoomPath(u))); setCamera(zoomPath(0.5)); await settle(4); r.coverage_hub = await coverage(FULL); await shot('S2'); setCamera(COUNTRY); await settle(3); return r; },
  async S3() { setCamera(COUNTRY); current = s3(0); await settle(6); const r = await runTimed(P.dur * 1000, u => { current = s3(u); }); r.coverage = await coverage(s3(0.5)); await shot('S3'); return r; },
  async S4() { setCamera(COUNTRY); current = s4(0); await settle(6); const r = await runTimed(P.dur * 1000, u => { current = s4(u); }); r.coverage = await coverage(s4(0.5)); await shot('S4'); return r; }
};
// Headless Chromium with the frame-rate limit off issues the next animation frame at once only after a frame that
// changed something on the page; after an idle frame it waits about 17 ms. deck.gl draws in its own animation
// frame, one frame after setProps, so without this pump every measured frame would include such a wait.
const label = document.getElementById('label');
(function pump() { label.style.opacity = label.style.opacity === '1' ? '0.99' : '1'; requestAnimationFrame(pump); })();
async function main() {
  try {
    const deviceProps = P.api === 'webgpu' ? {type: 'webgpu', adapters: [webgpuAdapter], powerPreference: P.pp} : {type: 'webgl'};
    deck = await new Promise((resolve, reject) => {
      const inst = new Deck({parent: document.getElementById('stage'), views: new MapView({repeat: false}),
        initialViewState: {longitude: COUNTRY.lon, latitude: COUNTRY.lat, zoom: COUNTRY.zoom, pitch: 0, bearing: 0}, controller: false, layers: [],
        useDevicePixels: true, deviceProps, _typedArrayManagerProps: {overAlloc: 1, poolSize: 0},
        onDeviceInitialized: d => { device = d; }, onAfterRender: () => { if (grabNext) { const g = grabNext; grabNext = null; g(); } if (afterRender) { const f = afterRender; afterRender = null; f(); } },
        onError: e => fail(e), onLoad: () => resolve(inst)});
      setTimeout(() => reject(new Error('deck did not initialise in 20 s')), 20000);
    });
    R.env.deviceType = device.type;
    R.env.deviceInfo = device.info;
    if (device.type === 'webgpu') {
      gpu = device.handle;
      gpu.lost.then(i => { lost = true; fail('device lost: ' + i.message); });
      const ai = (device.adapter && device.adapter.info) || device.adapterInfo || {};
      R.env.renderer = 'WebGPU: ' + [device.info.vendor, device.info.gpu, device.info.renderer, ai.architecture].filter(Boolean).join(' / ');
    } else {
      gl = device.handle;
      const e = gl.getExtension('WEBGL_debug_renderer_info');
      R.env.renderer = e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
    }
    R.env.software = /llvmpipe|swiftshader|software|lavapipe/i.test(JSON.stringify(R.env.deviceInfo) + R.env.renderer);
    R.env.userAgent = navigator.userAgent; R.env.devicePixelRatio = devicePixelRatio;
    await loadData();
    let t = now();
    current = FULL;
    for (let i = 0; i < 400; i++) { await frame(); const l = deck.layerManager.getLayers().find(x => x.id === 'tracks'); if (l && l.isLoaded !== false && l.getModels && l.getModels().length) break; }
    await settle(3);
    R.load.first_frame_ms = r2(now() - t);
    const cv = deck.getCanvas();
    R.env.canvasPx = cv.width + 'x' + cv.height;
    R.checks.first_coverage = await coverage(FULL);
    log(`${R.env.renderer} | first frame ${R.load.first_frame_ms} ms | coverage ${JSON.stringify(R.checks.first_coverage)}`);
    for (const name of P.scenarios) {
      if (!SCN[name]) continue;
      try { R.scenarios[name] = await SCN[name](); R.scenarios[name].what = name; } catch (e) { fail(e); R.scenarios[name] = {error: String(e)}; }
      log(name + ' ' + JSON.stringify(R.scenarios[name]));
      if (lost) break;
    }
    if (performance.memory) R.memory.after_run = {usedJSHeapSize: performance.memory.usedJSHeapSize};
  } catch (e) { fail(e); R.fatal = String(e); }
  window.__benchDone = true;
}
main();
