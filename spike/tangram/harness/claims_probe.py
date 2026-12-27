"""Run the plugin claims (iii)/(iv) against a second tangram instance that loads the hand-written
ES-module plugin tangram_vzprobe with a 100k-vertex file. No timings are taken here."""
import json, os, signal, subprocess, sys, time, urllib.request
from common import *

URL = "http://127.0.0.1:42356/"
env = dict(os.environ, XDG_CACHE_HOME=str(HERE / "run" / "cache"))
srv = subprocess.Popen([str(HERE / "env/bin/tangram"), "serve", "--config", str(HERE / "tangram.probe.toml")],
                       stdout=open(HERE / "logs" / "serve_probe.log", "w"), stderr=subprocess.STDOUT, env=env, start_new_session=True)
out = {}
try:
    for _ in range(100):
        try: urllib.request.urlopen(URL + "manifest.json", timeout=1); break
        except Exception: time.sleep(0.2)
    with sync_playwright() as p:
        b, ctx, page = launch(p, "intel", width=1920, height=1130)
        logs = []
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"[:300]))
        page.on("pageerror", lambda e: logs.append(f"[pageerror] {e}"[:300]))
        page.goto(URL, wait_until="load")
        page.wait_for_function("() => window.__vzprobe && document.querySelector('#app')?.__vue_app__?._context?.provides?.tangramApi?.map?.map?.value?.loaded()", timeout=60000)
        out["webgl"] = page.evaluate(RENDERER_JS)
        page.evaluate("""() => { const api = document.querySelector('#app').__vue_app__._context.provides.tangramApi; window.__api = api;
            api.map.map.value.jumpTo({center: [10.5, 51.44], zoom: 5.6}); }""")
        page.wait_for_timeout(3000)
        out["iii_import_map"] = page.evaluate("""async () => { const api = __api, S = __vzprobe; const deck = api.map.overlay._deck;
            const L = await import('@deck.gl/layers'), C = await import('@deck.gl/core'), E = await import('@deck.gl/extensions');
            const l = deck.layerManager.getLayers().find(l => l.id === 'vzprobe-tracks');
            const am = l.getAttributeManager().getAttributes();
            return { pluginSawDeckVersion: S.deckVersion, coreDeckVersion: C.VERSION, layerFound: !!l,
                     layerIsCoresPathLayer: l.constructor === L.PathLayer, deckIsCoresDeckClass: deck instanceof C.Deck,
                     extensionIsShared: l.props.extensions[0] instanceof E.DataFilterExtension,
                     numInstances: l.getNumInstances(), isLoaded: l.isLoaded, meta: S.meta, fetchMs: Math.round(S.fetchMs),
                     attributes: Object.fromEntries(Object.entries(am).map(([k, a]) => [k, {bytes: a.value ? a.value.byteLength : 0, external: !!(a.state && a.state.externalBuffer) || !!(a.settings && a.settings.isExternal) || undefined}])),
                     allLayers: deck.layerManager.getLayers().map(l => l.id), interleaved: api.map.overlay._interleaved,
                     scriptsInPluginDir: (await (await fetch('/plugins/tangram_vzprobe/plugin.json')).json()) }; }""")
        page.screenshot(path=str(HERE / "shots" / "probe_plugin_layer_100k.png"))
        # ---- (iv) picking. Find a screen point that lies on a path: project a mid-flight vertex.
        pt = page.evaluate("""async () => { const api = __api, map = api.map.map.value; const pos = new Float32Array(await (await fetch('/vzprobe/positions.bin')).arrayBuffer());
            const r = map.getCanvas().getBoundingClientRect(); const deck = api.map.overlay._deck;
            for (let v = 5000; v < pos.length / 3; v += 997) { const q = map.project([pos[3*v], pos[3*v+1]]);
              if (q.x < 300 || q.y < 150 || q.x > r.width - 500 || q.y > r.height - 250) continue;   // stay clear of the UI widgets
              const info = deck.pickObject({x: q.x, y: q.y, radius: 0});
              if (info && info.layer && info.layer.id === 'vzprobe-tracks') return {x: q.x, y: q.y, pageX: r.left + q.x, pageY: r.top + q.y, index: info.index, objectType: info.object === undefined ? 'undefined' : info.object === null ? 'null' : typeof info.object,
                  elementAtPoint: document.elementFromPoint(r.left + q.x, r.top + q.y)?.tagName + '.' + document.elementFromPoint(r.left + q.x, r.top + q.y)?.className}; }
            return null; }""")
        out["iv_pickObject_on_binary_layer"] = pt
        if pt:
            sel = lambda: page.evaluate("() => [...__api.selection.map].map(([k, v]) => [k, [...v]])")
            page.mouse.move(pt["pageX"] - 40, pt["pageY"] - 40); page.mouse.move(pt["pageX"], pt["pageY"], steps=6); page.wait_for_timeout(400)
            out["iv_hover"] = page.evaluate("() => ({lastHover: __vzprobe.hovers[__vzprobe.hovers.length - 1], mapCursor: __api.map.map.value.getCanvas().style.cursor, deckCursor: __api.map.overlay._deck.canvas ? getComputedStyle(__api.map.overlay._deck.canvas).cursor : null})")
            res = {}
            for handled in (False, True):
                page.evaluate("h => { __vzprobe.handled = h; __vzprobe.clicks.length = 0; __api.selection.select({type: 'probe', id: 'x1'}); }", handled)
                before = sel(); page.mouse.click(pt["pageX"], pt["pageY"]); page.wait_for_timeout(400)
                res[f"layer_onClick_returns_{handled}"] = {"selection_before": before, "selection_after": sel(), "layer_onClick_calls": page.evaluate("() => __vzprobe.clicks")}
            out["iv_click"] = res
        # ---- (iv) timeline and layer list
        out["iv_before_register"] = page.evaluate("""() => ({availableRange: __api.time.availableRange.value, isLive: __api.time.isLive.value, datasets: __api.workspace.datasets.value.length,
            panelMentionsProbe: document.body.innerText.includes('vzprobe')})""")
        page.evaluate("() => { __vzprobe.registerDataset(); }"); page.wait_for_timeout(800)
        out["iv_after_register"] = page.evaluate("""() => ({availableRange: __api.time.availableRange.value, isLive: __api.time.isLive.value, datasets: __api.workspace.datasets.value.map(d => ({kind: d.kind, label: d.label, visible: d.visible, timeRange: d.timeRange})),
            panelMentionsProbe: document.body.innerText.includes('vzprobe'), widgets: Object.fromEntries(Object.entries(__api.ui.widgets).map(([k, v]) => [k, v.map(w => w.id)]))})""")
        page.screenshot(path=str(HERE / "shots" / "probe_registered_dataset.png"))
        out["iv_timeline_drives_filter"] = page.evaluate("""async () => { const S = __vzprobe, t = __api.time, r = t.availableRange.value; if (!r) return {error: 'no available range'};
            S.windowS = 1800; S.followTime = true; t.fitToRange(r, {anchor: 'start'}); t.setCurrentTime(r.start + 8 * 3600); await new Promise(res => setTimeout(res, 500));
            const l = __api.map.overlay._deck.layerManager.getLayers().find(l => l.id === 'vzprobe-tracks');
            const a = {isLive: t.isLive.value, currentTime: t.currentTime.value, tNow: S.tNow, filterRange: l.props.filterRange};
            t.play(); t.setPlaybackSpeed(3600); await new Promise(res => setTimeout(res, 2000)); t.pause();
            const l2 = __api.map.overlay._deck.layerManager.getLayers().find(l => l.id === 'vzprobe-tracks');
            return {afterSetCurrentTime: a, afterPlaying2s: {currentTime: t.currentTime.value, tNow: S.tNow, filterRange: l2.props.filterRange}}; }""")
        page.wait_for_timeout(500); page.screenshot(path=str(HERE / "shots" / "probe_time_window_30min.png"))
        out["iv_workspace_visibility_toggle"] = page.evaluate("""async () => { const S = __vzprobe; __api.workspace.setVisibility(S.datasetId, false); await new Promise(res => setTimeout(res, 400));
            const l = __api.map.overlay._deck.layerManager.getLayers().find(l => l.id === 'vzprobe-tracks'); const r = {pluginSawVisible: S.visible, layerVisibleProp: l ? l.props.visible : null};
            __api.workspace.setVisibility(S.datasetId, true); return r; }""")
        out["console"] = logs[:20]
        b.close()
finally:
    os.killpg(srv.pid, signal.SIGINT)
    try: srv.wait(timeout=10)
    except Exception: os.killpg(srv.pid, signal.SIGKILL)
(HERE / "results" / "claims_probe.json").write_text(json.dumps(out, indent=1, default=str))
print(json.dumps(out, indent=1, default=str))
