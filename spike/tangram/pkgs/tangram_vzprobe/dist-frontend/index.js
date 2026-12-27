// Plain ES module, written by hand. Bare imports resolve through tangram's import map
// (index.html), so these are the same deck.gl and Vue instances the core uses.
import { PathLayer } from "@deck.gl/layers";
import { DataFilterExtension } from "@deck.gl/extensions";
import { VERSION } from "@deck.gl/core";
import { watch } from "vue";

export async function install(ctx) {
  const api = ctx.api;
  const t0 = performance.now();
  const meta = await (await fetch("/vzprobe/meta")).json();
  const get = async (n, T) => new T(await (await fetch(`/vzprobe/${n}.bin`)).arrayBuffer());
  const [positions, startIndices, t] = await Promise.all([get("positions", Float32Array), get("start", Uint32Array), get("t", Float32Array)]);
  const fetchMs = performance.now() - t0;
  const data = { length: meta.n_flights, startIndices, attributes: { getPath: { value: positions, size: 3 }, getFilterValue: { value: t, size: 1 } } };
  const ext = new DataFilterExtension({ filterSize: 1 });
  const S = { meta, fetchMs, deckVersion: VERSION, handled: false, windowS: null, visible: true, clicks: [], hovers: [], datasetId: null, followTime: false };
  const layer = () =>
    new PathLayer({
      id: "vzprobe-tracks", data, _pathType: "open", positionFormat: "XYZ",
      widthUnits: "pixels", getWidth: 1.5, widthMinPixels: 1.5, getColor: [20, 60, 160, 90],
      modelMatrix: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1],   // flatten z: 2D view
      pickable: true, visible: S.visible, extensions: [ext],
      filterRange: S.windowS ? [S.tNow - S.windowS, S.tNow] : [-1e9, 1e9],
      onClick: info => { S.clicks.push({ index: info.index, object: info.object === undefined ? "undefined" : info.object === null ? "null" : typeof info.object, handled: S.handled }); return S.handled; },
      onHover: info => { S.hovers.push({ index: info.index, hasObject: !!info.object }); if (S.hovers.length > 50) S.hovers.shift(); return false; }
    });
  S.tNow = meta.origin ? 43200 : 0;
  S.set = () => api.map.setLayer(layer(), { pluginId: ctx.id, slot: "tracks" });
  api.map.addLayer(layer(), { pluginId: ctx.id, slot: "tracks" });
  // optional: make the layer known to tangram's timeline and workspace list
  S.registerDataset = () => {
    const e = api.workspace.add({ kind: "vzprobe", label: `vzprobe ${meta.dataset} ${meta.level}`, pluginId: ctx.id, payload: { n: meta.n_vertices },
      bounds: { minLon: meta.bbox[0], minLat: meta.bbox[1], maxLon: meta.bbox[2], maxLat: meta.bbox[3] },
      timeRange: { start: meta.origin, stop: meta.origin + 86400 } });
    S.datasetId = e.id; return e.id;
  };
  ctx.onDispose({ dispose: watch(() => api.time.currentTime.value, now => { if (!S.followTime) return; S.tNow = now - meta.origin; S.set(); }) });
  ctx.onDispose({ dispose: watch(api.workspace.datasets, ds => { const e = ds.find(d => d.id === S.datasetId); if (e && e.visible !== S.visible) { S.visible = e.visible; S.set(); } }) });
  window.__vzprobe = S;
}
