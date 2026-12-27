"""real1hz: the real flights, linearly interpolated onto integer seconds (1 Hz).
NOT measured positions: geometry and timing come from the real traces, the density is synthetic.
Usage: resample_real_1hz.py REAL_STAGE_DIR OUT_STAGE_DIR
"""
import sys, os, time, shutil, json
import numpy as np, duckdb, pyarrow as pa, pyarrow.parquet as pq
src, dst = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(dst, "points"), exist_ok=True)
t0 = time.time()
con = duckdb.connect(); con.execute("SET threads=20")
d = con.execute(f"""
SELECT fkey, t, lat, lon, on_ground, vrate_fpm, track_deg,
  coalesce(alt_ft, last_value(alt_ft IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
           first_value(alt_ft IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING), 0.0) AS alt,
  coalesce(gs_kt, last_value(gs_kt IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
           first_value(gs_kt IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING), 0.0) AS gs,
  coalesce(track_deg, last_value(track_deg IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
           first_value(track_deg IGNORE NULLS) OVER (PARTITION BY fkey ORDER BY t ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING), 0.0) AS trk,
  coalesce(vrate_fpm, 0.0) AS vr
FROM read_parquet('{src}/points/*.parquet') ORDER BY fkey, t""").fetchnumpy()
fk = np.asarray(d["fkey"]).astype(np.int64); t = np.asarray(d["t"], dtype=np.float64)
brk = np.flatnonzero(np.diff(fk)) + 1
starts = np.concatenate([[0], brk]); ends = np.concatenate([brk, [len(fk)]])
k0 = np.ceil(t[starts]).astype(np.int64); k1 = np.floor(t[ends - 1]).astype(np.int64)
cnt = np.maximum(k1 - k0 + 1, 0)
cnt[(ends - starts) < 2] = 0
tot = int(cnt.sum())
fq = np.repeat(fk[starts], cnt)
off = np.concatenate([[0], np.cumsum(cnt)])[:-1]
tq = (np.arange(tot, dtype=np.int64) - np.repeat(off, cnt) + np.repeat(k0, cnt)).astype(np.float64)
K = 100000.0
T = fk * K + t; Q = fq * K + tq
prev = np.clip(np.searchsorted(T, Q, side="right") - 1, 0, len(T) - 1)
tbl = pa.table({
    "fkey": pa.array(fq.astype(np.int32)), "t": pa.array(tq),
    "lat": pa.array(np.round(np.interp(Q, T, np.asarray(d["lat"], dtype=np.float64)), 6)),
    "lon": pa.array(np.round(np.interp(Q, T, np.asarray(d["lon"], dtype=np.float64)), 6)),
    "alt_ft": pa.array((np.round(np.interp(Q, T, np.asarray(d["alt"], dtype=np.float64)) / 25.0) * 25.0).astype(np.float32)),
    "on_ground": pa.array(np.asarray(d["on_ground"])[prev]),
    "gs_kt": pa.array(np.round(np.interp(Q, T, np.asarray(d["gs"], dtype=np.float64)), 1).astype(np.float32)),
    "track_deg": pa.array(np.asarray(d["trk"], dtype=np.float32)[prev]),
    "vrate_fpm": pa.array(np.asarray(d["vr"], dtype=np.float32)[prev]),
})
pq.write_table(tbl, os.path.join(dst, "points", "part_0000.parquet"), compression="zstd", compression_level=1)
shutil.copy(os.path.join(src, "flights_meta.parquet"), os.path.join(dst, "flights_meta.parquet"))
st = dict(points=tot, flights_in=int(len(starts)), flights_out=int((cnt > 0).sum()), seconds=round(time.time() - t0, 2))
json.dump(st, open(os.path.join(dst, "resample_stats.json"), "w")); print(st)
