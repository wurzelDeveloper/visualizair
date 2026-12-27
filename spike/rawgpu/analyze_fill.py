#!/usr/bin/env python3
"""Fill-versus-vertex experiment: table of the S1 runs in results/fill-<gpu>/ and a least-squares fit
   frame_ms = floor + a * vertex_shader_runs + b * fragments
per GPU, on the GPU-reported draw time (timer query) and on the frame interval.
Prints Markdown; also writes results/fill_analysis.json."""
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def rows(gpu):
    out = []
    for p in sorted(glob.glob(os.path.join(HERE, 'results', f'fill-{gpu}', '*.json'))):
        d = json.load(open(p))
        if d.get('fatal') or 'S1' not in d.get('scenarios', {}):
            continue
        P, s, env, ld = d['params'], d['scenarios']['S1'], d['env'], d['load']
        if 'fps_median' not in s:
            continue
        od = s.get('overdraw') or {}
        nv = ld['vertices']
        vs_runs = nv if P['variant'] == 'line' else (4 if P['variant'] == 'quad' else 2) * (nv - 1)
        out.append({
            'data': P['data'], 'variant': P['variant'], 'canvas': env['canvasPx'], 'w': P['w'] if P['variant'] == 'quad' else 1,
            'noraster': P['noraster'], 'sync': P['sync'], 'vertices': nv, 'vs_runs': vs_runs,
            'fragments': 0 if P['noraster'] else od.get('fragments'), 'coverage': (s.get('coverage') or {}).get('fraction'),
            'max_overdraw': od.get('max_per_pixel'),
            'fps': s['fps_median'], 'fps_p5': s['fps_p5'], 'interval_ms': s['interval_ms']['median'], 'draw_ms': s['work_ms']['median'],
            'gpu_ms': (s.get('gpu_time_ms') or {}).get('median'), 'floor_ms': (env.get('floor') or {}).get('interval_ms_median'),
            'frames': s['frames'], 'renderer': env['renderer'], 'file': os.path.relpath(p, HERE),
        })
    return out


def fit(rs, key):
    rs = [r for r in rs if r.get(key) is not None and r['fragments'] is not None and r['sync']]
    if len(rs) < 4:
        return None
    A = np.array([[1.0, r['vs_runs'] / 1e6, r['fragments'] / 1e6] for r in rs])
    y = np.array([r[key] for r in rs])
    coef, res, rank, sv = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    return {'n': len(rs), 'const_ms': round(float(coef[0]), 3), 'ms_per_million_vertex_shader_runs': round(float(coef[1]), 4),
            'ms_per_million_fragments': round(float(coef[2]), 4), 'max_abs_residual_ms': round(float(np.max(np.abs(pred - y))), 3),
            'rms_residual_ms': round(float(np.sqrt(np.mean((pred - y) ** 2))), 3)}


def main():
    out = {}
    for gpu in ('intel', 'nvidia'):
        rs = rows(gpu)
        if not rs:
            continue
        print(f'\n#### {gpu}: {rs[0]["renderer"]}\n')
        print('| data | variant | canvas px | width px | vertices | vertex-shader runs | fragments | pixels covered | max overdraw | fps median | frame ms | draw+sync ms | GPU timer ms | frames |')
        print('|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
        rs.sort(key=lambda r: (r['vertices'], r['variant'], r['noraster'], not r['sync'], int(r['canvas'].split('x')[0]), r['w']))
        for r in rs:
            note = ' (rasteriser off)' if r['noraster'] else ('' if r['sync'] else ' (no GPU sync)')
            print(f"| {r['data']} | {r['variant']}{note} | {r['canvas']} | {r['w']} | {r['vertices']:,} | {r['vs_runs']:,} | "
                  f"{(r['fragments'] if r['fragments'] is not None else 0):,} | {'' if r['coverage'] is None else f'{100 * r['coverage']:.1f} %'} | "
                  f"{'' if r['max_overdraw'] is None else int(r['max_overdraw'])} | {r['fps']} | {r['interval_ms']} | {r['draw_ms']} | {r['gpu_ms']} | {r['frames']} |")
        fits = {k: fit(rs, k) for k in ('gpu_ms', 'interval_ms')}
        out[gpu] = {'rows': rs, 'fit': fits}
        print()
        for k, f in fits.items():
            if f:
                print(f"Fit of {k} over {f['n']} runs: {f['const_ms']} ms + {f['ms_per_million_vertex_shader_runs']} ms per million vertex-shader runs + "
                      f"{f['ms_per_million_fragments']} ms per million fragments (rms residual {f['rms_residual_ms']} ms, largest {f['max_abs_residual_ms']} ms)\n")
    json.dump(out, open(os.path.join(HERE, 'results', 'fill_analysis.json'), 'w'), indent=1)


if __name__ == '__main__':
    sys.exit(main())
