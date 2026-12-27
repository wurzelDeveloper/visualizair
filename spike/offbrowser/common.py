"""Shared constants and data loading for the off-browser measurements.

Camera, scenario shapes, colour, opacity and line width are copied from the shared browser
harness (spike/bench/bench.js) so the frames are the same pictures:
  canvas 1920 x 1080, device pixel ratio 1, Web Mercator (deck.gl MapView: 512 px world at zoom 0)
  COUNTRY  lon 10.5  lat 51.44  zoom 5.6      HUB (Frankfurt) lon 8.5706 lat 50.0333 zoom 10.5
  S1 static country view, full day           S2 zoomPath(u): country -> hub -> country
  S3 30-minute window swept over the day     S4 = S3 + altitude 10,000..30,000 ft + categories 1,2
  colour (90, 200, 255), alpha 24/255, width 1.5 px, source-over blending
"""
import json
import math
import os
import resource
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SPIKE = os.path.dirname(HERE)
DATA = os.path.join(SPIKE, 'data', 'out')
LOCK = os.path.join(SPIKE, 'gpu.lock')

W, H = 1920, 1080
COUNTRY = dict(lon=10.5, lat=51.44, zoom=5.6)
HUB = dict(lon=8.5706, lat=50.0333, zoom=10.5)
DAY = 86400.0
WINDOW = 1800.0
S4_ALT = (10000.0, 30000.0)
S4_CATS = (1, 2)
COLOR = (90, 200, 255)
ALPHA = 24
WIDTH = 1.5
BG = (13, 17, 23)  # the benchmark page's background (#0d1117)


def merc_x(lon):
    return (np.asarray(lon, dtype=np.float64) + 180.0) / 360.0


def merc_y(lat):
    lat = np.asarray(lat, dtype=np.float64)
    return 0.5 - np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) / (2 * np.pi)


def zoom_path(u):
    """bench.js zoomPath: u 0 -> 1 maps to country -> hub -> country, eased."""
    k = u * 2 if u < 0.5 else (1 - u) * 2
    s = k * k * (3 - 2 * k)
    zoom = COUNTRY['zoom'] + (HUB['zoom'] - COUNTRY['zoom']) * s
    f0 = 2.0 ** (COUNTRY['zoom'] - zoom)
    f1 = 2.0 ** (COUNTRY['zoom'] - HUB['zoom'])
    w = (f0 - f1) / (1 - f1)
    return dict(lon=HUB['lon'] + (COUNTRY['lon'] - HUB['lon']) * w,
                lat=HUB['lat'] + (COUNTRY['lat'] - HUB['lat']) * w, zoom=zoom)


def viewport(cam, w=W, h=H):
    """Mercator-unit rectangle (x0, x1, y0, y1) seen by a deck.gl MapView camera; y grows southward."""
    scale = 512.0 * 2.0 ** cam['zoom']
    cx, cy = float(merc_x(cam['lon'])), float(merc_y(cam['lat']))
    return cx - w / 2 / scale, cx + w / 2 / scale, cy - h / 2 / scale, cy + h / 2 / scale


def s3_window(u):
    t = u * (DAY - WINDOW)
    return t, t + WINDOW


def render_path(name):
    for s in ('synth', 'real1hz', 'real'):
        if name.startswith(s + '_'):
            return os.path.join(DATA, s, 'render', name + '.arrow')
    raise ValueError(name)


def load_arrow(name):
    """Memory-map a render file. Returns flat views: xyz (n,3) float32, t, alt_ft, offsets, cat."""
    import pyarrow as pa
    t0 = time.perf_counter()
    mm = pa.memory_map(render_path(name))
    tab = pa.ipc.open_file(mm).read_all()
    pos = tab.column('positions').chunk(0)
    n = len(pos)
    offsets = pos.offsets.to_numpy(zero_copy_only=True)
    assert offsets[0] == 0
    nv = int(offsets[n])
    xyz = pos.values.values.to_numpy(zero_copy_only=True)[:3 * nv].reshape(nv, 3)
    ts = tab.column('timestamps').chunk(0).values.to_numpy(zero_copy_only=True)[:nv]
    alt = tab.column('alt_ft').chunk(0).values.to_numpy(zero_copy_only=True)[:nv]
    cat = tab.column('category').chunk(0).to_numpy(zero_copy_only=True)
    return dict(name=name, xyz=xyz, t=ts, alt=alt, offsets=offsets, cat=cat, n_flights=n, n_vertices=nv,
                read_s=time.perf_counter() - t0, _keep=(mm, tab))


