"""O1 core: server-side rasterisation of tracks with datashader (lines and points) into a 1920x1080 image.

In-memory store, built once per data set from a render Arrow file:
  paths     Mercator x, y (float32) in flight order with a NaN row after every flight  -> full-day views
  segments  one row per line segment (x0, y0, x1, y1, t0, alt0, cat), sorted by start time t0,
            so a time window is one contiguous slice found by binary search         -> playback, filters
Datashader's kernels are numba functions compiled with nogil=True, so the data is cut into K pieces that
are rasterised in K Python threads and the K count images are added. K is chosen from the piece size.
"""
import io
import os
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import numba as nb
import numpy as np
import pandas as pd
import datashader as ds
import datashader.transfer_functions as tf

import common as C

MAX_THREADS = int(os.environ.get('RASTER_THREADS', '16'))
POOL = ThreadPoolExecutor(max_workers=32)
MIN_PER_THREAD = 150_000  # segments per thread below which another thread costs more than it saves


def make_lut(alpha=C.ALPHA, color=C.COLOR, bg=C.BG):
    """count -> RGB of `count` source-over layers of `color` at alpha/255 on `bg` (what the GPU blend gives)."""
    n = np.arange(256, dtype=np.float64)
    cover = 1.0 - (1.0 - alpha / 255.0) ** n
    lut = np.empty((256, 3), np.uint8)
    for k in range(3):
        lut[:, k] = np.round(bg[k] + (color[k] - bg[k]) * cover)
    return lut


LUT = make_lut()
PALETTE = LUT.reshape(-1).tobytes()


@nb.njit(parallel=True, nogil=True, cache=True)
def clip_u8(agg, out):
    h, w = agg.shape
    for i in nb.prange(h):
        for j in range(w):
            v = agg[i, j]
            out[i, j] = 255 if v > 255 else v


@nb.njit(parallel=True, nogil=True, cache=True)
def shade_rgb(idx, lut, out):
    h, w = idx.shape
    for i in nb.prange(h):
        for j in range(w):
            v = idx[i, j]
            out[i, j, 0] = lut[v, 0]
            out[i, j, 1] = lut[v, 1]
            out[i, j, 2] = lut[v, 2]


def canvas(cam):
    x0, x1, y0, y1 = C.viewport(cam)
    return ds.Canvas(plot_width=C.W, plot_height=C.H, x_range=(x0, x1), y_range=(y0, y1))


