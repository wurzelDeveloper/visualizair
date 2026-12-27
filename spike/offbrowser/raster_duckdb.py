#!/usr/bin/env python3
"""O1, data NOT in memory: every frame starts with a DuckDB query on the level Parquet files, then datashader.

  env/bin/python raster_duckdb.py --set synth --level L0

Also here: point density by DuckDB GROUP BY on a pixel grid and on H3 cells, for comparison with datashader.
Parquet layout (from the data step): rows sorted by 10-minute bucket, flight_id, t; row groups of 122,880 rows.
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import raster_core as RC  # noqa: E402

LEVEL_FILE = {'L0': '{s}_L0.parquet', 'L1': '{s}_L1_5s.parquet', 'L2': '{s}_L2_30s_turn.parquet'}
MX = '((lon + 180.0) / 360.0)'
MY = '(0.5 - ln(tan(pi() / 4 + radians(lat) / 2)) / (2 * pi()))'


def ms_since(t):
    return (time.perf_counter() - t) * 1000


def project(lon, lat):
    return C.merc_x(lon).astype(np.float32), C.merc_y(lat).astype(np.float32)


def paths_from_rows(lon, lat, fid):
    """Rows in (flight, time) order -> Mercator arrays with a NaN row between flights."""
    n = len(fid)
    brk = np.flatnonzero(fid[1:] != fid[:-1]) + 1
    shift = np.zeros(n, np.int64)
    shift[brk] = 1
    dst = np.arange(n, dtype=np.int64) + np.cumsum(shift)
    x = np.full(n + len(brk), np.nan, np.float32)
    y = np.full(n + len(brk), np.nan, np.float32)
    mx, my = project(lon, lat)
    x[dst] = mx
    y[dst] = my
    return x, y


def shot(agg, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    idx = RC.to_index(agg).copy()
    with open(path, 'wb') as f:
        f.write(RC.encode(idx, 'png_p6'))
    return dict(path=path, coverage=round(float((idx > 0).mean()), 4))


def summarize(rows, keys):
    out = C.summarize_ms([r['total'] for r in rows])
    for k in keys:
        out[k + '_ms_median'] = round(C.pct([r[k] for r in rows], 50), 2)
    out['rows_median'] = int(np.median([r['n'] for r in rows]))
    out['bytes_median'] = int(np.median([r['bytes'] for r in rows]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--set', default='synth')
    ap.add_argument('--level', default='L2')
    ap.add_argument('--frames', type=int, default=40)
    ap.add_argument('--no-lock', action='store_true')
    ap.add_argument('--skip-h3', action='store_true')
    ap.add_argument('--limit-buckets', type=int, default=0, help='smoke tests: only the first n 10-minute buckets')
    ap.add_argument('--out', default=os.path.join(C.HERE, 'results', 'duckdb'))
    a = ap.parse_args()
    import duckdb
    pq = os.path.join(C.DATA, a.set, LEVEL_FILE[a.level].format(s=a.set))
    fl = os.path.join(C.DATA, a.set, f'{a.set}_flights.parquet')
    src = f"read_parquet('{pq}')"
    if a.limit_buckets:
        src = f"(SELECT * FROM read_parquet('{pq}') WHERE bucket < {a.limit_buckets})"
    name = f'{a.set}_{a.level}' + (f'_first{a.limit_buckets}' if a.limit_buckets else '')
    shots = os.path.join(C.HERE, 'shots', 'duckdb', name)
    con = duckdb.connect(config={'extension_directory': os.path.join(C.HERE, 'duckdb_ext')})
    R = {'tool': 'duckdb + datashader', 'versions': {'duckdb': duckdb.__version__}, 'params': vars(a), 'parquet': pq, 'parquet_bytes': os.path.getsize(pq),
         'duckdb_threads': con.execute("SELECT current_setting('threads')").fetchone()[0], 'raster_max_threads': RC.MAX_THREADS, 'scenarios': {}}
    RC.warmup()
    h3_ok = False
    if not a.skip_h3:
        try:
            con.execute('INSTALL h3 FROM community')
            con.execute('LOAD h3')
            h3_ok = True
        except Exception as e:
            R['h3_error'] = str(e)[:300]
    lock, R['lock_wait_s'] = C.acquire_lock(not a.no_lock)
    R['locked'] = lock is not None
    t_locked = time.perf_counter()
    nrows = con.execute(f'SELECT count(*) FROM {src}').fetchone()[0]
    R['rows'] = nrows
    print(f'{name}: {nrows} rows, {R["parquet_bytes"]} bytes, duckdb threads {R["duckdb_threads"]}', flush=True)
    S = R['scenarios']

    # ---- S1: full day, country view
    reps = 3 if nrows < 2e7 else 2
    for key, order, what in (('S1_exact', 'ORDER BY flight_id, t', 'whole file sorted by flight and time, then rasterised as paths'),
                             ('S1_file_order', '', 'whole file in stored order (bucket, flight, t); a path is cut at every 10-minute bucket border')):
        rows = []
        c0, w0 = C.cpu_s(), time.perf_counter()
        for _ in range(reps):
            t = time.perf_counter()
            r = con.execute(f'SELECT lon, lat, flight_id FROM {src} {order}').fetchnumpy()
            q = ms_since(t)
            t = time.perf_counter()
            x, y = paths_from_rows(r['lon'], r['lat'], r['flight_id'])
            p = ms_since(t)
            t = time.perf_counter()
            agg = RC.lines_xy(C.COUNTRY, x, y)
            ra = ms_since(t)
            t = time.perf_counter()
            b = RC.encode(RC.to_index(agg), 'png_p1')
            e = ms_since(t)
            rows.append(dict(query=q, prepare=p, raster=ra, encode=e, total=q + p + ra + e, n=len(x), bytes=len(b)))
            del r, x, y
        S[key] = summarize(rows, ['query', 'prepare', 'raster', 'encode'])
        S[key]['what'] = what
        S[key]['cores_busy'] = round((C.cpu_s() - c0) / (time.perf_counter() - w0), 2)
        S[key]['screenshot'] = shot(agg, os.path.join(shots, key + '.png'))
        print(f'  {key}: {S[key]}', flush=True)

    # ---- S3 / S4: one query per frame returning line segments of the window
    seg_sql = f"""
        WITH w AS (
          SELECT flight_id, lon, lat, alt_ft,
                 lead(lon) OVER (PARTITION BY flight_id ORDER BY t) AS lon1,
                 lead(lat) OVER (PARTITION BY flight_id ORDER BY t) AS lat1
          FROM {{src}} WHERE bucket BETWEEN ? AND ? AND t >= ? AND t <= ?)
        SELECT lon, lat, lon1, lat1 FROM w WHERE lon1 IS NOT NULL {{extra}}"""
    s4_extra = f"AND alt_ft BETWEEN {C.S4_ALT[0]} AND {C.S4_ALT[1]} AND flight_id IN (SELECT flight_id FROM read_parquet('{fl}') WHERE category IN ({','.join(map(str, C.S4_CATS))}))"

    def window_frames(source, extra, cam, n):
        sql = seg_sql.format(src=source, extra=extra)
        rows = []
        agg = None
        c0, w0 = C.cpu_s(), time.perf_counter()
        for i in range(n):
            t0, t1 = C.s3_window(i / max(1, n - 1))
            t = time.perf_counter()
            r = con.execute(sql, [int(t0 // 600), int(t1 // 600), t0, t1]).fetchnumpy()
            q = ms_since(t)
            t = time.perf_counter()
            x0, y0 = project(r['lon'], r['lat'])
            x1, y1 = project(r['lon1'], r['lat1'])
            p = ms_since(t)
            t = time.perf_counter()
            agg = RC.segs_xy(cam, x0, y0, x1, y1)
            ra = ms_since(t)
            t = time.perf_counter()
            b = RC.encode(RC.to_index(agg), 'png_p1')
            e = ms_since(t)
            rows.append(dict(query=q, prepare=p, raster=ra, encode=e, total=q + p + ra + e, n=len(x0), bytes=len(b)))
        out = summarize(rows, ['query', 'prepare', 'raster', 'encode'])
        out['cores_busy'] = round((C.cpu_s() - c0) / (time.perf_counter() - w0), 2)
        return out

    def window_shot(source, extra, path):
        t0, t1 = C.s3_window(0.5)
        r = con.execute(seg_sql.format(src=source, extra=extra), [int(t0 // 600), int(t1 // 600), t0, t1]).fetchnumpy()
        x0, y0 = project(r['lon'], r['lat'])
        x1, y1 = project(r['lon1'], r['lat1'])
        return shot(RC.segs_xy(C.COUNTRY, x0, y0, x1, y1), path)

    S['S3_parquet'] = window_frames(src, '', C.COUNTRY, a.frames)
    S['S3_parquet']['what'] = '30-minute window per frame: Parquet scan with bucket/time predicate + lead() window function -> segments -> datashader'
    S['S3_parquet']['screenshot'] = window_shot(src, '', os.path.join(shots, 'S3_parquet.png'))
    print(f"  S3_parquet: {S['S3_parquet']}", flush=True)
    S['S4_parquet'] = window_frames(src, s4_extra, C.COUNTRY, a.frames)
    S['S4_parquet']['what'] = 'S3 plus altitude band and category semi-join on the flights file'
    S['S4_parquet']['screenshot'] = window_shot(src, s4_extra, os.path.join(shots, 'S4_parquet.png'))
    print(f"  S4_parquet: {S['S4_parquet']}", flush=True)

    # the same queries on a DuckDB in-memory table (Parquet decoding taken out)
    t = time.perf_counter()
    con.execute(f'CREATE TABLE pts AS SELECT bucket, flight_id, t, lon, lat, alt_ft FROM {src}')
    R['duckdb_table_load_s'] = round(time.perf_counter() - t, 2)
    R['rss_mb_with_table'] = C.rss_mb()
    S['S3_duckdb_table'] = window_frames('pts', '', C.COUNTRY, a.frames)
    S['S3_duckdb_table']['what'] = 'as S3_parquet, but the points sit in a DuckDB in-memory table'
    print(f"  S3_duckdb_table: {S['S3_duckdb_table']} (table load {R['duckdb_table_load_s']} s)", flush=True)
    S['S4_duckdb_table'] = window_frames('pts', s4_extra, C.COUNTRY, a.frames)
    print(f"  S4_duckdb_table: {S['S4_duckdb_table']}", flush=True)

    # ---- S2 shape: one zoomed-in frame straight from Parquet (segments that touch the Frankfurt viewport)
    x0v, x1v, y0v, y1v = C.viewport(C.HUB)
    lon_a, lon_b = x0v * 360 - 180, x1v * 360 - 180
    lat_of = lambda my: float(np.degrees(2 * np.arctan(np.exp((0.5 - my) * 2 * np.pi)) - np.pi / 2))  # noqa: E731
    lat_a, lat_b = lat_of(y1v), lat_of(y0v)
    hub_sql = f"""
        WITH w AS (
          SELECT lon, lat, lead(lon) OVER (PARTITION BY flight_id ORDER BY t) AS lon1, lead(lat) OVER (PARTITION BY flight_id ORDER BY t) AS lat1
          FROM {src})
        SELECT lon, lat, lon1, lat1 FROM w WHERE lon1 IS NOT NULL
          AND greatest(lon, lon1) >= {lon_a} AND least(lon, lon1) <= {lon_b} AND greatest(lat, lat1) >= {lat_a} AND least(lat, lat1) <= {lat_b}"""
    rows = []
    for _ in range(2):
        t = time.perf_counter()
        r = con.execute(hub_sql).fetchnumpy()
        q = ms_since(t)
        t = time.perf_counter()
        xa, ya = project(r['lon'], r['lat'])
        xb, yb = project(r['lon1'], r['lat1'])
        p = ms_since(t)
        t = time.perf_counter()
        agg = RC.segs_xy(C.HUB, xa, ya, xb, yb)
        ra = ms_since(t)
        t = time.perf_counter()
        b = RC.encode(RC.to_index(agg), 'png_p1')
        e = ms_since(t)
        rows.append(dict(query=q, prepare=p, raster=ra, encode=e, total=q + p + ra + e, n=len(xa), bytes=len(b)))
    S['S2_hub_frame_parquet'] = summarize(rows, ['query', 'prepare', 'raster', 'encode'])
    S['S2_hub_frame_parquet']['what'] = 'one Frankfurt-view frame of the full day: lead() over the whole file, keep segments touching the viewport'
    S['S2_hub_frame_parquet']['screenshot'] = shot(agg, os.path.join(shots, 'S2_hub_parquet.png'))
    print(f"  S2_hub_frame_parquet: {S['S2_hub_frame_parquet']}", flush=True)

    # ---- density by DuckDB GROUP BY on the pixel grid (points, not lines)
    def grid(source, cam, w, h, where='', params=None):
        x0, x1, y0, y1 = C.viewport(cam)
        sql = f"""SELECT CAST(floor(({MX} - {x0}) * {w / (x1 - x0)}) AS INTEGER) AS ix,
                         CAST(floor(({MY} - {y0}) * {h / (y1 - y0)}) AS INTEGER) AS iy, count(*) AS c
                  FROM {source} {where} GROUP BY ALL"""
        t = time.perf_counter()
        r = con.execute(sql, params or []).fetchnumpy()
        q = ms_since(t)
        t = time.perf_counter()
        ix, iy, c = r['ix'], r['iy'], r['c']
        m = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
        g = np.zeros((h, w), np.uint32)
        g[iy[m], ix[m]] = c[m]
        f = ms_since(t)
        return g, q, f, len(c)

    G = {}
    for label, source in (('parquet', src), ('duckdb_table', 'pts')):
        for w, h in ((C.W, C.H), (C.W // 4, C.H // 4)):
            qs, fs, cells = [], [], 0
            for _ in range(3):
                g, q, f, cells = grid(source, C.COUNTRY, w, h)
                qs.append(q)
                fs.append(f)
            G[f'{label}_{w}x{h}'] = dict(query_ms=round(float(np.median(qs)), 2), fill_ms=round(float(np.median(fs)), 2), cells=cells)
            if (w, h) == (C.W, C.H) and label == 'parquet':
                t = time.perf_counter()
                b = RC.encode(RC.to_index(g), 'png_p1')
                G[f'{label}_{w}x{h}']['encode_ms'] = round(ms_since(t), 2)
                G[f'{label}_{w}x{h}']['bytes'] = len(b)
                G['screenshot'] = shot(g, os.path.join(shots, 'grid_points.png'))
    # windowed grid frames (S3 shape, points)
    rows = []
    for i in range(20):
        t0, t1 = C.s3_window(i / 19)
        g, q, f, cells = grid(src, C.COUNTRY, C.W, C.H, 'WHERE bucket BETWEEN ? AND ? AND t >= ? AND t <= ?', [int(t0 // 600), int(t1 // 600), t0, t1])
        t = time.perf_counter()
        b = RC.encode(RC.to_index(g), 'png_p1')
        e = ms_since(t)
        rows.append(dict(query=q, fill=f, encode=e, total=q + f + e, n=cells, bytes=len(b)))
    G['S3_window_frames_parquet'] = summarize(rows, ['query', 'fill', 'encode'])
    S['grid_binning'] = G
    print(f'  grid_binning: {G}', flush=True)

    # ---- H3 binning
    if h3_ok:
        Hh = {}
        for res in (5, 6, 7, 8):
            qs = []
            for _ in range(2):
                t = time.perf_counter()
                r = con.execute(f'SELECT h3_latlng_to_cell(lat, lon, {res}) AS h, count(*) AS c FROM {src} GROUP BY ALL').fetchnumpy()
                qs.append(ms_since(t))
            Hh[f'res{res}_full_day'] = dict(query_ms=round(float(np.median(qs)), 2), cells=len(r['h']))
        rows = []
        for i in range(20):
            t0, t1 = C.s3_window(i / 19)
            t = time.perf_counter()
            r = con.execute(f'SELECT h3_latlng_to_cell(lat, lon, 6) AS h, count(*) AS c FROM {src} WHERE bucket BETWEEN ? AND ? AND t >= ? AND t <= ? GROUP BY ALL',
                            [int(t0 // 600), int(t1 // 600), t0, t1]).fetchnumpy()
            rows.append(dict(total=ms_since(t), n=len(r['h']), bytes=len(r['h']) * 12))
        Hh['res6_S3_window_frames'] = summarize(rows, [])
        Hh['note'] = 'query time only: returns (cell id, count); drawing the hexagons is left to the client and was not measured'
        S['h3_binning'] = Hh
        print(f'  h3_binning: {Hh}', flush=True)

    R['locked_s'] = round(time.perf_counter() - t_locked, 1)
    C.release_lock(lock)
    R['memory'] = dict(rss_mb=C.rss_mb(), peak_rss_mb=C.peak_rss_mb())
    print(f"  memory {R['memory']} locked {R['locked_s']} s", flush=True)
    C.dump(os.path.join(a.out, name + '.json'), R)
    return 0


if __name__ == '__main__':
    sys.exit(main())
