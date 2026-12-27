#!/usr/bin/env python3
"""Collect results/<tag>/*.json into results/summary.json and results/tables.md."""
import glob
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SCN = ['S1', 'S2', 'S3', 'S4']


def load():
    rows = []
    for p in sorted(glob.glob(os.path.join(HERE, 'results', '*', '*.json'))):
        tag = os.path.basename(os.path.dirname(p))
        if tag.startswith('smoke') or tag.startswith('_'):
            continue
        d = json.load(open(p))
        src = d if not d.get('fatal') else (d.get('partial') or {})
        P = src.get('params') or {}
        env = src.get('env') or {}
        ld = src.get('load') or {}
        run = d.get('runner') or {}
        extra = {k: v for k, v in dict(re.findall(r'[?&]([a-z0-9A-Z]+)=([^&]*)', run.get('url', ''))).items()
                 if k not in ('data', 'api', 'variant', 'host', 'scenarios', 'autorun', 'tag', 'pp')}
        row = {
            'file': os.path.relpath(p, HERE), 'tag': tag, 'gpu': run.get('gpu'), 'backend': run.get('backend'),
            'browser': run.get('browser'), 'renderer': env.get('renderer'), 'software': env.get('software'),
            'data': P.get('data'), 'api': P.get('api'), 'variant': P.get('variant'), 'host': P.get('host'),
            'extra': extra, 'canvas': env.get('canvasPx'), 'dpr': env.get('devicePixelRatio'),
            'vertices': ld.get('vertices'), 'flights': ld.get('flights'), 'fatal': d.get('fatal') or src.get('fatal'),
            'errors': (src.get('errors') or [])[:3],
            'load': {k: ld.get(k) for k in ('fetch_ms', 'parse_ms', 'build_ms', 'compile_ms', 'upload_ms', 'first_draw_ms', 'total_ms', 'gpu_buffer_bytes', 'gpu_bytes_per_vertex', 'file_bytes')},
            'heap_after_run': ((src.get('memory') or {}).get('after_run') or {}).get('usedJSHeapSize'),
            'peaks': run.get('process_peaks'), 'end': run.get('process_end'), 'raf_idle_hz': env.get('rafBaselineHz'),
            'frame_loop': env.get('frameLoop'), 'floor': env.get('floor'), 'wall_s': run.get('wall_s'), 'screenshots': run.get('screenshots'),
            'scenarios': {}, 'checks': src.get('checks'),
        }
        for k, v in (src.get('scenarios') or {}).items():
            if 'fps_median' in v:
                cov = v.get('coverage') or v.get('coverage_hub') or {}
                od = v.get('overdraw') or v.get('overdraw_hub') or {}
                row['scenarios'][k] = {'fps_median': v['fps_median'], 'fps_p5': v['fps_p5'], 'frames': v['frames'],
                                       'draw_ms_median': v['work_ms']['median'], 'draw_ms_p95': v['work_ms']['p95'],
                                       'gpu_time_ms': (v.get('gpu_time_ms') or {}).get('median'),
                                       'coverage': cov.get('fraction'), 'fragments': od.get('fragments'),
                                       'max_overdraw': od.get('max_per_pixel'),
                                       'vertices_submitted': v.get('mean_vertices_submitted'),
                                       'category_check': v.get('category_check')}
            elif 'pick_ms' in v:
                row['scenarios'][k] = {'pick_ms_median': v['pick_ms']['median'], 'pick_ms_p95': v['pick_ms']['p95'],
                                       'roundtrip_ms_median': (v.get('roundtrip_ms') or {}).get('median'), 'hit': v['hit'], 'picks': v['picks']}
            else:
                row['scenarios'][k] = {'error': v.get('error') or v.get('skipped') or str(v)[:200]}
        rows.append(row)
    return rows


def fmt(x, nd=1):
    if x is None:
        return ''
    return f'{x:.{nd}f}'


def cell(s):
    if not s:
        return 'not measured'
    if 'error' in s:
        return 'FAILED'
    return f"{fmt(s['fps_median'])} / {fmt(s['fps_p5'])}"


def table(rows, title, note=''):
    out = [f'### {title}', '']
    if note:
        out += [note, '']
    out.append('| data set | vertices | GPU | api, variant | host | options | S1 | S2 | S3 | S4 | S5 pick ms | load ms (fetch/parse/build/upload/first) | GPU buffers MB | renderer RSS peak / end MB | GPU proc RSS peak MB | frames S1 |')
    out.append('|---|---:|---|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|')
    for r in rows:
        sc = r['scenarios']
        s5 = sc.get('S5')
        s5c = 'not measured' if not s5 else ('FAILED' if 'error' in s5 else f"{fmt(s5['pick_ms_median'], 2)} ({s5['hit']}/{s5['picks']})")
        ld = r['load']
        opt = ' '.join(f'{k}={v}' for k, v in sorted(r['extra'].items())) or '-'
        if r.get('canvas') and (r['canvas'] != '1920x1080' or r.get('dpr') != 1):
            opt += f" [{r['canvas']} dpr {r.get('dpr')}]"
        peaks, end = r.get('peaks') or {}, r.get('end') or {}
        fatal = f" **{r['fatal'][:60]}**" if r.get('fatal') else ''
        out.append(f"| {r['data']}{fatal} | {r['vertices'] or ''} | {r['gpu']} | {r['api']} {r['variant']} | {r['host']} | {opt} | "
                   f"{cell(sc.get('S1'))} | {cell(sc.get('S2'))} | {cell(sc.get('S3'))} | {cell(sc.get('S4'))} | {s5c} | "
                   f"{fmt(ld.get('total_ms'), 0)} ({fmt(ld.get('fetch_ms'), 0)}/{fmt(ld.get('parse_ms'), 0)}/{fmt(ld.get('build_ms'), 0)}/{fmt(ld.get('upload_ms'), 0)}/{fmt(ld.get('first_draw_ms'), 0)}) | "
                   f"{fmt((ld.get('gpu_buffer_bytes') or 0) / 1e6, 0)} | {peaks.get('renderer_rss_mb', '')} / {end.get('renderer_rss_mb', '')} | {peaks.get('gpu_process_rss_mb', '')} | "
                   f"{(sc.get('S1') or {}).get('frames', '')} |")
    out.append('')
    return out


def main():
    rows = load()
    json.dump(rows, open(os.path.join(HERE, 'results', 'summary.json'), 'w'), indent=1)
    key = lambda r: (r['vertices'] or 0, r['data'] or '', r['gpu'] or '', r['api'] or '', r['variant'] or '', r['host'] or '', json.dumps(r['extra'], sort_keys=True))
    rows.sort(key=key)
    md = ['# Raw renderer results', '', 'Cells S1..S4: median fps / 5th-percentile fps, from frame intervals (see REPORT.md for the method).', '']
    md += table(rows, 'All runs, by vertex count')
    open(os.path.join(HERE, 'results', 'tables.md'), 'w').write('\n'.join(md))
    print(f'{len(rows)} runs -> results/summary.json, results/tables.md')


if __name__ == '__main__':
    main()