class Store:
    def __init__(self, d, build_segments=True):
        t = time.perf_counter()
        nv, nf = d['n_vertices'], d['n_flights']
        off = np.asarray(d['offsets'], dtype=np.int64)
        mx = C.merc_x(d['xyz'][:, 0]).astype(np.float32)
        my = C.merc_y(d['xyz'][:, 1]).astype(np.float32)
        self.name, self.nv, self.nf = d['name'], nv, nf
        # paths with NaN separators: vertex i of flight f lands at i + f
        fl = np.repeat(np.arange(nf, dtype=np.int64), np.diff(off))
        dst = np.arange(nv, dtype=np.int64) + fl
        px = np.full(nv + nf, np.nan, np.float32)
        py = np.full(nv + nf, np.nan, np.float32)
        px[dst] = mx
        py[dst] = my
        self.path_df = pd.DataFrame({'x': px, 'y': py}, copy=False)
        self.path_breaks = off[1:] + np.arange(1, nf + 1)  # row index just after each flight's NaN row
        self.pts_df = pd.DataFrame({'x': mx, 'y': my}, copy=False)
        self.build_paths_s = time.perf_counter() - t
        self.seg_df = None
        if build_segments:
            t = time.perf_counter()
            is_last = np.zeros(nv, bool)
            is_last[off[1:] - 1] = True
            a = np.flatnonzero(~is_last)
            order = np.argsort(d['t'][a], kind='stable')
            a = a[order]
            self.seg_t = np.ascontiguousarray(d['t'][a])
            self.seg_alt = np.ascontiguousarray(d['alt'][a])
            self.seg_cat = d['cat'][fl[a]]
            self.seg_df = pd.DataFrame({'x0': mx[a], 'x1': mx[a + 1], 'y0': my[a], 'y1': my[a + 1]}, copy=False)
            self.nseg = len(a)
            self.build_segments_s = time.perf_counter() - t
        self._path_parts = {}

    def path_parts(self, k):
        """k row ranges of the path table, cut at flight boundaries."""
        if k not in self._path_parts:
            n = len(self.path_df)
            cuts = [0]
            for i in range(1, k):
                j = np.searchsorted(self.path_breaks, n * i // k)
                cuts.append(int(self.path_breaks[min(j, len(self.path_breaks) - 1)]))
            cuts.append(n)
            self._path_parts[k] = [self.path_df.iloc[a:b] for a, b in zip(cuts[:-1], cuts[1:]) if b > a]
        return self._path_parts[k]

    # ---- rasterisation, each returns a uint32 count image (H, W), row 0 = north
    def lines_full(self, cam, threads=None, line_width=0):
        cvs = canvas(cam)
        k = threads or MAX_THREADS
        parts = self.path_parts(k)
        f = lambda df: cvs.line(df, 'x', 'y', agg=ds.count(), line_width=line_width).values  # noqa: E731
        return _sum(POOL.map(f, parts))

    def window_slice(self, t0, t1):
        return int(np.searchsorted(self.seg_t, t0, 'left')), int(np.searchsorted(self.seg_t, t1, 'right'))

    def lines_window(self, cam, t0, t1, alt=None, cats=None, threads=None, line_width=0):
        """Segments whose start vertex passes the filters (the rule deck.gl's DataFilterExtension applies)."""
        a, b = self.window_slice(t0, t1)
        df = self.seg_df.iloc[a:b]
        if alt is not None or cats is not None:
            m = np.ones(b - a, bool)
            if alt is not None:
                al = self.seg_alt[a:b]
                m &= (al >= alt[0]) & (al <= alt[1])
            if cats is not None:
                m &= np.isin(self.seg_cat[a:b], cats)
            df = df[m]
        n = len(df)
        cvs = canvas(cam)
        if n == 0:
            return np.zeros((C.H, C.W), np.uint32), 0, 1
        k = max(1, min(threads or MAX_THREADS, n // MIN_PER_THREAD))
        f = lambda part: cvs.line(part, x=['x0', 'x1'], y=['y0', 'y1'], axis=1, agg=ds.count(), line_width=line_width).values  # noqa: E731
        if k == 1:
            return _sum([f(df)]), n, 1
        cuts = [n * i // k for i in range(k + 1)]
        return _sum(POOL.map(f, [df.iloc[i:j] for i, j in zip(cuts[:-1], cuts[1:])])), n, k

    def points_full(self, cam, threads=None):
        cvs = canvas(cam)
        k = threads or MAX_THREADS
        n = self.nv
        cuts = [n * i // k for i in range(k + 1)]
        f = lambda part: cvs.points(part, 'x', 'y', agg=ds.count()).values  # noqa: E731
        return _sum(POOL.map(f, [self.pts_df.iloc[i:j] for i, j in zip(cuts[:-1], cuts[1:])]))


def _sum(arrays):
    """Add count images. Antialiased lines (line_width > 0) come back as float32 with NaN for empty pixels."""
    out = None
    for a in arrays:
        if a.dtype.kind == 'f':
            a = np.nan_to_num(a, copy=False)
        if out is None:
            out = a
        else:
            np.add(out, a, out=out)
    return out


def lines_xy(cam, x, y, threads=None, line_width=0, breaks=None):
    """Rasterise NaN-separated paths given as arrays (used for rows that come back from DuckDB)."""
    cvs = canvas(cam)
    df = pd.DataFrame({'x': x, 'y': y}, copy=False)
    n = len(df)
    k = max(1, min(threads or MAX_THREADS, n // MIN_PER_THREAD))
    f = lambda part: cvs.line(part, 'x', 'y', agg=ds.count(), line_width=line_width).values  # noqa: E731
    if k == 1:
        return _sum([f(df)])
    # cutting anywhere loses nothing: the piece is extended by one row so the segment across the cut is drawn once
    cuts = [n * i // k for i in range(k + 1)]
    return _sum(POOL.map(f, [df.iloc[i:min(n, j + 1)] for i, j in zip(cuts[:-1], cuts[1:])]))


def segs_xy(cam, x0, y0, x1, y1, threads=None, line_width=0):
    cvs = canvas(cam)
    df = pd.DataFrame({'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1}, copy=False)
    n = len(df)
    if n == 0:
        return np.zeros((C.H, C.W), np.uint32)
    k = max(1, min(threads or MAX_THREADS, n // MIN_PER_THREAD))
    f = lambda part: cvs.line(part, x=['x0', 'x1'], y=['y0', 'y1'], axis=1, agg=ds.count(), line_width=line_width).values  # noqa: E731
    if k == 1:
        return _sum([f(df)])
    cuts = [n * i // k for i in range(k + 1)]
    return _sum(POOL.map(f, [df.iloc[i:j] for i, j in zip(cuts[:-1], cuts[1:])]))


# ---- image encoding
import threading  # noqa: E402

_tls = threading.local()  # one pair of scratch images per thread (the HTTP server renders in several threads)


def _buf(kind):
    b = getattr(_tls, kind, None)
    if b is None:
        b = np.empty((C.H, C.W) if kind == 'idx' else (C.H, C.W, 3), np.uint8)
        setattr(_tls, kind, b)
    return b


def to_index(agg, out=None):
    out = _buf('idx') if out is None else out
    if agg.dtype != np.uint32:  # antialiased coverage sums are fractional: round to the nearest count
        agg = np.rint(agg).astype(np.uint32) if agg.dtype.kind == 'f' else agg.astype(np.uint32)
    clip_u8(agg, out)
    return out


def encode(idx, fmt):
    """idx: uint8 (H, W) clipped count. Returns bytes in the given wire format."""
    from PIL import Image
    if fmt == 'raw_idx':  # 1 byte per pixel, the browser applies the palette (needs JS or a shader)
        return idx.tobytes()
    if fmt == 'zlib1_idx':
        return zlib.compress(idx, 1)
    if fmt.startswith('png_p'):  # 8-bit paletted PNG, palette = the blend LUT
        im = Image.fromarray(idx, 'P')
        im.putpalette(PALETTE)
        b = io.BytesIO()
        im.save(b, 'PNG', compress_level=int(fmt[5:]))
        return b.getvalue()
    rgb = _buf('rgb')
    shade_rgb(idx, LUT, rgb)
    if fmt == 'raw_rgb':
        return rgb.tobytes()
    im = Image.fromarray(rgb, 'RGB')
    b = io.BytesIO()
    if fmt.startswith('png_rgb'):
        im.save(b, 'PNG', compress_level=int(fmt[7:]))
    elif fmt == 'webp_lossless':
        im.save(b, 'WEBP', lossless=True, method=0, quality=0)
    elif fmt.startswith('webp_q'):
        im.save(b, 'WEBP', quality=int(fmt[6:]), method=0)
    elif fmt.startswith('jpeg_q'):
        im.save(b, 'JPEG', quality=int(fmt[6:]))
    else:
        raise ValueError(fmt)
    return b.getvalue()


def shade_eq_hist_png(agg):
    """datashader's own shading (histogram equalisation) + its PNG export, for comparison."""
    import xarray as xr
    img = tf.shade(xr.DataArray(agg, dims=['y', 'x']), cmap=['#0d1117', '#5ac8ff'], how='eq_hist')
    b = io.BytesIO()
    img.to_pil().save(b, 'PNG', compress_level=1)
    return b.getvalue()


def warmup():
    """Compile every kernel on a tiny input so no timing contains JIT compilation."""
    d = dict(name='warm', n_vertices=6, n_flights=2, offsets=np.array([0, 3, 6], np.int32),
             xyz=np.array([[8, 50, 0], [9, 51, 0], [10, 50, 0], [11, 52, 0], [12, 51, 0], [13, 52, 0]], np.float32),
             t=np.arange(6, dtype=np.float32) * 100, alt=np.full(6, 20000, np.float32), cat=np.array([1, 2], np.uint8))
    s = Store(d)
    for lw in (0, 1.5):
        s.lines_full(C.COUNTRY, 1, lw)
        s.lines_window(C.COUNTRY, 0, 1000, None, None, 1, lw)
        lines_xy(C.COUNTRY, s.path_df['x'].values, s.path_df['y'].values, 1, lw)
        lines_xy(C.COUNTRY, s.path_df['x'].values.astype(np.float64), s.path_df['y'].values.astype(np.float64), 1, lw)
        segs_xy(C.COUNTRY, *(s.seg_df[c].values.astype(np.float64) for c in ('x0', 'y0', 'x1', 'y1')), 1, lw)
    agg = s.points_full(C.COUNTRY, 1)
    idx = to_index(agg)
    for f in ('png_p1', 'png_rgb1'):
        encode(idx, f)
