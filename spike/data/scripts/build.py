"""Build L0/L1/L2 Parquet, the per-flight summary and the render-ready Arrow IPC files.

Usage: build.py NAME STAGE_DIR OUT_DIR DAY_ORIGIN_EPOCH [--l0-render] [--allflight-variants]

STAGE_DIR/points/*.parquet : fkey, t (s since day origin), lat, lon, alt_ft, on_ground, gs_kt,
                             track_deg, vrate_fpm (+ optional extra columns, passed through)
STAGE_DIR/flights_meta.parquet : fkey, icao24, callsign, category, category_name (+ extras)
"""
import sys, os, json, time, datetime
import numpy as np
import duckdb
import pyarrow as pa

name, stage, out, origin = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
flags = set(sys.argv[5:])
os.makedirs(out, exist_ok=True); os.makedirs(os.path.join(out, "render"), exist_ok=True)
tmpdir = os.path.join(stage, "_duckdb_tmp"); os.makedirs(tmpdir, exist_ok=True)
con = duckdb.connect()
con.execute(f"SET threads=20; SET memory_limit='28GB'; SET temp_directory='{tmpdir}'")
PTS = f"read_parquet('{stage}/points/*.parquet')"
META = f"read_parquet('{stage}/flights_meta.parquet')"
L0 = os.path.join(out, f"{name}_L0.parquet"); L1 = os.path.join(out, f"{name}_L1_5s.parquet")
L2 = os.path.join(out, f"{name}_L2_30s_turn.parquet"); FL = os.path.join(out, f"{name}_flights.parquet")
L1_STEP, L2_STEP, TURN_DEG, TURN_RATE_MIN, TURN_GS_MIN = 5.0, 30.0, 10.0, 0.3, 50.0
PQ = "(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)"
stats = dict(name=name, day_origin_epoch_s=origin,
             day_origin_iso=datetime.datetime.fromtimestamp(origin, datetime.timezone.utc).isoformat(),
             duckdb=duckdb.__version__, pyarrow=pa.__version__, steps={})
def timed(label, sql):
    t = time.time(); con.execute(sql); dt = round(time.time() - t, 2)
    stats["steps"][label] = dt; print(f"{label}: {dt}s", flush=True)

pt_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {PTS}").fetchall()]
extra_pt = [c for c in pt_cols if c not in ("fkey", "t", "lat", "lon", "alt_ft", "on_ground", "gs_kt", "track_deg", "vrate_fpm")]
meta_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {META}").fetchall()]
extra_meta = [c for c in meta_cols if c not in ("fkey", "icao24", "callsign", "category", "category_name")]

