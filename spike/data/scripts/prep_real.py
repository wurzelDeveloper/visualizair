"""Real data: parsed trace points -> flights (split on time gaps) -> staged points + flight meta.

Usage: prep_real.py PARSED_DIR STAGE_DIR DAY_ORIGIN_EPOCH [GAP_S=600]
"""
import sys, os, json, time
import duckdb

parsed, stage, origin = sys.argv[1], sys.argv[2], float(sys.argv[3])
gap = float(sys.argv[4]) if len(sys.argv) > 4 else 600.0
os.makedirs(os.path.join(stage, "points"), exist_ok=True)
con = duckdb.connect()
con.execute("SET threads=20; SET memory_limit='24GB'")
t0 = time.time()
# 1. order per aircraft, drop exact duplicate timestamps, split on gaps
con.execute(f"""
CREATE TABLE p AS
WITH a AS (
  SELECT *, ts - {origin} AS t,
         lag(ts) OVER (PARTITION BY icao24 ORDER BY ts) AS pts
  FROM read_parquet('{parsed}/part_*.parquet')
), b AS (
  SELECT * FROM a WHERE pts IS NULL OR ts > pts
), c AS (
  SELECT *, lag(ts) OVER (PARTITION BY icao24 ORDER BY ts) AS pts2 FROM b
), d AS (
  SELECT *, sum(CASE WHEN pts2 IS NULL OR ts - pts2 > {gap} THEN 1 ELSE 0 END)
            OVER (PARTITION BY icao24 ORDER BY ts ROWS UNBOUNDED PRECEDING) AS leg,
         CASE WHEN pts2 IS NULL OR ts - pts2 > {gap} THEN NULL ELSE ts - pts2 END AS dt
  FROM c
)
SELECT * EXCLUDE (pts, pts2) FROM d
""")
n_raw = con.execute(f"SELECT count(*) FROM read_parquet('{parsed}/part_*.parquet')").fetchone()[0]
n_pts = con.execute("SELECT count(*) FROM p").fetchone()[0]
con.execute("""
CREATE TABLE fk AS
SELECT icao24, leg, row_number() OVER (ORDER BY min(t), icao24) - 1 AS fkey,
       count(*) n, min(t) t0, max(t) t1,
       mode(callsign) AS callsign,
       arg_min(coalesce(alt_baro_ft, CASE WHEN on_ground THEN 0 END), t) AS alt_first,
       arg_max(coalesce(alt_baro_ft, CASE WHEN on_ground THEN 0 END), t) AS alt_last,
       arg_min(lon, t) lon_first, arg_min(lat, t) lat_first, arg_max(lon, t) lon_last, arg_max(lat, t) lat_last,
       max(alt_baro_ft) alt_max, bool_or(on_ground) any_ground,
       sum(CASE WHEN (flags & 2) <> 0 THEN 1 ELSE 0 END) AS n_leg_flags
FROM p GROUP BY icao24, leg
""")
# category heuristic (documented in the report):
#  4 local/low-level: never above 10,000 ft
#  else start_low = first point below 6,000 ft (or on ground), end_low likewise
#  3 domestic (start_low and end_low), 1 departure (start_low), 2 arrival (end_low), 0 overflight
con.execute(f"""
CREATE TABLE meta AS
SELECT f.fkey, CAST(f.icao24 AS VARCHAR) icao24, f.callsign,
       CAST(CASE WHEN coalesce(f.alt_max, 0) < 10000 THEN 4
            WHEN coalesce(f.alt_first, 99999) < 6000 AND coalesce(f.alt_last, 99999) < 6000 THEN 3
            WHEN coalesce(f.alt_first, 99999) < 6000 THEN 1
            WHEN coalesce(f.alt_last, 99999) < 6000 THEN 2
            ELSE 0 END AS UTINYINT) AS category,
       a.registration, a.typecode, f.n_leg_flags
FROM fk f LEFT JOIN (SELECT icao24, any_value(registration) registration, any_value(typecode) typecode
                     FROM read_parquet('{parsed}/_aircraft.parquet') GROUP BY 1) a
     ON CAST(f.icao24 AS VARCHAR) = a.icao24
""")
con.execute("""ALTER TABLE meta ADD COLUMN category_name VARCHAR""")
con.execute("""UPDATE meta SET category_name = CASE category WHEN 0 THEN 'overflight' WHEN 1 THEN 'departure'
               WHEN 2 THEN 'arrival' WHEN 3 THEN 'domestic' ELSE 'local_low_level' END""")
