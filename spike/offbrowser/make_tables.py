#!/usr/bin/env python3
"""Build results/tables.md and results/summary.json from the result files. Numbers are copied, never derived
beyond 1000/ms and simple ratios stated in the column header."""
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, 'results')


def load(pattern):
    out = []
    for p in sorted(glob.glob(os.path.join(RES, pattern))):
        with open(p) as f:
            out.append((p, json.load(f)))
    return out


def M(n):
    return f'{n / 1e6:.2f}M'


def f(x, nd=1):
    return '' if x is None else (f'{x:.{nd}f}' if isinstance(x, (int, float)) else str(x))


lines = []
summary = []
P = lines.append

# ------------------------------------------------------------------ O1 in memory
rows = sorted(load('raster/*.json'), key=lambda r: (r[1].get('load', {}).get('vertices', 0), r[0]))
P('## O1 datashader, data in memory (server side: select + rasterise + 8-bit paletted PNG, level 1)\n')
P('| data set | vertices | S1 raster ms by threads (1 / 4 / 8 / 16 / 22) | S1 frame ms / fps | S2 pan-zoom ms med (p95) / fps med (p5) | S3 window ms med (p95) / fps med (p5) | S4 filters ms med (p95) / fps med (p5) | S3 at hub zoom fps med | PNG bytes S1 / S3 | cores busy S1 / S2 / S3 | RSS MB |')
P('|---|---:|---|---|---|---|---|---:|---|---|---:|')
for p, r in rows:
    if 'fatal' in r:
        P(f"| {os.path.basename(p)[:-5]} | | FAILED: {r['fatal']} |")
        continue
    s = r['scenarios']
    ld = r['load']
    bt = s['S1']['by_threads']
    name = os.path.basename(p)[:-5]

    def cell(k):
        x = s[k]
        return f"{f(x['ms_median'])} ({f(x['ms_p95'])}) / {f(x['fps_median'])} ({f(x['fps_p5'])})"
    P(f"| {name} | {M(ld['vertices'])} | {' / '.join(f(bt[k]) for k in sorted(bt, key=int))} | {f(s['S1']['frame']['ms_median'])} / {f(s['S1']['frame']['fps_median'])} | {cell('S2')} | {cell('S3')} | {cell('S4')} | {f(s['S3_hub']['fps_median'])} | "
      f"{s['S1']['frame']['bytes_median']:,} / {s['S3']['bytes_median']:,} | {s['S1']['frame']['cores_busy']} / {s['S2']['cores_busy']} / {s['S3']['cores_busy']} | {r['memory']['peak_rss_mb']:,} |")
    for k in ('S2', 'S3', 'S4'):
        summary.append(dict(alt='O1', host='server raster (datashader), server side only', data=name, vertices=ld['vertices'], scenario=k, fps_median=s[k]['fps_median'], fps_p5=s[k]['fps_p5'], frames=s[k]['frames']))
    summary.append(dict(alt='O1', host='server raster (datashader), server side only', data=name, vertices=ld['vertices'], scenario='S1', fps_median=s['S1']['frame']['fps_median'], fps_p5=s['S1']['frame']['fps_p5'],
                        frames=s['S1']['frame']['frames']))
P('')
P('### O1 extra figures per data set (in memory)\n')
P('| data set | vertices | S2 1 thread fps med | S3 1 thread fps med | S3 segments per frame med / max | S1 line_width 1.5 antialiased ms (best threads / 1 thread) | density by point ms (1 thread / best) | max count in a pixel | store build s (paths + segments) |')
P('|---|---:|---:|---:|---|---|---|---:|---|')
for p, r in rows:
    if 'fatal' in r:
        continue
    s = r['scenarios']
    ld = r['load']
    P(f"| {os.path.basename(p)[:-5]} | {M(ld['vertices'])} | {f(s['S2_1thread']['fps_median'])} | {f(s['S3_1thread']['fps_median'])} | {s['S3']['segments_median']:,} / {s['S3']['segments_max']:,} | "
      f"{f(s['S1']['line_width_1.5_ms'])} / {f(s['S1']['line_width_1.5_ms_1thread'])} | {f(s['S1']['points_ms_1thread'])} / {f(s['S1']['points_ms_best'])} | {s['S1']['max_count']:,} | {ld['build_paths_s']} + {ld['build_segments_s']} |")