# ---- flights (ids in order of first appearance) ----
timed("flights_aggregate", f"""
CREATE TABLE fl AS
SELECT CAST(row_number() OVER (ORDER BY a.t0, a.fkey) - 1 AS INTEGER) AS flight_id, a.*, m.* EXCLUDE (fkey)
FROM (SELECT fkey, min(t) t0, max(t) t1, count(*) n_l0,
             min(lon) lon_min, max(lon) lon_max, min(lat) lat_min, max(lat) lat_max,
             min(alt_ft) alt_min_ft, max(alt_ft) alt_max_ft,
             arg_min(lon, t) first_lon, arg_min(lat, t) first_lat, arg_max(lon, t) last_lon, arg_max(lat, t) last_lat
      FROM {PTS} GROUP BY fkey) a JOIN {META} m USING (fkey)
""")
# ---- L0 ----
xp = "".join(f", p.{c}" for c in extra_pt)
timed("L0_sort_write", f"""
COPY (SELECT CAST(floor(p.t / 600) AS SMALLINT) AS bucket, f.flight_id, to_timestamp({origin} + p.t) AS ts, p.t,
             f.icao24, f.callsign, p.lat, p.lon, p.alt_ft, p.on_ground, p.gs_kt, p.track_deg, p.vrate_fpm{xp}
      FROM {PTS} p JOIN fl f USING (fkey) ORDER BY bucket, flight_id, t) TO '{L0}' {PQ}
""")
# ---- L1: first sample of every 5 s bin (bins aligned to the day origin), plus first and last point ----
timed("L1_build_write", f"""
COPY (WITH a AS (SELECT *, CAST(floor(t / {L1_STEP}) AS INTEGER) AS b_ FROM read_parquet('{L0}')),
           w AS (SELECT *, lag(b_) OVER (PARTITION BY flight_id ORDER BY t) AS pb_,
                           lead(b_) OVER (PARTITION BY flight_id ORDER BY t) AS nb_ FROM a)
      SELECT * EXCLUDE (b_, pb_, nb_) FROM w WHERE pb_ IS NULL OR b_ <> pb_ OR nb_ IS NULL
      ORDER BY bucket, flight_id, t) TO '{L1}' {PQ}
""")
# ---- L2: from L1; first sample of every 30 s bin + first/last + turn keep-points ----
# turn keep-point: accumulate |track change| between consecutive L1 samples while actually turning
# (rate >= TURN_RATE_MIN deg/s, airborne, gs >= TURN_GS_MIN); keep a point each time the accumulated
# turn passes another TURN_DEG degrees.
timed("L2_build_write", f"""
COPY (WITH a AS (SELECT *, CAST(floor(t / {L2_STEP}) AS INTEGER) AS b_,
                        lag(track_deg) OVER w AS ptrk_, lag(t) OVER w AS pt_
                 FROM read_parquet('{L1}') WINDOW w AS (PARTITION BY flight_id ORDER BY t)),
           b AS (SELECT *, CASE WHEN ptrk_ IS NULL OR track_deg IS NULL OR on_ground OR coalesce(gs_kt, 999) < {TURN_GS_MIN} THEN 0.0
                                ELSE abs(((track_deg - ptrk_ + 540.0) % 360.0) - 180.0) END AS d_ FROM a),
           c AS (SELECT *, sum(CASE WHEN d_ / greatest(t - pt_, 0.5) >= {TURN_RATE_MIN} THEN d_ ELSE 0.0 END)
                           OVER (PARTITION BY flight_id ORDER BY t ROWS UNBOUNDED PRECEDING) AS cum_ FROM b),
           d AS (SELECT *, lag(b_) OVER w AS pb_, lead(b_) OVER w AS nb_, lag(floor(cum_ / {TURN_DEG})) OVER w AS pc_
                 FROM c WINDOW w AS (PARTITION BY flight_id ORDER BY t))
      SELECT * EXCLUDE (b_, ptrk_, pt_, d_, cum_, pb_, nb_, pc_),
             (pb_ IS NOT NULL AND b_ = pb_ AND nb_ IS NOT NULL) AS turn_keep
      FROM d WHERE pb_ IS NULL OR b_ <> pb_ OR nb_ IS NULL OR floor(cum_ / {TURN_DEG}) <> pc_
      ORDER BY bucket, flight_id, t) TO '{L2}' {PQ}
""")
# ---- per-flight summary ----
xm = "".join(f", f.{c}" for c in extra_meta)
timed("flights_summary_write", f"""
COPY (SELECT f.flight_id, f.icao24, f.callsign, f.category, f.category_name,
             to_timestamp({origin} + f.t0) AS ts_start, to_timestamp({origin} + f.t1) AS ts_end,
             f.t0 AS t_start, f.t1 AS t_end, f.t1 - f.t0 AS duration_s,
             f.n_l0, coalesce(c1.n, 0) AS n_l1, coalesce(c2.n, 0) AS n_l2, coalesce(c2.nt, 0) AS n_l2_turn_keep,
             CASE WHEN f.n_l0 > 1 THEN (f.t1 - f.t0) / (f.n_l0 - 1) END AS mean_dt_s, c1.path_km,
             f.lon_min, f.lon_max, f.lat_min, f.lat_max, f.alt_min_ft, f.alt_max_ft,
             f.first_lon, f.first_lat, f.last_lon, f.last_lat{xm}
      FROM fl f
      LEFT JOIN (SELECT flight_id, count(*) n, sum(seg) path_km FROM (
                   SELECT flight_id, 2 * 6371.0088 * asin(sqrt(least(1.0,
                            pow(sin(radians(lat - lag(lat) OVER w) / 2), 2) + cos(radians(lat)) * cos(radians(lag(lat) OVER w))
                            * pow(sin(radians(lon - lag(lon) OVER w) / 2), 2)))) AS seg
                   FROM read_parquet('{L1}') WINDOW w AS (PARTITION BY flight_id ORDER BY t)) GROUP BY 1) c1 USING (flight_id)
      LEFT JOIN (SELECT flight_id, count(*) n, sum(CASE WHEN turn_keep THEN 1 ELSE 0 END) nt
                 FROM read_parquet('{L2}') GROUP BY 1) c2 USING (flight_id)
      ORDER BY f.flight_id) TO '{FL}' (FORMAT parquet, COMPRESSION zstd)
""")
con.execute(f"CREATE TABLE fs AS SELECT * FROM read_parquet('{FL}')")
N = {k: con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchone()[0] for k, p in (("L0", L0), ("L1", L1), ("L2", L2))}
stats["rows"] = N
stats["flights"] = con.execute("SELECT count(*) FROM fs").fetchone()[0]
stats["bytes"] = {k: os.path.getsize(p) for k, p in (("L0", L0), ("L1", L1), ("L2", L2), ("flights", FL))}
stats["l2_turn_keep_points"] = con.execute("SELECT sum(n_l2_turn_keep) FROM fs").fetchone()[0]
stats["row_groups"] = {k: con.execute(f"SELECT count(DISTINCT row_group_id) FROM parquet_metadata('{p}')").fetchone()[0]
                       for k, p in (("L0", L0), ("L1", L1), ("L2", L2))}
