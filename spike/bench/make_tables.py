#!/usr/bin/env python3
"""Collect results/<tag>/*.json into results/summary.json and results/tables.md."""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ['synth_r1M_L2_subset', 'synth_L2_full', 'synth_r2M_all_20s', 'synth_r2M_L1_subset', 'synth_r5M_all_8s',
         'synth_r5M_L1_subset', 'synth_L1_full', 'synth_r10M_all_4s', 'synth_r10M_L0_subset', 'synth_L0_full',
         'real_r1M_L2_subset', 'real_L2_full', 'real_r2M_L1_subset', 'real_L1_full', 'real_r5M_L0_subset',
         'real_L0_full', 'real1hz_L2_full', 'real1hz_L1_full', 'real1hz_r10M_L0_subset']
HOSTS = ['none', 'overlaid', 'interleaved']


def f(x, nd=1):
    if x is None:
        return 'n/a'
    return f'{x:.{nd}f}'


def load_all():
    rows = []
    for p in sorted(glob.glob(os.path.join(HERE, 'results', '*', '*.json'))):
        tag = os.path.basename(os.path.dirname(p))
        try:
            d = json.load(open(p))
        except ValueError:
            continue
        name = os.path.basename(p)[:-5]
        data, host = name.rsplit('__', 1)
        src = d if 'env' in d else d.get('partial') or {}
        env, ld, rn = src.get('env', {}), src.get('load', {}), d.get('runner', {})
        row = {
            'tag': tag, 'data': data, 'host': host, 'file': os.path.relpath(p, HERE),
            'fatal': d.get('fatal') or src.get('fatal'),
            'errors': [e.splitlines()[0][:200] for e in src.get('errors', [])][:5],
            'browser': rn.get('browser'), 'gpu': rn.get('gpu'), 'backend': rn.get('backend'),
            'renderer': env.get('renderer'), 'software': env.get('software'), 'user_agent': env.get('userAgent'),
            'canvas_px': env.get('canvasPx'), 'dpr': env.get('devicePixelRatio'), 'window': env.get('window'),
            'msaa_samples': (env.get('glTracks') or {}).get('samples'),
            'idle_raf_hz': env.get('rafBaselineHz'), 'frame_cap_hz': env.get('frameCapHz'),
            'params': src.get('params'),
            'vertices': ld.get('vertices'), 'flights': ld.get('flights'),
            'fetch_ms': ld.get('fetch_ms'), 'parse_ms': ld.get('parse_ms'), 'glue_ms': ld.get('glue_ms'),
            'first_frame_ms': ld.get('first_frame_ms'), 'load_total_ms': ld.get('total_ms'),
            'gpu_buffer_mb': round(ld['gpu_buffer_bytes'] / 1e6, 1) if ld.get('gpu_buffer_bytes') else None,
            'gpu_bytes_per_vertex': ld.get('gpu_bytes_per_vertex'),
            'shader_attributes': (ld.get('shader_attributes') or {}).get('count'),
            'js_heap_mb': round(((src.get('memory') or {}).get('after_run') or (src.get('memory') or {}).get('after_load') or {}).get('usedJSHeapSize', 0) / 1e6, 1) or None,
            'js_typed_array_mb': round(sum((ld.get('js_bytes') or {}).values()) / 1e6, 1) if ld.get('js_bytes') else None,
            'peaks': rn.get('process_peaks'),
            'screenshots': [os.path.relpath(s, HERE) for s in rn.get('screenshots', [])],
            'scenarios': {},
        }
        for k, s in (src.get('scenarios') or {}).items():
            if 'fps_median' in s:
                row['scenarios'][k] = {
                    'fps_median': s['fps_median'], 'fps_p5': s['fps_p5'], 'fps_mean': s['fps_mean'], 'frames': s['frames'],
                    'draws': s['draws'], 'seconds': s['seconds'], 'draw_ms_median': s['work_ms']['median'],
                    'draw_ms_p95': s['work_ms']['p95'], 'interval_ms_max': s['interval_ms']['max'],
                    'coverage': (s.get('coverage') or {}).get('fraction'), 'category_check': s.get('category_check')}
            elif 'pick_ms' in s:
                row['scenarios'][k] = {'pick_ms_median': s['pick_ms']['median'], 'pick_ms_p95': s['pick_ms']['p95'],
                                       'pick_ms_max': s['pick_ms']['max'], 'hit': s['hit'], 'picks': s['picks']}
            else:
                row['scenarios'][k] = s
        if src.get('checks'):
            row['checks'] = src['checks']
        rows.append(row)
    return rows


