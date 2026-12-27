"""Explode render Arrow files (one row per flight) into point tables for tangram's stock inputs:
   CSV (drag-and-drop trajectory importer) and Parquet (Python Session.push -> ScatterLayer)."""
import json, sys, time
from pathlib import Path
import numpy as np, pyarrow as pa, pyarrow.ipc as ipc, pyarrow.parquet as pq, pyarrow.csv as pacsv, pyarrow.compute as pc

DATA = Path(__file__).resolve().parents[2] / "data" / "out"
OUT = Path(__file__).resolve().parents[1] / "stockdata"
SETS = {  # name -> (render file, max vertices or None)
    "real_100k": ("real/render/real_r1M_L2_subset.arrow", 100_000),
    "real_250k": ("real/render/real_r1M_L2_subset.arrow", 250_000),
    "real_500k": ("real/render/real_r1M_L2_subset.arrow", 500_000),
    "real_1M": ("real/render/real_r1M_L2_subset.arrow", None),
    "real_L2_full": ("real/render/real_L2_full.arrow", None),
    "real_2M": ("real/render/real_r2M_L1_subset.arrow", None),
    "real_L1_full": ("real/render/real_L1_full.arrow", None),
    "real_5M": ("real/render/real_r5M_L0_subset.arrow", None),
    "synth_10M": ("synth/render/synth_r10M_all_4s.arrow", None),
}
which = sys.argv[1:] or list(SETS)
man = {}
for name in which:
    src, cap = SETS[name]
    t0 = time.time()
    tb = ipc.open_file(DATA / src).read_all()
    meta = {k.decode(): v.decode() for k, v in tb.schema.metadata.items()}
    origin = float(meta["day_origin_epoch_s"]); cats = json.loads(meta["category_names"])
    nv = tb["n_vertices"].to_numpy()
    if cap:
        k = int(np.searchsorted(np.cumsum(nv), cap)) + 1
        tb = tb.slice(0, k); nv = nv[:k]
    pos = tb["positions"].combine_chunks()
    off = pos.offsets.to_numpy(); xyz = pos.values.values.to_numpy()[off[0] * 3: off[-1] * 3].reshape(-1, 3)
    tsl = tb["timestamps"].combine_chunks(); t = tsl.values.to_numpy()[tsl.offsets[0].as_py(): tsl.offsets[-1].as_py()]
    al = tb["alt_ft"].combine_chunks(); alt = al.values.to_numpy()[al.offsets[0].as_py(): al.offsets[-1].as_py()]
    fid = np.repeat(tb["flight_id"].to_numpy(), nv)
    cat = np.repeat(tb["category"].to_numpy(), nv)
    catname = pa.DictionaryArray.from_arrays(pa.array(cat, pa.int8()), pa.array(cats if isinstance(cats, list) else [cats[str(i)] for i in range(len(cats))]))
    pts = pa.table({
        "flight_id": pa.array(fid, pa.int32()),
        "timestamp": pa.array(np.round(origin + t.astype(np.float64), 1)),   # epoch seconds
        "latitude": pa.array(np.round(xyz[:, 1].astype(np.float64), 5)),
        "longitude": pa.array(np.round(xyz[:, 0].astype(np.float64), 5)),
        "altitude": pa.array(np.round(alt.astype(np.float64), 0)),             # feet
        "name": catname.cast(pa.string()),                                      # category name (an id-candidate column the importer keeps as a property)
    })
    csvp = OUT / f"{name}.csv"; pqp = OUT / f"{name}.parquet"
    pacsv.write_csv(pts, csvp)
    pq.write_table(pts.drop(["name"]), pqp, compression="zstd")
    man[name] = {"source": src, "flights": int(tb.num_rows), "points": int(pts.num_rows), "csv_bytes": csvp.stat().st_size,
                 "parquet_bytes": pqp.stat().st_size, "t0": float(pts['timestamp'][0].as_py()),
                 "tmin": float(pc.min(pts['timestamp']).as_py()), "tmax": float(pc.max(pts['timestamp']).as_py())}
    print(name, man[name], round(time.time() - t0, 1), "s", flush=True)
mp = OUT / "manifest.json"
old = json.loads(mp.read_text()) if mp.exists() else {}
old.update(man); mp.write_text(json.dumps(old, indent=1))
