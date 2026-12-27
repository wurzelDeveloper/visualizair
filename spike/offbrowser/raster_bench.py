#!/usr/bin/env python3
"""O1, data in memory: time per 1920x1080 image for the four scenario shapes, server side.

  env/bin/python raster_bench.py --data synth_L0_full [--decimate 2] [--rep 2]

Per frame the measured chain is: select (binary search / mask) -> datashader line rasterisation ->
clip counts to 8 bit -> encode as paletted PNG (compress level 1). The palette is the source-over blend of
`count` layers at alpha 24/255, i.e. the picture the GPU tests draw (1 px lines here, not 1.5 px).
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import raster_core as RC  # noqa: E402

FMT = 'png_p1'


def timed_frames(n, make):
    """make(u) -> (count image, info). Returns per-frame components in ms and the last index image."""
    ras, enc, tot, size, nseg = [], [], [], [], []
    c0, w0 = C.cpu_s(), time.perf_counter()
    for i in range(n):
        u = i / max(1, n - 1)
        t0 = time.perf_counter()
        agg, info = make(u)
        t1 = time.perf_counter()
        idx = RC.to_index(agg)
        b = RC.encode(idx, FMT)
        t2 = time.perf_counter()
        ras.append((t1 - t0) * 1000)
        enc.append((t2 - t1) * 1000)
        tot.append((t2 - t0) * 1000)
        size.append(len(b))
        nseg.append(info)
    wall = time.perf_counter() - w0
    out = C.summarize_ms(tot)
    out.update(raster_ms_median=round(C.pct(ras, 50), 2), raster_ms_p95=round(C.pct(ras, 95), 2), encode_ms_median=round(C.pct(enc, 50), 2),
               bytes_median=int(np.median(size)), bytes_max=int(max(size)), cores_busy=round((C.cpu_s() - c0) / wall, 2),
               segments_median=int(np.median(nseg)), segments_max=int(max(nseg)), format=FMT)
    return out


def med(f, reps):
    ts, r = [], None
    for _ in range(reps):
        t = time.perf_counter()
        r = f()
        ts.append((time.perf_counter() - t) * 1000)
    return round(float(np.median(ts)), 2), r


def shot(agg, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    idx = RC.to_index(agg).copy()
    with open(path, 'wb') as f:
        f.write(RC.encode(idx, 'png_p6'))
    return dict(path=path, coverage=round(float((idx > 0).mean()), 4))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--decimate', type=int, default=1)
    ap.add_argument('--rep', type=int, default=1)
    ap.add_argument('--threads', default='1,4,8,16,22')
    ap.add_argument('--frames', type=int, default=120)
    ap.add_argument('--frames-s2', type=int, default=60)
    ap.add_argument('--reps', type=int, default=5)
    ap.add_argument('--no-lock', action='store_true', help='smoke tests only: do not take the measurement lock')
    ap.add_argument('--out', default=os.path.join(C.HERE, 'results', 'raster'))
    a = ap.parse_args()
    import datashader, numba, pandas
    R = {'tool': 'datashader', 'versions': {'datashader': datashader.__version__, 'numba': numba.__version__, 'pandas': pandas.__version__, 'numpy': np.__version__,
                                            'python': sys.version.split()[0]},
         'params': vars(a), 'image': [C.W, C.H], 'max_threads': RC.MAX_THREADS, 'cpu_count': os.cpu_count(), 'scenarios': {}}
    t = time.perf_counter()
    RC.warmup()
    R['jit_warmup_s'] = round(time.perf_counter() - t, 2)
    rss0 = C.rss_mb()
    d = C.load_arrow(a.data)
    if a.decimate > 1:
        d = C.decimate(d, a.decimate)
    d = C.replicate(d, a.rep)
    name = d['name'].replace('/', '_')
    try:
        s = RC.Store(d)
    except MemoryError as e:
        R['fatal'] = 'MemoryError building the store: ' + str(e)
        C.dump(os.path.join(a.out, name + '.json'), R)
        print(R['fatal'])
        return 1
    R['load'] = dict(vertices=s.nv, flights=s.nf, segments=s.nseg, read_arrow_s=round(d['read_s'], 3), build_paths_s=round(s.build_paths_s, 2),
                     build_segments_s=round(s.build_segments_s, 2), rss_mb_before=rss0, rss_mb_after=C.rss_mb())
    print(f"{name}: {s.nv} vertices, {s.nseg} segments; {R['load']}", flush=True)
    shots = os.path.join(C.HERE, 'shots', 'raster', name)
    lock, R['lock_wait_s'] = C.acquire_lock(not a.no_lock)
    R['locked'] = lock is not None
    t_locked = time.perf_counter()
    TH = [int(x) for x in a.threads.split(',')]

    # ---- S1 static country view, full day
    S1 = {'what': 'static country view, full day', 'by_threads': {}}
    for th in TH:
        ms, agg = med(lambda: s.lines_full(C.COUNTRY, th), a.reps)
        S1['by_threads'][th] = ms
    best = min(S1['by_threads'], key=S1['by_threads'].get)
    S1['best_threads'] = best
    S1['frame'] = timed_frames(max(5, a.reps), lambda u: (s.lines_full(C.COUNTRY, best), s.nseg))
    c0, w0 = C.cpu_s(), time.perf_counter()
    S1['line_width_1.5_ms'], agg_aa = med(lambda: s.lines_full(C.COUNTRY, best, 1.5), 3)
    S1['line_width_1.5_cores_busy'] = round((C.cpu_s() - c0) / (time.perf_counter() - w0), 2)
    S1['line_width_1.5_ms_1thread'], _ = med(lambda: s.lines_full(C.COUNTRY, 1, 1.5), 1)
    S1['points_ms_1thread'], _ = med(lambda: s.points_full(C.COUNTRY, 1), a.reps)
    S1['points_ms_best'], agg_pt = med(lambda: s.points_full(C.COUNTRY, best), a.reps)
    agg = s.lines_full(C.COUNTRY, best)
    S1['max_count'] = int(agg.max())
    S1['pixels_over_255'] = int((agg > 255).sum())
    S1['screenshot'] = shot(agg, os.path.join(shots, 'S1.png'))
    S1['screenshot_line_width_1.5'] = shot(agg_aa, os.path.join(shots, 'S1_lw1.5.png'))
    S1['screenshot_points'] = shot(agg_pt, os.path.join(shots, 'S1_points.png'))
    # encodings of this frame
    idx = RC.to_index(agg).copy()
    enc = {}
    for f in ('png_p1', 'png_p6', 'png_rgb1', 'png_rgb6', 'webp_lossless', 'webp_q80', 'jpeg_q85', 'zlib1_idx', 'raw_idx', 'raw_rgb'):
        ms, b = med(lambda: RC.encode(idx, f), 3)
        enc[f] = dict(ms=ms, bytes=len(b))
    ms, b = med(lambda: RC.shade_eq_hist_png(agg), 3)
    enc['datashader tf.shade eq_hist + png_rgb1'] = dict(ms=ms, bytes=len(b))
    S1['encodings'] = enc
    R['scenarios']['S1'] = S1
    print(f"  S1: raster ms by threads {S1['by_threads']} | frame {S1['frame']} | lw1.5 {S1['line_width_1.5_ms']} ms | points {S1['points_ms_1thread']} / {S1['points_ms_best']} ms", flush=True)
    print(f"      encodings {enc}", flush=True)

    # ---- S2 pan and zoom over the full day
    for th, key in ((best, 'S2'), (1, 'S2_1thread')):
        n = a.frames_s2 if th != 1 else max(8, a.frames_s2 // 6)
        r = timed_frames(n, lambda u: (s.lines_full(C.zoom_path(u), th), s.nseg))
        r['what'] = f'pan and zoom country -> Frankfurt -> country, full day re-rasterised per frame, {th} thread(s)'
        R['scenarios'][key] = r
        print(f"  {key}: {r}", flush=True)
    R['scenarios']['S2']['screenshot'] = shot(s.lines_full(C.zoom_path(0.5), best), os.path.join(shots, 'S2.png'))

    # ---- S3 / S4 time-window playback
    def s3(u, th=None):
        agg, n, k = s.lines_window(C.COUNTRY, *C.s3_window(u), threads=th)
        return agg, n

    def s4(u, th=None):
        agg, n, k = s.lines_window(C.COUNTRY, *C.s3_window(u), C.S4_ALT, C.S4_CATS, threads=th)
        return agg, n

    for key, fn, what in (('S3', s3, '30-minute window swept over the day, country view'),
                          ('S4', s4, 'S3 plus altitude 10,000-30,000 ft and categories 1,2')):
        r = timed_frames(a.frames, fn)
        r['what'] = what + f' (threads chosen per frame, up to {RC.MAX_THREADS})'
        r['screenshot'] = shot(fn(0.5)[0], os.path.join(shots, key + '.png'))
        R['scenarios'][key] = r
        print(f"  {key}: {r}", flush=True)
        r1 = timed_frames(max(10, a.frames // 4), lambda u: fn(u, 1))
        r1['what'] = what + ' (1 thread)'
        R['scenarios'][key + '_1thread'] = r1
        print(f"  {key}_1thread: {r1}", flush=True)
    # S3 at the hub zoom (window + zoomed-in view)
    r = timed_frames(max(10, a.frames // 2), lambda u: (lambda x: (x[0], x[1]))(s.lines_window(C.HUB, *C.s3_window(u))))
    r['what'] = '30-minute window swept over the day, Frankfurt view (zoom 10.5)'
    R['scenarios']['S3_hub'] = r
    print(f"  S3_hub: {r}", flush=True)

    R['locked_s'] = round(time.perf_counter() - t_locked, 1)
    C.release_lock(lock)
    R['memory'] = dict(rss_mb=C.rss_mb(), peak_rss_mb=C.peak_rss_mb())
    print(f"  memory {R['memory']}", flush=True)
    C.dump(os.path.join(a.out, name + '.json'), R)
    return 0


if __name__ == '__main__':
    sys.exit(main())