con.execute(f"COPY meta TO '{stage}/flights_meta.parquet' (FORMAT parquet)")
con.execute(f"""
COPY (SELECT CAST(fk.fkey AS INTEGER) fkey, p.t, p.lat, p.lon, p.alt_baro_ft AS alt_ft, p.on_ground,
             p.gs_kt, p.track_deg, p.vrate_fpm, p.alt_geom_ft, p.flags, CAST(p.src AS VARCHAR) src
      FROM p JOIN fk ON p.icao24 = fk.icao24 AND p.leg = fk.leg ORDER BY fkey, t)
TO '{stage}/points/part_0000.parquet' (FORMAT parquet, COMPRESSION zstd)
""")
t_prep = time.time() - t0

# sampling interval distribution (within flights, i.e. gaps <= GAP_S)
q = con.execute("""
SELECT count(*) n, avg(dt) mean, min(dt) mn,
       quantile_cont(dt, [0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99]) q
FROM p WHERE dt IS NOT NULL""").fetchone()
edges = [0, 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 7.5, 10.5, 15.5, 20.5, 30.5, 60.5, 120.5, 300.5, 600.5]
hist = con.execute("""
SELECT b, count(*) FROM (SELECT CASE """ + " ".join(f"WHEN dt <= {e} THEN {i}" for i, e in enumerate(edges[1:])) +
                   """ END AS b FROM p WHERE dt IS NOT NULL) GROUP BY b ORDER BY b""").fetchall()
air = con.execute("""
SELECT quantile_cont(dt, [0.10, 0.25, 0.50, 0.75, 0.90, 0.99]) FROM p
WHERE dt IS NOT NULL AND NOT on_ground AND alt_baro_ft > 20000""").fetchone()[0]
low = con.execute("""
SELECT quantile_cont(dt, [0.10, 0.25, 0.50, 0.75, 0.90, 0.99]) FROM p
WHERE dt IS NOT NULL AND NOT on_ground AND alt_baro_ft <= 10000""").fetchone()[0]
src = con.execute("SELECT CAST(src AS VARCHAR), count(*) FROM p GROUP BY 1 ORDER BY 2 DESC").fetchall()
cats = con.execute("SELECT category_name, count(*), sum(n) FROM meta JOIN fk USING (fkey) GROUP BY 1 ORDER BY 2 DESC").fetchall()
legs = con.execute("SELECT sum(n_leg_flags), count(*) FROM fk").fetchone()
per_flight = con.execute("SELECT quantile_cont(n, [0.1, 0.5, 0.9, 0.99]), quantile_cont(t1 - t0, [0.1, 0.5, 0.9, 0.99]), sum(CASE WHEN n < 2 THEN 1 ELSE 0 END) FROM fk").fetchone()
stats = dict(points_parsed_in_box=n_raw, points_after_dedup=n_pts, gap_s=gap,
             n_aircraft=con.execute("SELECT count(DISTINCT icao24) FROM p").fetchone()[0],
             n_flights=legs[1], readsb_leg_flags_in_box=int(legs[0] or 0),
             interval=dict(n=q[0], mean=q[1], min=q[2],
                           quantiles=dict(zip(["p01", "p05", "p10", "p25", "p50", "p75", "p90", "p95", "p99"], q[3]))),
             interval_hist=[dict(lo=edges[b], hi=edges[b + 1], n=n) for b, n in hist if b is not None],
             interval_quantiles_above_FL200=dict(zip(["p10", "p25", "p50", "p75", "p90", "p99"], air)),
             interval_quantiles_below_10000ft=dict(zip(["p10", "p25", "p50", "p75", "p90", "p99"], low)),
             sources=src, categories=cats,
             points_per_flight_q=dict(zip(["p10", "p50", "p90", "p99"], per_flight[0])),
             duration_s_q=dict(zip(["p10", "p50", "p90", "p99"], per_flight[1])),
             flights_with_one_point=int(per_flight[2]), prep_s=round(t_prep, 2))
json.dump(stats, open(os.path.join(stage, "real_stats.json"), "w"), indent=1, default=str)
print(json.dumps(stats, indent=1, default=str))
