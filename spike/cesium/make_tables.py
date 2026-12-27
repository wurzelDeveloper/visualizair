#!/usr/bin/env python3
"""Collect results/<tag>/*.json into results/summary.json and results/tables.md."""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCN = ['S1', 'S2', 'S3', 'S4']


def row(path):
    d = json.load(open(path))
    r = d.get('runner', {})
    p = d.get('params', {})
    if not p:
        # crashed before the page reported anything: recover what the URL says
        import urllib.parse
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.get('url', '')).query))
        p = {'data': q.get('data'), 'arm': q.get('arm'), 'mode': q.get('mode'), 'frame': q.get('frame', 'ecef'), 'maxflights': int(q.get('maxflights', 0))}
    env = d.get('env', {})
    ld = d.get('load', {}) or (d.get('partial') or {}).get('load', {})
    sc = d.get('scenarios', {}) or (d.get('partial') or {}).get('scenarios', {})
    out = {
        'file': os.path.relpath(path, HERE), 'tag': os.path.basename(os.path.dirname(path)), 'gpu': r.get('gpu'),
        'browser': r.get('browser'), 'renderer': env.get('renderer'), 'software': env.get('software'),
        'canvas': env.get('canvasPx'), 'dpr': env.get('devicePixelRatio'),
        'data': p.get('data'), 'arm': p.get('arm'), 'mode': p.get('mode'), 'frame': p.get('frame'), 'p2d': p.get('p2d'),
        'maxflights': p.get('maxflights'), 'params': {k: p.get(k) for k in ('oit', 'msaa', 'aa', 'logdepth', 'globe', 'vcull', 'w', 'alpha', 'async', 's3only', 'wide')},
        'flights': ld.get('flights'), 'vertices': ld.get('vertices'),
        'load_ms': ld.get('total_ms'), 'fetch_ms': ld.get('fetch_ms'), 'parse_ms': ld.get('parse_ms'), 'prep_ms': ld.get('prep_ms'),
        'build_ms': ld.get('build_ms'), 'first_frame_ms': ld.get('first_frame_ms'),
        'heap_after_load_mb': round(d.get('memory', {}).get('after_load', {}).get('usedJSHeapSize', 0) / 1e6, 1) or None,
        'heap_after_run_mb': round(d.get('memory', {}).get('after_run', {}).get('usedJSHeapSize', 0) / 1e6, 1) or None,
        'peaks': r.get('process_peaks'), 'fatal': d.get('fatal'), 'errors': (d.get('errors') or (d.get('partial') or {}).get('errors') or [])[:3],
        'machine_before': r.get('machine_before'), 'machine_during': r.get('machine_during'), 'wall_s': r.get('wall_s'),
        'model': ld.get('model'), 'collection_byteLength': ld.get('collection_byteLength'),
    }
    for k in SCN:
        v = sc.get(k) or {}
        out[k] = {'fps_median': v.get('fps_median'), 'fps_p5': v.get('fps_p5'), 'frames': v.get('frames'), 'work_ms': (v.get('work_ms') or {}).get('median'),
                  'update_ms': (v.get('update_ms') or {}).get('median'), 'update_p95': (v.get('update_ms') or {}).get('p95'),
                  'coverage': (v.get('coverage') or {}).get('fraction'), 'error': v.get('error'), 'commands': v.get('commands'),
                  'changes': v.get('show_flag_changes'), 'catcheck': v.get('category_check')} if v else None
    v = sc.get('S5') or {}
    out['S5'] = {'pick_ms': (v.get('pick_ms') or {}).get('median'), 'pick_p95': (v.get('pick_ms') or {}).get('p95'), 'hit': v.get('hit'), 'picks': v.get('picks'),
                 'resolved': v.get('resolved_to_flight'), 'first_ms': v.get('first_pick_ms')} if v else None
    return out


def fmt(x, nd=0):
    if x is None:
        return '-'
    return f'{x:.{nd}f}' if isinstance(x, (int, float)) else str(x)


def variant(r):
    s = f"{r['arm']} {r['mode']}"
    if r['arm'] in ('c4', 'c4t', 'c4w'):
        s += ' pre-projected' if r['frame'] == 'merc' else (' projectTo2D' if r['p2d'] else '')
    if r.get('maxflights'):
        s += f" (first {r['maxflights']} flights)"
    return s


def main():
    rows = [row(p) for p in sorted(glob.glob(os.path.join(HERE, 'results', '*', '*.json'))) if '/smoke/' not in p]
    json.dump(rows, open(os.path.join(HERE, 'results', 'summary.json'), 'w'), indent=1)
    lines = []
    tags = sorted({r['tag'] for r in rows})
    for tag in tags:
        rs = [r for r in rows if r['tag'] == tag]
        rs.sort(key=lambda r: (r['vertices'] or 0, r['data'] or '', r['arm'] or '', r['mode'] or '', r['frame'] or ''))
        lines.append(f"\n### {tag}\n")
        b = next((r for r in rs if r['renderer']), None)
        if b:
            lines.append(f"Renderer `{b['renderer']}`; {b['browser']}; canvas {b['canvas']} px at devicePixelRatio {b['dpr']}.\n")
        lines.append('| data | vertices | arm, mode | S1 fps med / p5 | S2 | S3 | S4 | S5 pick ms med (hits) | load ms | JS heap MB | renderer RSS MB | GPU proc RSS / DRM MB | note |')
        lines.append('|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|')
        for r in rs:
            def cell(k):
                v = r.get(k)
                if not v:
                    return '-'
                if v.get('error'):
                    return 'error'
                return f"{fmt(v['fps_median'], 1)} / {fmt(v['fps_p5'], 1)}"
            s5 = r.get('S5')
            pk = r.get('peaks') or {}
            note = []
            if r['fatal']:
                note.append('FATAL: ' + r['fatal'])
            if r['errors'] and not r['fatal']:
                note.append('errors: ' + r['errors'][0][:80].replace('\n', ' ').replace('|', '/'))
            if r.get('machine_before') and not r['machine_before'].get('quiet', True):
                note.append('machine not quiet before run')
            cov = (r.get('S1') or {}).get('coverage')
            if cov is not None:
                note.append(f'S1 pixels drawn {100 * cov:.0f}%')
            extra = ' '.join(f'{k}={v}' for k, v in (r['params'] or {}).items() if v is not None and (k, v) not in (
                ('oit', False), ('msaa', 1), ('aa', False), ('logdepth', True), ('globe', True), ('vcull', True), ('w', 1.5), ('alpha', 24), ('async', True)) and k not in ('s3only',))
            if extra:
                note.append(extra)
            nvd = pk.get('nvidia_used_delta_mib')
            lines.append(f"| {r['data']} | {fmt(r['vertices'])} | {variant(r)} | {cell('S1')} | {cell('S2')} | {cell('S3')} | {cell('S4')} | "
                         f"{(fmt(s5['pick_ms'], 1) + ' (' + fmt(s5['resolved']) + '/' + fmt(s5['picks']) + ')') if s5 and s5.get('pick_ms') is not None else '-'} | "
                         f"{fmt(r['load_ms'])} | {fmt(r['heap_after_run_mb'] or r['heap_after_load_mb'])} | {fmt(pk.get('renderer_rss_mb'))} | "
                         f"{fmt(pk.get('gpu_process_rss_mb'))} / {fmt(pk.get('gpu_process_drm_total_mb')) if nvd is None else 'nvidia +' + fmt(nvd) + ' MiB'} | {'; '.join(note)} |")
    open(os.path.join(HERE, 'results', 'tables.md'), 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    sys.exit(main())