P('')
P('### O1 image encodings of the S1 frame (1920x1080)\n')
encs = None
for p, r in rows:
    if 'fatal' in r:
        continue
    e = r['scenarios']['S1']['encodings']
    if encs is None:
        encs = list(e)
        P('| data set | ' + ' | '.join(encs) + ' |')
        P('|---|' + '---|' * len(encs))
    P(f"| {os.path.basename(p)[:-5]} | " + ' | '.join(f"{f(e[k]['ms'])} ms, {e[k]['bytes'] / 1e3:,.0f} kB" for k in encs) + ' |')
P('')

# ------------------------------------------------------------------ O1 browser
rows = load('raster_browser/*.json')
if rows:
    P('## O1 end to end in the browser (headless Chromium showing the server\'s frames on a 2D canvas)\n')
    P('| data set | vertices | format, parallel requests | browser | WebGL renderer string | S1 fps med (p5) / frames | S2 fps med (p5) / frames | S3 fps med (p5) / frames | S4 fps med (p5) / frames | server raster + encode ms med S1 / S2 / S3 | server cores busy | server RSS MB |')
    P('|---|---:|---|---|---|---|---|---|---|---|---:|---:|')
    for p, runs in sorted(rows, key=lambda r: list(r[1].values())[0]['info']['vertices']):
        for run, r in runs.items():
            s = r['scenarios']

            def cell(k):
                x = s.get(k, {})
                return f"{f(x.get('fps_median'))} ({f(x.get('fps_p5'))}) / {x.get('frames')}" if 'fps_median' in x else str(x.get('error', ''))[:40]

            def srv(k):
                x = s.get(k, {})
                return f"{f(x.get('server_raster_ms_median'))}+{f(x.get('server_encode_ms_median'))}" if 'fps_median' in x else ''
            fmt, par = run.split(':')
            P(f"| {r['info']['data']} | {M(r['info']['vertices'])} | {fmt}, {par} | {r['runner']['browser'].split(' (')[0]} | {r['env']['renderer']} | {cell('S1')} | {cell('S2')} | {cell('S3')} | {cell('S4')} | {srv('S1')} / {srv('S2')} / {srv('S3')} | "
              f"{r['runner']['server_cores_busy']} | {r['runner']['server_rss_mb']:,} |")
            for k in ('S1', 'S2', 'S3', 'S4'):
                x = s.get(k, {})
                if 'fps_median' in x:
                    summary.append(dict(alt='O1', host=f'server raster in browser ({fmt}, {par} parallel)', browser=r['runner']['browser'], renderer=r['env']['renderer'], software=r['env']['software'],
                                        data=r['info']['data'], vertices=r['info']['vertices'], scenario=k, fps_median=x['fps_median'], fps_p5=x['fps_p5'], frames=x['frames']))
    P('')

