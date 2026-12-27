"""Benchmark tangram 0.6.0's stock recorded-data path B: drop a trajectory CSV on the page.
usage: bench_stock.py SET [--gpu intel|nvidia] [--dpr 1] [--tag x] [--timeout 600]"""
import argparse, json, subprocess, sys, threading, time
from common import *
import gpuload, psutil

ap = argparse.ArgumentParser()
ap.add_argument("set"); ap.add_argument("--gpu", default="intel"); ap.add_argument("--dpr", type=float, default=1)
ap.add_argument("--tag", default=""); ap.add_argument("--timeout", type=int, default=600)
ap.add_argument("--url", default="http://127.0.0.1:42346/"); ap.add_argument("--skip", default="")
ap.add_argument("--mode", default="csv", choices=["csv", "push"], help="csv: drop a CSV on the page (PathLayer). push: Python Session.push(ScatterLayer) (ScatterplotLayer)")
ap.add_argument("--profile", action="store_true", help="CPU-profile 4 s of stock playback and store the top self-time functions")
a = ap.parse_args()
man = json.loads((HERE / "stockdata" / "manifest.json").read_text())[a.set]
csv = str(HERE / "stockdata" / f"{a.set}.csv")
name = f"stock{a.mode}_{a.set}_{a.gpu}_dpr{a.dpr:g}{a.tag}"
srv = None
if a.mode == "push":
    import signal, urllib.request
    a.url = "http://127.0.0.1:42386/"
    srv = subprocess.Popen([str(HERE / "env/bin/python"), str(HERE / "harness/push_server.py"), str(HERE / "run/tangram.push.toml"), str(HERE / "stockdata" / f"{a.set}.parquet"), a.set, "--wait-signal"],
                           stdout=subprocess.PIPE, stderr=open(HERE / "logs" / "serve_push.log", "w"), text=True, env=dict(os.environ, XDG_CACHE_HOME=str(HERE / "run" / "cache")), start_new_session=True)
    assert read_marker(srv, ["READY"], 60) == "READY"
    import atexit
    def _stop():
        try: os.killpg(srv.pid, signal.SIGINT); srv.wait(timeout=10)
        except Exception:
            try: os.killpg(srv.pid, signal.SIGKILL)
            except Exception: pass
    atexit.register(_stop)
res = {"name": name, "host": "tangram stock", "path": "CSV drag-and-drop -> PathLayer (tangram_explore 0.6.0)" if a.mode == "csv" else "Python Session.push(ScatterLayer) -> Parquet over HTTP -> ScatterplotLayer (tangram_explore 0.6.0)", "set": a.set, "input": man,
       "gpu": a.gpu, "dpr": a.dpr, "foreign_browser_procs_at_start": other_browsers(), "scenarios": {}, "errors": []}
out = HERE / "results" / f"{name}.json"
def save(): out.write_text(json.dumps(res, indent=1, default=str))