stats["categories"] = con.execute("SELECT category, category_name, count(*), sum(n_l0) FROM fs GROUP BY 1, 2 ORDER BY 1").fetchall()
stats["schema_L0"] = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{L0}')").fetchall()]
stats["schema_L2"] = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{L2}')").fetchall()]
stats["schema_flights"] = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{FL}')").fetchall()]
print(json.dumps({k: stats[k] for k in ("rows", "flights", "bytes", "l2_turn_keep_points", "row_groups")}, default=str), flush=True)

# ---------------- render-ready Arrow IPC ----------------
cat_names = dict(con.execute("SELECT DISTINCT category, category_name FROM fs").fetchall())
has_null_alt = con.execute(f"SELECT count(*) FROM read_parquet('{L0}') WHERE alt_ft IS NULL").fetchone()[0] > 0
stats["l0_null_alt_rows"] = con.execute(f"SELECT count(*) FROM read_parquet('{L0}') WHERE alt_ft IS NULL").fetchone()[0]
_rows = con.execute("SELECT flight_id, icao24, callsign, category FROM fs ORDER BY flight_id").fetchall()
fs = {"flight_id": np.array([r[0] for r in _rows], dtype=np.int64), "icao24": [r[1] for r in _rows],
      "callsign": [r[2] for r in _rows], "category": np.array([r[3] for r in _rows], dtype=np.uint8)}
POS_T = pa.list_(pa.field("vertices", pa.list_(pa.field("xyz", pa.float32(), nullable=False), 3), nullable=False))
SCHEMA_FIELDS = [
    pa.field("flight_id", pa.int32(), nullable=False), pa.field("icao24", pa.string()), pa.field("callsign", pa.string()),
    pa.field("category", pa.uint8(), nullable=False), pa.field("n_vertices", pa.int32(), nullable=False),
    pa.field("t_start", pa.float32(), nullable=False), pa.field("t_end", pa.float32(), nullable=False),
    pa.field("positions", POS_T, nullable=False),
    pa.field("timestamps", pa.list_(pa.field("t", pa.float32(), nullable=False)), nullable=False),
    pa.field("alt_ft", pa.list_(pa.field("alt_ft", pa.float32(), nullable=False)), nullable=False),
]
manifest = []