# ------------------------------------------------------------------ O1 DuckDB
rows = sorted(load('duckdb/*.json'), key=lambda r: r[1].get('rows', 0))
if rows:
    P('## O1 from Parquet through DuckDB (every frame starts with a query), then datashader + PNG\n')
    P('| Parquet level | rows | S1 exact: total ms (query / prepare / raster / encode) | S1 file order: total ms (query) | S3 window from Parquet: ms med (p95) / fps med; query / raster ms | S4 from Parquet: ms med / fps med; query ms | S3 from DuckDB in-memory table: ms med / fps med; query ms | S4 table: fps med | one hub-view frame from Parquet: total ms (query) | cores busy S1 / S3 | peak RSS MB |')
    P('|---|---:|---|---|---|---|---|---:|---|---|---:|')
    for p, r in rows:
        s = r['scenarios']
        e = s['S1_exact']
        o = s['S1_file_order']
        a, b, c, d, h = s['S3_parquet'], s['S4_parquet'], s['S3_duckdb_table'], s['S4_duckdb_table'], s['S2_hub_frame_parquet']
        P(f"| {os.path.basename(p)[:-5]} | {M(r['rows'])} | {f(e['ms_median'], 0)} ({f(e['query_ms_median'], 0)} / {f(e['prepare_ms_median'], 0)} / {f(e['raster_ms_median'], 0)} / {f(e['encode_ms_median'], 0)}) | {f(o['ms_median'], 0)} ({f(o['query_ms_median'], 0)}) | "
          f"{f(a['ms_median'])} ({f(a['ms_p95'])}) / {f(a['fps_median'])}; {f(a['query_ms_median'])} / {f(a['raster_ms_median'])} | {f(b['ms_median'])} / {f(b['fps_median'])}; {f(b['query_ms_median'])} | "
          f"{f(c['ms_median'])} / {f(c['fps_median'])}; {f(c['query_ms_median'])} | {f(d['fps_median'])} | {f(h['ms_median'], 0)} ({f(h['query_ms_median'], 0)}) | {e['cores_busy']} / {a['cores_busy']} | {r['memory']['peak_rss_mb']:,} |")
        for k, key in (('S1', 'S1_exact'), ('S3', 'S3_parquet'), ('S4', 'S4_parquet')):
            summary.append(dict(alt='O1', host='server raster from Parquet via DuckDB, server side only', data=os.path.basename(p)[:-5], vertices=r['rows'], scenario=k, fps_median=s[key]['fps_median'], fps_p5=s[key]['fps_p5'],
                                frames=s[key]['frames']))
    P('')
    P('### Density by DuckDB binning (points, country view)\n')
    P('| Parquet level | rows | pixel grid 1920x1080 from Parquet: query ms + fill ms (cells) | grid 480x270 from Parquet: query ms | grid 1920x1080 from DuckDB table: query ms | windowed grid frames from Parquet: ms med / fps med | H3 full day query ms (cells): res 5 / 6 / 7 / 8 | H3 res 6 windowed frames: ms med / fps med |')
    P('|---|---:|---|---:|---:|---|---|---|')
    for p, r in rows:
        g = r['scenarios']['grid_binning']
        h = r['scenarios'].get('h3_binning')
        a, b, c = g['parquet_1920x1080'], g['parquet_480x270'], g['duckdb_table_1920x1080']
        w = g['S3_window_frames_parquet']
        hs = ' / '.join(f"{f(h[f'res{k}_full_day']['query_ms'], 0)} ({h[f'res{k}_full_day']['cells']:,})" for k in (5, 6, 7, 8)) if h else 'not run'
        hw = f"{f(h['res6_S3_window_frames']['ms_median'])} / {f(h['res6_S3_window_frames']['fps_median'])}" if h else ''
        P(f"| {os.path.basename(p)[:-5]} | {M(r['rows'])} | {f(a['query_ms'], 0)} + {f(a['fill_ms'])} ({a['cells']:,}) | {f(b['query_ms'], 0)} | {f(c['query_ms'], 0)} | {f(w['ms_median'])} / {f(w['fps_median'])} | {hs} | {hw} |")
    P('')