with sync_playwright() as p:
    b, ctx, page = launch(p, a.gpu, uncapped=False, width=1920, height=1130, dpr=a.dpr)
    res["browser"] = "Chromium " + b.version + " (Playwright build 1260, headless)"
    crashed = []
    page.on("crash", lambda *_: crashed.append(time.time()))
    T0 = time.time()
    page.on("framenavigated", lambda f: res["errors"].append(f"[navigated t={time.time()-T0:.1f}s] {f.url}"[:300]))
    page.on("console", lambda m: res["errors"].append(f"[{m.type} t={time.time()-T0:.1f}s] {m.text}"[:300]) if m.type in ("warning", "log") else None)
    page.on("console", lambda m: res["errors"].append(f"[{m.type}] {m.text}"[:400]) if m.type in ("error",) else None)
    page.on("pageerror", lambda e: res["errors"].append(f"[pageerror] {e}"[:400]))
    page.on("dialog", lambda d: (res["errors"].append(f"[dialog] {d.message}"[:400]), d.accept()))
    page.add_init_script(path=str(HERE / "harness" / "init.js"))
    page.goto(a.url, wait_until="load")
    page.wait_for_function("() => { const api = document.querySelector('#app')?.__vue_app__?._context?.provides?.tangramApi; return api && api.map.map.value && api.map.map.value.loaded() && api.import && api.import.importers && api.import.importers.size >= 5; }", timeout=60000)
    page.add_script_tag(path=str(HERE / "harness" / "bench.js"))
    res["webgl"] = page.evaluate(RENDERER_JS)
    res["env"] = page.evaluate("""async () => { const B = __bench; const core = await import('@deck.gl/core');
        const c = B.deck.canvas, m = B.map.getCanvas();
        return {deck: core.VERSION, maplibre: B.map.version, interleaved: B.interleaved, deckCanvas: [c.width, c.height], mapCanvas: [m.width, m.height],
                cssSize: [c.clientWidth, c.clientHeight], dpr: devicePixelRatio, style: B.map.getStyle().name, lumaRenderer: B.deck.device.info.renderer}; }""")
    print(name, res["webgl"]["renderer"], res["env"], flush=True)
    browser_pid = globals()['browser_pid']()
    res['browser_pid_found'] = bool(browser_pid)
    peak = {"renderer": 0, "gpu-process": 0}; stop = []
    def sampler():
        while not stop:
            r = proc_tree_rss(browser_pid) if browser_pid else {}
            for k in peak: peak[k] = max(peak[k], r.get(k, 0))
            time.sleep(0.25)
    th = threading.Thread(target=sampler, daemon=True); th.start()
    page.evaluate("() => { __bench.country(); }"); page.wait_for_timeout(2500)
    res["scenarios"]["S0_empty_baseline"] = page.evaluate("() => __bench.run(4000, () => __bench.forceRedraw())")
    res["loadavg_start"] = os.getloadavg()
    try: res["nvidia_util_start"] = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception: pass
    res["intel_gpu_foreign_busy_start"] = gpuload.Guard("intel", lambda: set()).foreign_now(1.0)
    res["started"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    res["scenarios"]["S0_empty_baseline"]["note"] = "no data loaded: basemap + empty deck canvas redrawn every frame; shows the fixed cost of the measurement (two GPU syncs) and of the basemap"
    print("S0", json.dumps(res["scenarios"]["S0_empty_baseline"]), flush=True)
    res["mem_before"] = page.evaluate("() => { gc(); return __bench.mem(); }")
    res["rss_before"] = proc_tree_rss(browser_pid) if browser_pid else None

    # ---- load: a real file drop through the DevTools protocol (the stock FileDropTarget handles it)
    cdp = ctx.new_cdp_session(page)
    data = {"items": [], "files": [csv], "dragOperationsMask": 1}
    t0 = time.time()
    try:
        if a.mode == "csv":
            for typ in ("dragEnter", "dragOver", "drop"):
                cdp.send("Input.dispatchDragEvent", {"type": typ, "x": 900, "y": 600, "data": data})
        else:
            reqs = {}
            page.on("request", lambda r: reqs.setdefault(r.url, {"t_req": time.time()}) if "/explore/data/" in r.url else None)
            page.on("requestfinished", lambda r: reqs[r.url].update(t_done=time.time(), sizes=r.sizes()) if r.url in reqs else None)
            page.evaluate("() => { __bench.marks.drop = performance.now(); }")
            t_sig = time.time(); os.kill(srv.pid, signal.SIGUSR1)
            line = read_marker(srv, ["PUSHED", "PUSH_FAILED"], a.timeout); res["push"] = {"server_line": line, "server_push_wall_s": round(time.time() - t_sig, 3)}
            print("push:", line, flush=True)
            if not line.startswith("PUSHED"): raise RuntimeError("push failed: " + line)
        page.wait_for_function("() => __bench.marks.first_draw || __bench.importFailed", timeout=a.timeout * 1000, polling=250)
        res["load"] = page.evaluate("""() => { const m = __bench.marks; const r = x => Math.round(x)/1000;
            return {drop_to_parsed_s: r(m.parsed - m.drop), parsed_to_first_draw_s: r(m.first_draw - m.parsed), drop_to_first_draw_s: r(m.first_draw - m.drop), firstLayer: __bench.firstLayer}; }""")
        res["load"]["wall_s_python"] = round(time.time() - t0, 2)
        if a.mode == "push":
            res["push"]["parquet_request"] = [{"fetch_s": round(v.get("t_done", 0) - v["t_req"], 3), "since_signal_s": round(v["t_req"] - t_sig, 3), "sizes": v.get("sizes")} for v in reqs.values()]
    except Exception as e:
        res["load_failed"] = {"after_s": round(time.time() - t0, 1), "error": str(e)[:500], "crashed": bool(crashed), "peak_rss_mb": dict(peak)}
        try: res["load_failed"]["marks"] = page.evaluate("() => __bench.marks", ); res["load_failed"]["mem"] = page.evaluate("() => __bench.mem()"); res["load_failed"]["layers"] = page.evaluate("() => __bench.layers().map(l => ({id: l.id, n: l.n}))"); res["load_failed"]["toasts"] = page.evaluate("() => [...document.querySelectorAll('[class*=toast],[class*=error],[role=alert]')].map(e => e.innerText.slice(0, 200)).slice(0, 5)")
        except Exception as e2: res["load_failed"]["page_state_error"] = str(e2)[:200]
        print("LOAD FAILED", res["load_failed"], flush=True)
        stop.append(1); save()
        try: page.screenshot(path=str(HERE / "shots" / f"{name}_FAILED.png"), timeout=5000)
        except Exception: pass
        b.close(); sys.exit(0)
    print("load", res["load"], flush=True)
    page.wait_for_timeout(2500)   # stock fitBounds animation + basemap tiles
    res["peak_rss_during_load_mb"] = dict(peak); stop.append(1)
    res["mem_after_load"] = page.evaluate("() => { gc(); return __bench.mem(); }")
    res["rss_after_load"] = proc_tree_rss(browser_pid) if browser_pid else None
    res["layers"] = page.evaluate("() => __bench.layers()")
    res["dataset"] = page.evaluate("""() => __bench.api.workspace.datasets.value.map(d => ({kind: d.kind, label: d.label, timeRange: d.timeRange, style: {...d.style, category_colors: Object.keys(d.style.category_colors||{}).length},
        stats: d.payload.stats, fields: d.payload.fields}))""")
    print(res["mem_after_load"], res["rss_after_load"], res["dataset"], flush=True)
    save()
    shot = lambda s: page.screenshot(path=str(HERE / "shots" / f"{name}_{s}.png"))
    S = res["scenarios"]; skip = a.skip.split(",")
    def own_pids():
        try: return {browser_pid} | {c.pid for c in psutil.Process(browser_pid).children(recursive=True)}
        except Exception: return set()
    guard = gpuload.Guard(a.gpu, own_pids)
    def run(key, js, note, tries=2):
        if key in skip: return
        best = None; attempts = []
        for i in range(tries):
            waited = guard.wait_quiet()
            try:
                r, info = guard.measure(lambda: page.evaluate(js))
            except Exception as e:
                S[key] = {"error": str(e)[:300], "note": note}; print(key, "ERROR", str(e)[:300], flush=True); save(); return
            r.update(info); r["waited_for_quiet_gpu_s"] = waited; r["loadavg1"] = os.getloadavg()[0]
            attempts.append(info["gpu_busy_foreign"])
            if best is None or info["gpu_busy_foreign"] < best["gpu_busy_foreign"]: best = r
            if info["gpu_busy_foreign"] <= 0.08 or "hide_one_category_ms" in r: break
        best["note"] = note; best["foreign_gpu_share_per_attempt"] = attempts; S[key] = best
        print(key, json.dumps(best), flush=True); save()

    # ---- S1 static country view, redraw forced every frame
    page.evaluate("() => { __bench.api.time.pause(); __bench.country(); }"); page.wait_for_timeout(3000)
    run("S1_map_and_deck", "() => __bench.run(10000, () => __bench.forceRedraw())", "static country view; basemap and deck canvas both redrawn every frame")
    run("S1_deck_only", "() => __bench.run(10000, () => __bench.forceDeckOnly())", "static country view; only the deck.gl canvas redrawn (what overlaid mode needs when only deck props change)")
    shot("S1")
    # ---- S2 pan and zoom with MapLibre's own camera animation: 5 s in, 5 s back
    run("S2_panzoom", "() => __bench.run(10000, f => { __bench.map.jumpTo(__bench.zoomPath(f)); })",
        "camera set every frame along the shared benchmark's path: country (zoom 5.6) -> Frankfurt (zoom 10.5) -> country, 10 s")
    page.evaluate("() => { __bench.map.jumpTo(__bench.hub); }"); page.wait_for_timeout(2500); shot("S2_hub")
    page.evaluate("() => { __bench.country(); }"); page.wait_for_timeout(1500)
    # ---- S3 stock playback: timeline plays the whole day in 10 s (moving markers; paths are NOT time-filtered in stock)
    if a.mode == "push": skip += ["S3_stock_playback", "S4_stock_category_hide"]; S["S3_S4_not_possible"] = {"note": "a pushed table is drawn as points (ScatterplotLayer); it has no time dimension in the viewer, no paths and no filters"}
    run("S3_stock_playback", """async () => { const B = __bench, t = B.api.time; const r = t.availableRange.value; if (!r) return {error: 'no time range'};
        t.fitToRange(r, {anchor: 'start'}); t.play(); t.setPlaybackSpeed((r.stop - r.start) / 10);
        const out = await B.run(10000, () => {}); out.isPlayingAtEnd = t.isPlaying.value; out.timeFrac = (t.currentTime.value - r.start) / (r.stop - r.start);
        out.markerLayer = B.layers().filter(l => /^explore-current/.test(l.id)); t.pause(); return out; }""",
        "stock timeline playback, speed = day/10 s; tangram redraws a current-position marker per flight; the paths stay fully drawn")
    if a.mode == "csv":
        page.evaluate("() => { const t = __bench.api.time, r = t.availableRange.value; t.setCurrentTime(r.start + 0.5 * (r.stop - r.start)); }"); page.wait_for_timeout(1500); shot("S3_mid")
    if a.profile:
        cdp.send("Profiler.enable"); cdp.send("Profiler.setSamplingInterval", {"interval": 500}); cdp.send("Profiler.start")
        page.evaluate("""async () => { const t = __bench.api.time, r = t.availableRange.value; t.fitToRange(r, {anchor: 'start'}); t.play(); t.setPlaybackSpeed((r.stop - r.start) / 10);
            await new Promise(r => setTimeout(r, 4000)); t.pause(); }""")
        prof = cdp.send("Profiler.stop")["profile"]
        dts = prof["timeDeltas"]; ids = prof["samples"]; nodes = {n["id"]: n for n in prof["nodes"]}
        agg = {}
        for i, d in zip(ids, dts):
            cf = nodes[i]["callFrame"]; k = (cf["functionName"] or "(anonymous)", cf["url"].split("/")[-1], cf["lineNumber"], cf["columnNumber"])
            agg[k] = agg.get(k, 0) + d
        tot = sum(agg.values())
        res["S3_cpu_profile_top"] = [{"fn": k[0], "file": k[1], "line": k[2], "col": k[3], "self_ms": round(v / 1000, 1), "share": round(v / tot, 3)} for k, v in sorted(agg.items(), key=lambda kv: -kv[1])[:14]]
        byfile = {}
        for k, v in agg.items(): byfile[k[1] or k[0]] = byfile.get(k[1] or k[0], 0) + v
        res["S3_cpu_profile_by_file"] = {k: round(v / tot, 3) for k, v in sorted(byfile.items(), key=lambda kv: -kv[1])[:8]}
        print("profile", json.dumps(res["S3_cpu_profile_top"][:8]), json.dumps(res["S3_cpu_profile_by_file"]), flush=True); save()
    # ---- S4 not possible in stock; measure the one CPU-side filter stock has: hide one category of a property column
    run("S4_stock_category_hide", """async () => { const B = __bench; const ds = B.api.workspace.datasets.value.find(d => d.kind === 'trajectories');
        const before = B.drawCount; const t0 = performance.now();
        B.api.workspace.update(ds.id, e => { e.style = {...e.style, category_field: 'name', hidden_categories: {overflight: true}}; return e; });
        await new Promise(res => { const w = () => { const l = B.deck.layerManager.getLayers().find(l => /^explore-layer-/.test(l.id)); if (B.drawCount > before && l && l.props.data.length < ds.payload.trajectories.length && l.isLoaded) res(); else requestAnimationFrame(w); }; requestAnimationFrame(w); });
        const dt = performance.now() - t0; const l = B.deck.layerManager.getLayers().find(l => /^explore-layer-/.test(l.id));
        return {hide_one_category_ms: Math.round(dt), paths_before: ds.payload.trajectories.length, paths_after: l.props.data.length}; }""",
        "stock has no altitude filter and no GPU filter; hiding a category rebuilds the PathLayer on the CPU (one-off time, not a frame rate)")
    page.wait_for_timeout(1000)
    if a.mode == "csv": shot("S4_category_hidden")
    if a.mode == "csv": page.evaluate("""() => { const B = __bench; const ds = B.api.workspace.datasets.value.find(d => d.kind === 'trajectories'); B.api.workspace.update(ds.id, e => { e.style = {...e.style, category_field: 'id', hidden_categories: {}}; return e; }); }""")
    page.wait_for_timeout(3000)
    # ---- S5 picking
    page.evaluate("() => { __bench.country(); }"); page.wait_for_timeout(1500)
    run("S5_pick", "() => { const c = __bench.deck.canvas; return __bench.pick(__bench.pickPoints(c.clientWidth, c.clientHeight)); }", "deck.pickObject (radius 3 px) at the shared benchmark's 20 fixed positions, country view, after one warm-up pick")
    res["dom_elements"] = page.evaluate("() => document.querySelectorAll('*').length")
    res["mem_end"] = page.evaluate("() => { gc(); return __bench.mem(); }")
    res["rss_end"] = proc_tree_rss(browser_pid) if browser_pid else None
    res["foreign_browser_procs_at_end"] = other_browsers()
    save(); b.close()
print("saved", out)