def render(fname, src_sql, level, how):
    t0 = time.time()
    if has_null_alt:
        q = f"""WITH s AS ({src_sql}),
        f AS (SELECT flight_id, t, lon, lat, coalesce(alt_ft,
                last_value(alt_ft IGNORE NULLS) OVER (PARTITION BY flight_id ORDER BY t ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
                first_value(alt_ft IGNORE NULLS) OVER (PARTITION BY flight_id ORDER BY t ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING),
                0.0) AS alt_ft FROM s)
        SELECT flight_id, CAST(t AS FLOAT) t, CAST(lon AS FLOAT) lon, CAST(lat AS FLOAT) lat, CAST(alt_ft AS FLOAT) alt_ft
        FROM f ORDER BY flight_id, t"""
    else:
        q = f"""SELECT flight_id, CAST(t AS FLOAT) t, CAST(lon AS FLOAT) lon, CAST(lat AS FLOAT) lat, CAST(alt_ft AS FLOAT) alt_ft
        FROM ({src_sql}) ORDER BY flight_id, t"""
    d = con.execute(q).fetchnumpy()
    fid = np.asarray(d["flight_id"]); n = len(fid)
    brk = np.flatnonzero(np.diff(fid)) + 1
    starts = np.concatenate([[0], brk]); ends = np.concatenate([brk, [n]])
    cnt = ends - starts
    dropped = int((cnt < 2).sum())
    if dropped:   # a path needs two vertices
        keep = np.repeat(cnt >= 2, cnt)
        d = {k: np.asarray(v)[keep] for k, v in d.items()}
        fid = d["flight_id"]; n = len(fid)
        brk = np.flatnonzero(np.diff(fid)) + 1
        starts = np.concatenate([[0], brk]); ends = np.concatenate([brk, [n]]); cnt = ends - starts
    offsets = np.concatenate([[0], np.cumsum(cnt)]).astype(np.int32)
    xyz = np.empty((n, 3), dtype=np.float32)
    xyz[:, 0] = d["lon"]; xyz[:, 1] = d["lat"]; xyz[:, 2] = np.asarray(d["alt_ft"], dtype=np.float32) * np.float32(0.3048)
    assert np.isfinite(xyz).all()
    coords = pa.FixedSizeListArray.from_arrays(pa.array(xyz.reshape(-1)), type=POS_T.value_type)
    off = pa.array(offsets)
    positions = pa.ListArray.from_arrays(off, coords, type=POS_T)
    tarr = np.ascontiguousarray(d["t"], dtype=np.float32)
    timestamps = pa.ListArray.from_arrays(off, pa.array(tarr), type=SCHEMA_FIELDS[8].type)
    altl = pa.ListArray.from_arrays(off, pa.array(np.ascontiguousarray(d["alt_ft"], dtype=np.float32)), type=SCHEMA_FIELDS[9].type)
    ids = fid[starts]
    ix = np.searchsorted(fs["flight_id"], ids)
    assert (fs["flight_id"][ix] == ids).all()
    desc = dict(dataset=name, level=level, how=how, file=fname)
    md = {"dataset": name, "level": level, "description": how, "day_origin_epoch_s": repr(origin),
          "day_origin_iso": stats["day_origin_iso"], "n_flights": str(len(ids)), "n_vertices": str(n),
          "bbox_lon_lat": "5.5,47.0,15.5,55.5", "category_names": json.dumps({int(k): v for k, v in cat_names.items()}),
          "positions": "lon_deg, lat_deg (WGS84), altitude_m (barometric, ft*0.3048)",
          "timestamps": "seconds since day origin (UTC)"}
    schema = pa.schema(SCHEMA_FIELDS, metadata=md)
    batch = pa.record_batch([
        pa.array(ids.astype(np.int32)), pa.array([fs["icao24"][i] for i in ix], pa.string()),
        pa.array([fs["callsign"][i] for i in ix], pa.string()),
        pa.array(np.asarray(fs["category"][ix], dtype=np.uint8)), pa.array(cnt.astype(np.int32)),
        pa.array(tarr[starts]), pa.array(tarr[ends - 1]), positions, timestamps, altl], schema=schema)
    path = os.path.join(out, "render", fname)
    with pa.OSFile(path, "wb") as sink:
        with pa.ipc.new_file(sink, schema) as w:   # default IpcWriteOptions: no body compression
            w.write_batch(batch)
    desc.update(flights=int(len(ids)), vertices=int(n), segments=int(n - len(ids)), bytes=os.path.getsize(path),
                flights_dropped_lt2_vertices=dropped, max_vertices_per_flight=int(cnt.max()),
                build_s=round(time.time() - t0, 2))
    manifest.append(desc); print("render", json.dumps(desc), flush=True)

