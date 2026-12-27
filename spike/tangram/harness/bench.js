// Installed after tangram is up. Instruments the deck.gl and MapLibre draw functions with a GPU
// sync (gl.finish + 1-pixel readPixels) so that frame cost includes the time the GPU needs.
(() => {
  const B = window.__bench;
  const api = document.querySelector("#app").__vue_app__._context.provides.tangramApi;
  const map = api.map.map.value;
  const deck = api.map.overlay._deck;
  Object.assign(B, { api, map, deck });
  const px = new Uint8Array(4);
  B.sync = gl => {
    gl.finish();
    if (gl.getParameter(gl.FRAMEBUFFER_BINDING) === null) gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  };
  B.deckGl = () => deck.device.gl;
  B.mapGl = () => map.painter.context.gl;
  B.interleaved = !!api.map.overlay._interleaved;

  const drawLayers = deck._drawLayers.bind(deck);
  deck._drawLayers = (...a) => {
    const t = performance.now();
    const r = drawLayers(...a);
    B.sync(B.deckGl());
    const d = performance.now() - t;
    B.drawCount++;
    if (B.cur) { B.cur.deck += d; B.cur.nDeck++; }
    if (!B.marks.first_draw) {
      const ls = deck.layerManager.getLayers().filter(l => /^explore-layer-/.test(l.id) && l.getNumInstances() > 0 && l.isLoaded);
      if (ls.length) { B.marks.first_draw = performance.now(); B.firstLayer = ls[0].id; }
    }
    return r;
  };
  const render = map._render.bind(map);
  map._render = (...a) => {
    const t = performance.now(); const d0 = B.cur ? B.cur.deck : 0;
    const r = render(...a);
    B.sync(B.mapGl());
    if (B.cur) { B.cur.map += performance.now() - t - (B.cur.deck - d0); B.cur.nMap++; }
    return r;
  };
  for (const fn of ["add", "addMany"]) {
    const orig = api.workspace[fn].bind(api.workspace);
    api.workspace[fn] = (...a) => { B.mark("parsed"); const r = orig(...a); B.mark("workspace_added"); return r; };
  }

  const q = (arr, p) => { if (!arr.length) return null; const s = [...arr].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.max(0, Math.round(p * (s.length - 1))))]; };
  B.summ = frames => {
    const busy = frames.map(f => f.busy), iv = frames.slice(1).map((f, i) => f.ts - frames[i].ts);
    const r = x => (x == null ? null : Math.round(x * 100) / 100);
    return {
      frames: frames.length,
      cost_ms: { median: r(q(busy, 0.5)), p95: r(q(busy, 0.95)), max: r(q(busy, 1)), mean: r(busy.reduce((a, b) => a + b, 0) / busy.length) },
      fps_cost: { median: r(1000 / q(busy, 0.5)), p5: r(1000 / q(busy, 0.95)) },
      interval_ms: { median: r(q(iv, 0.5)), p95: r(q(iv, 0.95)), max: r(q(iv, 1)) },
      fps_interval: { median: r(1000 / q(iv, 0.5)), p5: r(1000 / q(iv, 0.95)) },
      deck_ms: { median: r(q(frames.map(f => f.deck), 0.5)), p95: r(q(frames.map(f => f.deck), 0.95)) },
      map_ms: { median: r(q(frames.map(f => f.map), 0.5)), p95: r(q(frames.map(f => f.map), 0.95)) },
      deckDrawsPerFrame: r(frames.reduce((a, f) => a + f.nDeck, 0) / frames.length),
      mapDrawsPerFrame: r(frames.reduce((a, f) => a + f.nMap, 0) / frames.length),
    };
  };
  // Run a scenario: `step(f, elapsedMs)` is called once per animation frame, f in [0,1].
  B.run = (durationMs, step, { maxFrames = 100000, hardCapMs = 90000 } = {}) =>
    new Promise(res => {
      B.frames = []; B.recording = true;
      const t0 = performance.now();
      const tick = () => {
        const el = performance.now() - t0;
        if ((el >= durationMs && B.frames.length >= 5) || B.frames.length >= maxFrames || el > hardCapMs) {
          B.recording = false;
          res({ ...B.summ(B.frames.slice(1)), wall_ms: Math.round(el) });
          return;
        }
        step(Math.min(1, el / durationMs), el);
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
  B.forceRedraw = () => { map.triggerRepaint(); deck.layerManager.setNeedsRedraw("bench"); };
  B.forceDeckOnly = () => { deck.layerManager.setNeedsRedraw("bench"); };
  // Camera and scenario paths copied from the shared bare deck.gl benchmark (spike/bench/bench.js) so hosts compare.
  B.COUNTRY = { lon: 10.5, lat: 51.44, zoom: 5.6 };
  B.HUB = { lon: 8.5706, lat: 50.0333, zoom: 10.5 }; // Frankfurt
  B.country = () => map.jumpTo({ center: [B.COUNTRY.lon, B.COUNTRY.lat], zoom: B.COUNTRY.zoom, bearing: 0, pitch: 0 });
  B.hub = { center: [B.HUB.lon, B.HUB.lat], zoom: B.HUB.zoom };
  B.zoomPath = u => {
    const C = B.COUNTRY, Hh = B.HUB;
    const k = u < 0.5 ? u * 2 : (1 - u) * 2;
    const s = k * k * (3 - 2 * k);
    const zoom = C.zoom + (Hh.zoom - C.zoom) * s;
    const f0 = Math.pow(2, C.zoom - zoom), f1 = Math.pow(2, C.zoom - Hh.zoom);
    const wgt = (f0 - f1) / (1 - f1);
    return { center: [Hh.lon + (C.lon - Hh.lon) * wgt, Hh.lat + (C.lat - Hh.lat) * wgt], zoom };
  };
  B.mem = () => {
    const s = {}; try { deck.device.statsManager.getTable ? 0 : 0; } catch (e) {}
    const m = deck.metrics || {};
    return { usedJSHeapMB: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1e5) / 10 : null,
             totalJSHeapMB: performance.memory ? Math.round(performance.memory.totalJSHeapSize / 1e5) / 10 : null,
             deckBufferMB: m.bufferMemory != null ? Math.round(m.bufferMemory / 1e5) / 10 : null,
             deckTextureMB: m.textureMemory != null ? Math.round(m.textureMemory / 1e5) / 10 : null,
             deckGpuMB: m.gpuMemory != null ? Math.round(m.gpuMemory / 1e5) / 10 : null };
  };
  B.layers = () => deck.layerManager.getLayers().map(l => ({ id: l.id, type: l.constructor.layerName, n: l.getNumInstances(), visible: l.props.visible, pickable: l.props.pickable,
      attrs: l.getAttributeManager() ? Object.fromEntries(Object.entries(l.getAttributeManager().getAttributes()).map(([k, a]) => [k, a.value ? a.value.byteLength : 0])) : null }));
  B.pick = (points, rounds = 1, radius = 3) => {
    const out = [];
    deck.pickObject({ x: points[0][0], y: points[0][1], radius }); // first pick creates the picking framebuffer
    for (let r = 0; r < rounds; r++) for (const [x, y] of points) {
      const t = performance.now(); const info = deck.pickObject({ x, y, radius }); const d = performance.now() - t;
      out.push({ x, y, ms: Math.round(d * 100) / 100, hit: !!info, layer: info && info.layer ? info.layer.id : null, index: info ? info.index : -1, hasObject: !!(info && info.object) });
    }
    const ms = out.map(o => o.ms);
    return { n: out.length, median_ms: q(ms, 0.5), p95_ms: q(ms, 0.95), min_ms: q(ms, 0), max_ms: q(ms, 1), hits: out.filter(o => o.hit).length, sample: out.slice(0, 20) };
  };
  // 5 x 4 grid, same as spike/bench/bench.js pickPoints() (fractions of the map canvas).
  B.pickPoints = (w, h) => { const pts = []; for (const fy of [0.2, 0.4, 0.6, 0.8]) for (const fx of [-0.14, -0.07, 0, 0.07, 0.14]) pts.push([Math.round(w * (0.5 + fx)), Math.round(h * fy)]); return pts; };
})();
