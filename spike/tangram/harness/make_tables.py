"""Summarise results/stock*.json as Markdown tables (stdout) and results/summary.json."""
import glob, json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
rows = []
for f in sorted(glob.glob(str(HERE / "results" / "stock*.json"))):
    d = json.load(open(f))
    if "_smoke" in d["name"] or "_old" in d["name"]: continue
    rows.append(d)
order = ["real_100k", "real_250k", "real_500k", "real_1M", "real_L2_full", "real_2M", "real_L1_full", "real_5M", "synth_10M"]
rows.sort(key=lambda d: (d["name"].split("_")[0], d["gpu"], d["dpr"], order.index(d["set"]) if d["set"] in order else 99))
def g(d, *ks, default=None):
    for k in ks:
        if not isinstance(d, dict) or k not in d: return default
        d = d[k]
    return d
def fps(s):
    if not s or "error" in s: return "failed" if s else "-"
    if "fps_interval" not in s: return "-"
    return f'{s["fps_interval"]["median"]:.1f} / {s["fps_interval"]["p5"]:.1f} ({s["cost_ms"]["median"]:.1f} ms, {s["frames"]} fr)'
print("| path | GPU | dpr | set | vertices | load: parse / +draw / total s | JS heap MB | renderer RSS peak MB | deck buffers MB | S1 map+deck | S1 deck only | S2 | S3 stock playback | S4 hide category ms | S5 pick median/p95 ms | disturbed? |")
print("|---|---|---|---|---:|---|---:|---:|---:|---|---|---|---|---:|---|---|")
summary = []
for d in rows:
    S = d.get("scenarios", {}); L = d.get("load")
    mode = "csv" if d["name"].startswith("stockcsv") else "push"
    load = f'{L["drop_to_parsed_s"]:.1f} / {L["parsed_to_first_draw_s"]:.1f} / {L["drop_to_first_draw_s"]:.1f}' if L else "FAILED: " + str(g(d, "load_failed", "error", default="?"))[:60].replace("\n", " ")
    dist = max([s.get("gpu_busy_foreign", 0) for s in S.values() if isinstance(s, dict)] + [0])
    pick = S.get("S5_pick"); pk = f'{pick["median_ms"]:.1f} / {pick["p95_ms"]:.1f} ({pick["hits"]}/{pick["n"]} hit)' if pick and "median_ms" in pick else "-"
    print(f'| {mode} | {d["gpu"]} | {d["dpr"]:g} | {d["set"]} | {d["input"]["points"]:,} | {load} | {g(d,"mem_after_load","usedJSHeapMB",default="-")} | {g(d,"peak_rss_during_load_mb","renderer",default=g(d,"load_failed","peak_rss_mb","renderer",default="-"))} | {g(d,"mem_after_load","deckBufferMB",default="-")} | {fps(S.get("S1_map_and_deck"))} | {fps(S.get("S1_deck_only"))} | {fps(S.get("S2_panzoom"))} | {fps(S.get("S3_stock_playback"))} | {g(S,"S4_stock_category_hide","hide_one_category_ms",default="-")} | {pk} | {"max foreign GPU share %.2f" % dist if dist > 0.08 else "no"} |')
    summary.append({"name": d["name"], "mode": mode, "gpu": d["gpu"], "dpr": d["dpr"], "set": d["set"], "points": d["input"]["points"], "renderer": g(d, "webgl", "renderer"), "browser": d.get("browser"),
                    "load": L, "load_failed": d.get("load_failed"), "scenarios": {k: ({kk: v.get(kk) for kk in ("frames", "fps_interval", "fps_cost", "cost_ms", "deck_ms", "map_ms", "gpu_busy_foreign", "hide_one_category_ms", "median_ms", "p95_ms", "hits", "n", "error")} if isinstance(v, dict) else v) for k, v in S.items()},
                    "mem_after_load": d.get("mem_after_load"), "peak_rss_during_load_mb": d.get("peak_rss_during_load_mb"), "started": d.get("started"), "loadavg_start": d.get("loadavg_start")})
(HERE / "results" / "summary.json").write_text(json.dumps(summary, indent=1))
