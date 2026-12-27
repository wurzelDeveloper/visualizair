"""Claim (v): what works without Redis? Functional test only, 100k vertices, no timings. Starts tangram through push_server.py with a
redis_url that points at a closed port."""
import json, os, select, signal, subprocess, sys, time, urllib.request
from common import *

CFG = HERE / "run" / "noredis" / "tangram.toml"   # server 42376, channel 42377, redis 46399 (nothing listens)
URL = "http://127.0.0.1:42376/"
out = {"redis_port_open": subprocess.run(["bash", "-c", "ss -ltn | grep -c ':46399 '"], capture_output=True, text=True).stdout.strip() != "0"}
srv = subprocess.Popen([str(HERE / "env/bin/python"), str(HERE / "harness/push_server.py"), str(CFG), str(HERE / "stockdata/real_100k.parquet"), "pushed_100k", "--wait-signal"],
                       stdout=subprocess.PIPE, stderr=open(HERE / "logs" / "serve_noredis_browser.log", "w"), text=True,
                       env=dict(os.environ, XDG_CACHE_HOME=str(HERE / "run" / "cache")), start_new_session=True)
try:
    out["server_ready_line"] = read_marker(srv, ["READY"], 30)
    with sync_playwright() as p:
        b, ctx, page = launch(p, "intel", width=1920, height=1130)
        logs = []
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"[:300]))
        page.on("pageerror", lambda e: logs.append(f"[pageerror] {e}"[:300]))
        page.add_init_script(path=str(HERE / "harness" / "init.js"))
        page.goto(URL, wait_until="load")
        try:
            page.wait_for_function("() => { const api = document.querySelector('#app')?.__vue_app__?._context?.provides?.tangramApi; return api && api.map.map.value && api.map.map.value.loaded() && api.import && api.import.importers && api.import.importers.size >= 5; }", timeout=30000)
            out["frontend_ready"] = True
        except Exception as e:
            out["frontend_ready"] = False; out["frontend_wait_error"] = str(e)[:200]
        out["webgl"] = page.evaluate(RENDERER_JS)
        out["state"] = page.evaluate("""() => { const api = document.querySelector('#app')?.__vue_app__?._context?.provides?.tangramApi; if (!api) return null;
            return {importers: api.import?.importers ? [...api.import.importers.keys()] : null, widgets: Object.fromEntries(Object.entries(api.ui.widgets).map(([k, v]) => [k, v.map(w => w.id)])),
                    connectionId: api.realtime.getConnectionId(), plugins: Object.keys(api.manifest.plugins), bodyText: document.body.innerText.slice(0, 300)}; }""")
        if out["frontend_ready"]:
            page.add_script_tag(path=str(HERE / "harness" / "bench.js"))
            cdp = ctx.new_cdp_session(page)
            data = {"items": [], "files": [str(HERE / "stockdata/real_100k.csv")], "dragOperationsMask": 1}
            for typ in ("dragEnter", "dragOver", "drop"):
                cdp.send("Input.dispatchDragEvent", {"type": typ, "x": 900, "y": 600, "data": data})
            try:
                page.wait_for_function("() => __bench.marks.first_draw", timeout=60000)
                out["csv_drop_draws"] = page.evaluate("() => __bench.layers().map(l => ({id: l.id.slice(0, 16), type: l.type, n: l.n}))")
            except Exception as e:
                out["csv_drop_draws"] = "FAILED " + str(e)[:200]
            os.kill(srv.pid, signal.SIGUSR1)
            out["python_session_push"] = read_marker(srv, ["PUSHED", "PUSH_FAILED"], 25)
            page.wait_for_timeout(3000)
            out["datasets_in_browser_after_push"] = page.evaluate("() => __bench.api.workspace.datasets.value.map(d => ({kind: d.kind, label: d.label}))")
            page.screenshot(path=str(HERE / "shots" / "noredis_csv_drop_100k.png"))
        out["console"] = [l for l in logs if "error" in l.lower() or "fail" in l.lower() or "ws" in l.lower()][:12]
        b.close()
finally:
    try: os.killpg(srv.pid, signal.SIGINT); srv.wait(timeout=8)
    except Exception:
        try: os.killpg(srv.pid, signal.SIGKILL)
        except Exception: pass
log = (HERE / "logs" / "serve_noredis_browser.log").read_text()
import re
log = re.sub(r"\x1b\[[0-9;]*m", "", log)
out["server_log_error_lines"] = [l.strip()[:220] for l in log.splitlines() if re.search(r"ERROR|WARN|Error|refused", l)][:12]
(HERE / "results" / "noredis_test.json").write_text(json.dumps(out, indent=1, default=str))
print(json.dumps(out, indent=1, default=str))