# ------------------------------------------------------------------ O2 native
rows = load('native/*/*.json')
if rows:
    P('## O2 native GPU: wgpu-py + own WGSL shader, offscreen on Vulkan, 1920x1080\n')
    P('| adapter (as reported by wgpu) | type | MSAA | frame sync | data set | vertices | buffers / GPU MB | load s (read+pack / device / upload+first frame) | S1 fps med (p5) / frames | S2 fps med (p5) / frames | S3 fps med (p5) / frames | S4 fps med (p5) / frames | S1 ms med | pixels drawn S1 | peak RSS MB | NVIDIA MiB |')
    P('|---|---|---:|---|---|---:|---|---|---|---|---|---|---:|---:|---:|---:|')

    def key(r):
        a = r[1].get('adapter', {})
        return (a.get('device', ''), r[1]['params']['msaa'], r[1]['params']['sync'], r[1].get('load', {}).get('vertices', 0))
    for p, r in sorted(rows, key=key):
        tag = os.path.basename(os.path.dirname(p))
        if tag.startswith('smoke'):
            continue
        a = r.get('adapter', {})
        ld = r.get('load', {})
        s = r.get('scenarios', {})
        name = os.path.basename(p)[:-5]

        def cell(k):
            x = s.get(k)
            return f"{f(x['fps_median'])} ({f(x['fps_p5'])}) / {x['frames']}" if x else ''
        fatal = f" FAILED: {r['fatal'][:160]}" if 'fatal' in r else ''
        P(f"| {a.get('device', '?')} | {a.get('adapter_type', '?')} | {r['params']['msaa']} | {r['params']['sync']} | {name}{fatal} | {M(ld.get('vertices', 0))} | {ld.get('buffers', '')} / {ld.get('gpu_buffer_bytes', 0) / 1e6:,.0f} | "
          f"{f(ld.get('read_s', 0) + ld.get('pack_s', 0), 2)} / {f(ld.get('device_s'), 2)} / {f(ld.get('upload_first_frame_s'), 2)} | {cell('S1')} | {cell('S2')} | {cell('S3')} | {cell('S4')} | {f(s.get('S1', {}).get('ms_median'), 2)} | "
          f"{f(100 * s['S1']['coverage']) + ' %' if 'S1' in s else ''} | {r.get('memory', {}).get('peak_rss_mb', '')} | {r.get('memory', {}).get('nvidia_used_delta_mib', '')} |")
        for k, x in s.items():
            summary.append(dict(alt='O2', host=f"native wgpu-py (MSAA {r['params']['msaa']}, sync {r['params']['sync']})", renderer=f"{a.get('device')} / {a.get('backend_type')} / {a.get('description')}",
                                software=r.get('software'), data=name, vertices=ld.get('vertices'), scenario=k, fps_median=x['fps_median'], fps_p5=x['fps_p5'], frames=x['frames'], load_s=ld.get('total_s')))
    P('')

rows = load('pygfx/*/*.json')
if rows:
    P('## O2 native GPU: pygfx (stock line material), offscreen on Vulkan, 1920x1080\n')
    P('| adapter | data set | vertices | first frame s | S1 fps med (p5) / frames | S1 with full image read-back fps med | S2 fps med (p5) / frames | peak RSS MB |')
    P('|---|---|---:|---:|---|---:|---|---:|')
    for p, r in sorted(rows, key=lambda r: (r[1].get('adapter', {}).get('device', ''), r[1]['load'].get('vertices', 0))):
        s = r.get('scenarios', {})
        a = r.get('adapter', {})

        def cell(k):
            x = s.get(k)
            return f"{f(x['fps_median'])} ({f(x['fps_p5'])}) / {x['frames']}" if x else ''
        fatal = f" FAILED: {r['fatal'][:200]}" if 'fatal' in r else ''
        P(f"| {a.get('device', r['params']['gpu'])} | {os.path.basename(p)[:-5]}{fatal} | {M(r['load']['vertices'])} | {f(r['load'].get('first_frame_s'), 2)} | {cell('S1')} | {f(s.get('S1full', {}).get('fps_median'))} | {cell('S2')} | {r['memory']['peak_rss_mb']} |")
        for k, x in s.items():
            summary.append(dict(alt='O2', host='native pygfx', renderer=f"{a.get('device')} / {a.get('backend_type')} / {a.get('description')}", data=os.path.basename(p)[:-5], vertices=r['load']['vertices'], scenario=k,
                                fps_median=x['fps_median'], fps_p5=x['fps_p5'], frames=x['frames']))
    P('')

with open(os.path.join(RES, 'tables.md'), 'w') as fh:
    fh.write('\n'.join(lines) + '\n')
with open(os.path.join(RES, 'summary.json'), 'w') as fh:
    json.dump(summary, fh, indent=1)
print('\n'.join(lines))
