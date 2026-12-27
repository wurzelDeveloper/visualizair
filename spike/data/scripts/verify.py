import sys, duckdb, pyarrow as pa, numpy as np, glob, os
out, name = sys.argv[1], sys.argv[2]
con = duckdb.connect(); con.execute("SET threads=20")
for lv in ("L0", "L1_5s", "L2_30s_turn"):
    p = f"{out}/{name}_{lv}.parquet"
    r = con.execute(f"""
      SELECT count(*) n, sum(CASE WHEN pb IS NOT NULL AND (bucket, flight_id, t) < (pb, pf, pt) THEN 1 ELSE 0 END) AS out_of_order,
             sum(CASE WHEN bucket <> CAST(floor(t/600) AS SMALLINT) THEN 1 ELSE 0 END) bad_bucket,
             min(ts), max(ts), min(t), max(t), count(DISTINCT flight_id), count(DISTINCT bucket)
      FROM (SELECT bucket, flight_id, t, ts, lag(bucket) OVER (ORDER BY file_row_number) pb,
                   lag(flight_id) OVER (ORDER BY file_row_number) pf, lag(t) OVER (ORDER BY file_row_number) pt
            FROM read_parquet('{p}', file_row_number=true))""").fetchone()
    print(lv, r)
    # per-flight time monotonic and duplicates
    r = con.execute(f"""SELECT sum(CASE WHEN dt <= 0 THEN 1 ELSE 0 END), min(dt), quantile_cont(dt, [0.5, 0.9, 0.99]), max(dt)
       FROM (SELECT t - lag(t) OVER (PARTITION BY flight_id ORDER BY t) dt FROM read_parquet('{p}'))""").fetchone()
    print("   per-flight dt: nonpositive, min, q50/90/99, max =", r)
    print("   compression:", con.execute(f"SELECT DISTINCT compression FROM parquet_metadata('{p}')").fetchall())
for f in sorted(glob.glob(f"{out}/render/*.arrow")):
    with pa.memory_map(f) as src:
        rd = pa.ipc.open_file(src)
        assert rd.num_record_batches == 1
        b = rd.get_batch(0)
        pos = b.column("positions"); ts = b.column("timestamps"); al = b.column("alt_ft")
        xyz = pos.values.values.to_numpy(zero_copy_only=True).reshape(-1, 3)
        t = ts.values.to_numpy(zero_copy_only=True)
        o = pos.offsets.to_numpy(); o2 = ts.offsets.to_numpy(); o3 = al.offsets.to_numpy()
        assert (o == o2).all() and (o == o3).all() and o[-1] == len(xyz) == len(t)
        nv = b.column("n_vertices").to_numpy(); assert (np.diff(o) == nv).all() and nv.min() >= 2
        # time strictly increasing inside each flight
        d = np.diff(t); d[o[1:-1] - 1] = 1
        comp = [rb for rb in [rd.schema.metadata]]
        print(os.path.basename(f), "flights", b.num_rows, "verts", len(xyz), "lon", xyz[:,0].min(), xyz[:,0].max(), "lat", xyz[:,1].min(), xyz[:,1].max(),
              "alt_m", xyz[:,2].min(), xyz[:,2].max(), "t", t.min(), t.max(), "non-increasing t:", int((d <= 0).sum()),
              "null rows:", sum(b.column(i).null_count for i in range(b.num_columns)))
print(rd.schema.to_string(show_schema_metadata=False))