def key(r):
    base = r['data'].split('x')[0] if r['data'] not in ORDER else r['data']
    return (ORDER.index(base) if base in ORDER else 99, r['data'], HOSTS.index(r['host']) if r['host'] in HOSTS else 9)


def table(rows, scn=('S1', 'S2', 'S3', 'S4')):
    out = ['| Data set | Vertices | Flights | Host | ' + ' | '.join(f'{s} fps median / p5' for s in scn) + ' | S5 pick ms median / p95 | Load ms (fetch / parse / glue / first frame) | Screenshot coverage S1 |',
           '|---|---:|---:|---|' + '---:|' * len(scn) + '---:|---:|---:|']
    for r in sorted(rows, key=key):
        if r['fatal'] and not r['scenarios']:
            out.append(f"| `{r['data']}` | {r['vertices'] or ''} | {r['flights'] or ''} | {r['host']} | " + f"FAILED: {r['fatal']}" + ' |' * (len(scn) + 3))
            continue
        cells = []
        for s in scn:
            v = r['scenarios'].get(s)
            if not v:
                cells.append('not run')
            elif 'fps_median' in v:
                cells.append(f"{'**' if s != 'S6' and v['fps_median'] < 30 else ''}{f(v['fps_median'])} / {f(v['fps_p5'])}{'**' if s != 'S6' and v['fps_median'] < 30 else ''}")
            else:
                cells.append('error')
        p = r['scenarios'].get('S5') or {}
        pick = f"{f(p.get('pick_ms_median'))} / {f(p.get('pick_ms_p95'))}" if 'pick_ms_median' in p else 'n/a'
        cov = (r['scenarios'].get('S1') or {}).get('coverage')
        out.append(f"| `{r['data']}` | {r['vertices']:,} | {r['flights']:,} | {r['host']} | " + ' | '.join(cells) +
                   f" | {pick} | {f(r['load_total_ms'], 0)} ({f(r['fetch_ms'], 0)} / {f(r['parse_ms'], 0)} / {f(r['glue_ms'], 0)} / {f(r['first_frame_ms'], 0)}) | {f(100 * cov, 1) + ' %' if cov is not None else 'n/a'} |")
    return '\n'.join(out)


def main():
    rows = load_all()
    json.dump(rows, open(os.path.join(HERE, 'results', 'summary.json'), 'w'), indent=1)
    tags = sorted({r['tag'] for r in rows})
    md = []
    for t in tags:
        rs = [r for r in rows if r['tag'] == t]
        r0 = next((r for r in rs if r['renderer']), rs[0])
        scn = [s for s in ('S1', 'S2', 'S3', 'S4', 'S6') if any(s in r['scenarios'] for r in rs)]
        md.append(f"### {t}\n\nRenderer: `{r0['renderer']}`{'  **SOFTWARE RENDERING**' if r0['software'] else ''}. Browser: {r0['browser']}. "
                  f"Canvas {r0['canvas_px']} px, device pixel ratio {r0['dpr']}. Idle animation-frame rate {r0['idle_raf_hz']} Hz.\n\n" + table(rs, scn) + '\n')
    open(os.path.join(HERE, 'results', 'tables.md'), 'w').write('\n'.join(md))
    print(f'{len(rows)} result files, {len(tags)} tags -> results/summary.json, results/tables.md')


if __name__ == '__main__':
    sys.exit(main())