def decimate(d, k):
    """Keep every k-th vertex of each flight plus its last vertex (used to make a 20M set from the 40M day)."""
    off = d['offsets']
    nv = d['n_vertices']
    fl = np.repeat(np.arange(d['n_flights'], dtype=np.int64), np.diff(off))
    local = np.arange(nv, dtype=np.int64) - off[fl]
    keep = (local % k) == 0
    keep[off[1:] - 1] = True
    idx = np.flatnonzero(keep)
    counts = np.bincount(fl[idx], minlength=d['n_flights'])
    new_off = np.zeros(d['n_flights'] + 1, dtype=np.int32)
    np.cumsum(counts, out=new_off[1:])
    return dict(name=f"{d['name']}/every{k}", xyz=np.ascontiguousarray(d['xyz'][idx]), t=d['t'][idx], alt=d['alt'][idx],
                offsets=new_off, cat=d['cat'], n_flights=d['n_flights'], n_vertices=len(idx), read_s=d['read_s'])


def replicate(d, r):
    """bench.js rep=<n>: n shifted copies of the same day (breaking-point search only)."""
    if r <= 1:
        return d
    nv, n = d['n_vertices'], d['n_flights']
    xyz = np.empty((nv * r, 3), np.float32)
    for k in range(r):
        xyz[nv * k:nv * (k + 1)] = d['xyz']
        xyz[nv * k:nv * (k + 1), 0] += np.float32(0.013 * k)
        xyz[nv * k:nv * (k + 1), 1] += np.float32(0.008 * k)
    off = np.concatenate([d['offsets'][:-1].astype(np.int64) + nv * k for k in range(r)] + [np.array([nv * r], np.int64)])
    return dict(name=f"{d['name']}x{r}", xyz=xyz, t=np.tile(d['t'], r), alt=np.tile(d['alt'], r), offsets=off,
                cat=np.tile(d['cat'], r), n_flights=n * r, n_vertices=nv * r, read_s=d['read_s'])


def pct(a, p):
    a = np.asarray(a, dtype=np.float64)
    return float(np.percentile(a, p)) if len(a) else None


def summarize_ms(ms):
    """ms: per-frame wall times in milliseconds."""
    ms = np.asarray(ms, dtype=np.float64)
    if not len(ms):
        return dict(frames=0)
    return dict(frames=int(len(ms)), ms_median=round(pct(ms, 50), 3), ms_p95=round(pct(ms, 95), 3), ms_max=round(float(ms.max()), 3),
                ms_mean=round(float(ms.mean()), 3), fps_median=round(1000 / pct(ms, 50), 2), fps_p5=round(1000 / pct(ms, 95), 2),
                fps_mean=round(1000 / float(ms.mean()), 2))


def rss_mb():
    with open('/proc/self/status') as f:
        for line in f:
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) // 1024
    return 0


def peak_rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def cpu_s():
    t = os.times()
    return t.user + t.system


def acquire_lock(enabled=True):
    """Take the machine-wide measurement lock (the same flock(2) lock the `flock` command uses). Returns (handle, wait_s)."""
    if not enabled:
        return None, 0.0
    if os.environ.get('SPIKE_LOCK_HELD') == '1':  # the calling batch script already holds it (locked.sh)
        return 'held-by-parent', float(os.environ.get('SPIKE_LOCK_WAIT_S', 0))
    import fcntl
    f = open(LOCK, 'r')
    t = time.perf_counter()
    fcntl.flock(f, fcntl.LOCK_EX)
    return f, round(time.perf_counter() - t, 2)


def release_lock(f):
    if f is not None and not isinstance(f, str):
        import fcntl
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