LV = {"L0": L0, "L1": L1, "L2": L2}
COLS = "flight_id, t, lon, lat, alt_ft"
def full_sql(level): return f"SELECT {COLS} FROM read_parquet('{LV[level]}')"

render(f"{name}_L2_full.arrow", full_sql("L2"), "L2",
       "all flights, L2 (30 s grid + first/last + turn keep-points)")
render(f"{name}_L1_full.arrow", full_sql("L1"), "L1", "all flights, L1 (5 s grid + first/last)")
if "--l0-render" in flags:
    render(f"{name}_L0_full.arrow", full_sql("L0"), "L0", "all flights, L0 (raw sampling)")

# flight subsets: one fixed random permutation of flight ids (seed 42); a subset is the shortest prefix of
# that permutation whose vertex total at the chosen level reaches the target, so subsets are nested.
perm = np.random.default_rng(42).permutation(fs["flight_id"])
nv = {lv: dict(con.execute(f"SELECT flight_id, {col} FROM fs WHERE {col} >= 2").fetchall())
      for lv, col in (("L0", "n_l0"), ("L1", "n_l1"), ("L2", "n_l2"))}
for target, label in ((1_000_000, "1M"), (2_000_000, "2M"), (5_000_000, "5M"), (10_000_000, "10M")):
    level = next((lv for lv in ("L2", "L1", "L0") if N[lv] >= target), None)
    if level is None:
        manifest.append(dict(dataset=name, file=None, target=label,
                             how=f"NOT BUILT: the finest level (L0) has only {N['L0']} points, fewer than the target"))
        print("skip", label, flush=True); continue
    c = np.cumsum([nv[level].get(int(f), 0) for f in perm])
    k = int(np.searchsorted(c, target)) + 1
    if k > 1 and abs(c[k - 2] - target) < abs(c[min(k, len(c)) - 1] - target): k -= 1
    sel = perm[:k]
    con.execute("CREATE OR REPLACE TABLE sel AS SELECT unnest(?) AS flight_id", [list(map(int, sel))])
    render(f"{name}_r{label}_{level}_subset.arrow",
           f"SELECT {COLS} FROM read_parquet('{LV[level]}') WHERE flight_id IN (SELECT flight_id FROM sel)", level,
           f"{level}, random subset of flights: first {k} of {len(perm)} flight ids in a seed-42 permutation "
           f"(target {label} vertices)")
if "--allflight-variants" in flags:
    for target, label in ((2_000_000, "2M"), (5_000_000, "5M"), (10_000_000, "10M")):
        step = max(1, int(round(N["L0"] / target)))
        render(f"{name}_r{label}_all_{step}s.arrow",
               f"""SELECT {COLS} FROM (SELECT *, lag(b_) OVER w AS pb_, lead(b_) OVER w AS nb_
                    FROM (SELECT {COLS}, CAST(floor(t / {step}) AS INTEGER) AS b_ FROM read_parquet('{L0}'))
                    WINDOW w AS (PARTITION BY flight_id ORDER BY t)) WHERE pb_ IS NULL OR b_ <> pb_ OR nb_ IS NULL""",
               f"L0@{step}s", f"all flights, L0 decimated on a {step} s grid (first sample per bin + first/last point, "
               f"no turn keep-points); target {label} vertices")
stats["render"] = manifest
json.dump(stats, open(os.path.join(out, f"{name}_build_stats.json"), "w"), indent=1, default=str)
print("done", flush=True)
