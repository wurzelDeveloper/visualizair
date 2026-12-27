"""Parse readsb trace_full files out of an adsb.lol globe_history tar (split parts,
possibly partial) and keep the points inside the Germany box.

Usage: parse_traces.py OUTDIR  FILE:GLOBAL_OFFSET [FILE:GLOBAL_OFFSET ...]

The tar is treated as a virtual byte stream; each downloaded piece covers
[GLOBAL_OFFSET, GLOBAL_OFFSET + size). Adjacent pieces are merged. Inside a run we
find the first valid ustar header (512-byte aligned, checksum verified) and hop
header to header. Members that are not completely inside a run are skipped and
counted.

Untrusted input: only bytes are read; nothing is extracted to disk or executed.
"""
import os, sys, time, zlib, json
from multiprocessing import Pool
import numpy as np
import orjson
import pyarrow as pa, pyarrow.parquet as pq

LON0, LON1, LAT0, LAT1 = 5.5, 15.5, 47.0, 55.5

def build_runs(pieces):
    pieces = sorted(pieces, key=lambda p: p[1])
    runs = []
    for path, off in pieces:
        size = os.path.getsize(path)
        if runs and runs[-1]["end"] == off:
            runs[-1]["parts"].append((path, off, size)); runs[-1]["end"] = off + size
        else:
            runs.append({"start": off, "end": off + size, "parts": [(path, off, size)]})
    return runs

class VFile:
    def __init__(self, run):
        self.run = run
        self.fds = [(os.open(p, os.O_RDONLY), off, size) for p, off, size in run["parts"]]
    def pread(self, off, n):
        out = []
        for fd, poff, size in self.fds:
            if off >= poff + size or off + n <= poff:
                continue
            lo = max(off, poff); hi = min(off + n, poff + size)
            out.append(os.pread(fd, hi - lo, lo - poff))
        b = b"".join(out)
        return b
    def close(self):
        for fd, _, _ in self.fds: os.close(fd)

def valid_header(h):
    if len(h) < 512 or h[257:262] != b"ustar":
        return False
    try:
        chk = int(h[148:156].rstrip(b"\0 ").decode() or "0", 8)
    except ValueError:
        return False
    s = sum(h[:148]) + 8 * 32 + sum(h[156:512])
    return s == chk

def index_run(run):
    vf = VFile(run)
    off = run["start"]
    # align to 512 relative to the global stream
    off = (off + 511) // 512 * 512
    scanned = 0
    # find the first valid header
    while off + 512 <= run["end"]:
        h = vf.pread(off, 512)
        if valid_header(h):
            break
        off += 512; scanned += 512
    members = []; cut = 0; other = 0
    while off + 512 <= run["end"]:
        h = vf.pread(off, 512)
        if h == b"\0" * 512:
            break
        if not valid_header(h):
            raise RuntimeError(f"lost tar sync at {off}")
        name = (h[345:500].rstrip(b"\0") + h[:100].rstrip(b"\0")).decode("utf-8", "replace")
        size = int(h[124:136].rstrip(b"\0 ").decode() or "0", 8)
        typ = h[156:157]
        data_off = off + 512
        nxt = data_off + (size + 511) // 512 * 512
        if typ in (b"0", b"\0") and "/traces/" in name and name.endswith(".json"):
            if data_off + size <= run["end"]:
                members.append((name, data_off, size))
            else:
                cut += 1
        elif typ in (b"0", b"\0"):
            other += 1
        off = nxt
    vf.close()
    return members, scanned, cut, other

_vf = None; _outdir = None
def _init(run, outdir):
    global _vf, _outdir
    _vf = VFile(run); _outdir = outdir

def work(args):
    chunk_id, members = args
    T=[]; LA=[]; LO=[]; AB=[]; GS=[]; TR=[]; FL=[]; VR=[]; AG=[]; GR=[]
    IC=[]; CS=[]; SRC=[]
    meta = []
    n_files = 0; n_pts_world = 0; n_bad = 0
    base_ts = set()
    for name, off, size in members:
        raw = _vf.pread(off, size)
        try:
            try:
                txt = zlib.decompress(raw, 31)
            except zlib.error:
                txt = raw
            d = orjson.loads(txt)
        except Exception:
            n_bad += 1; continue
        n_files += 1
        tr = d.get("trace") or []
        n_pts_world += len(tr)
        base = d.get("timestamp", 0.0)
        icao = d.get("icao", "")
        cs = None; n_in = 0
        for r in tr:
            a = r[8]
            if a is not None:
                f = a.get("flight")
                if f:
                    cs = f.strip() or cs
            la = r[1]; lo = r[2]
            if la is None or lo is None or la < LAT0 or la > LAT1 or lo < LON0 or lo > LON1:
                continue
            n_in += 1
            T.append(base + r[0]); LA.append(la); LO.append(lo)
            ab = r[3]
            AB.append(-99999.0 if ab == "ground" else (np.nan if ab is None else float(ab)))
            g = r[4]; GS.append(np.nan if g is None else g)
            k = r[5]; TR.append(np.nan if k is None else k)
            FL.append(r[6] or 0)
            v = r[7]; VR.append(np.nan if v is None else v)
            if len(r) > 11:
                ag = r[10]; AG.append(np.nan if ag is None else ag)
                gr = r[11]; GR.append(np.nan if gr is None else gr)
                SRC.append(r[9])
            else:
                AG.append(np.nan); GR.append(np.nan); SRC.append(None)
            IC.append(icao); CS.append(cs)
        if n_in:
            base_ts.add(base)
            meta.append((icao, d.get("r"), d.get("t"), d.get("desc"), d.get("dbFlags"), len(tr), n_in))
    if T:
        ab = np.array(AB, dtype=np.float64)
        ground = ab == -99999.0
        ab[ground] = np.nan
        tbl = pa.table({
            "icao24": pa.array(IC).dictionary_encode(),
            "ts": pa.array(np.array(T, dtype=np.float64)),
            "callsign": pa.array(CS, type=pa.string()),
            "lat": pa.array(np.array(LA, dtype=np.float64)),
            "lon": pa.array(np.array(LO, dtype=np.float64)),
            "alt_baro_ft": pa.array(ab.astype(np.float32), from_pandas=True),
            "on_ground": pa.array(ground),
            "alt_geom_ft": pa.array(np.array(AG, dtype=np.float32), from_pandas=True),
            "gs_kt": pa.array(np.array(GS, dtype=np.float32), from_pandas=True),
            "track_deg": pa.array(np.array(TR, dtype=np.float32), from_pandas=True),
            "vrate_fpm": pa.array(np.array(VR, dtype=np.float32), from_pandas=True),
            "geom_rate_fpm": pa.array(np.array(GR, dtype=np.float32), from_pandas=True),
            "flags": pa.array(np.array(FL, dtype=np.uint8)),
            "src": pa.array(SRC, type=pa.string()).dictionary_encode(),
        })
        pq.write_table(tbl, os.path.join(_outdir, f"part_{chunk_id:05d}.parquet"), compression="zstd")
    return n_files, n_pts_world, len(T), n_bad, meta, sorted(base_ts)

def main():
    outdir = sys.argv[1]
    os.makedirs(outdir, exist_ok=True)
    pieces = []
    for a in sys.argv[2:]:
        p, off = a.rsplit(":", 1); pieces.append((p, int(off)))
    runs = build_runs(pieces)
    stats = {"runs": [], "box": [LON0, LON1, LAT0, LAT1]}
    t0 = time.time()
    tot = dict(files=0, pts_world=0, pts_box=0, bad=0, cut=0)
    metas = []; bases = set(); chunk_id = 0; dirs = {}
    for run in runs:
        ti = time.time()
        members, scanned, cut, other = index_run(run)
        for name, _, _ in members:
            dd = name.split("/traces/")[1].split("/")[0]
            dirs[dd] = dirs.get(dd, 0) + 1
        stats["runs"].append({"start": run["start"], "end": run["end"], "members": len(members),
                              "scanned_bytes_before_first_header": scanned, "cut_members": cut,
                              "non_trace_members": other, "index_s": round(time.time() - ti, 2)})
        tot["cut"] += cut
        print("indexed run", stats["runs"][-1], flush=True)
        CH = 400
        jobs = []
        for i in range(0, len(members), CH):
            jobs.append((chunk_id, members[i:i + CH])); chunk_id += 1
        with Pool(18, initializer=_init, initargs=(run, outdir)) as pool:
            for nf, nw, nb, bad, meta, bs in pool.imap_unordered(work, jobs):
                tot["files"] += nf; tot["pts_world"] += nw; tot["pts_box"] += nb; tot["bad"] += bad
                metas.extend(meta); bases.update(bs)
    stats["totals"] = tot
    stats["trace_dirs_seen"] = len(dirs)
    stats["trace_dirs"] = dirs
    stats["base_timestamps"] = sorted(bases)
    stats["parse_s"] = round(time.time() - t0, 2)
    if metas:
        m = list(zip(*metas))
        pq.write_table(pa.table({"icao24": pa.array(m[0]), "registration": pa.array(m[1], type=pa.string()),
                                 "typecode": pa.array(m[2], type=pa.string()), "desc": pa.array(m[3], type=pa.string()),
                                 "db_flags": pa.array(m[4], type=pa.int32()), "n_trace_world": pa.array(m[5]),
                                 "n_trace_box": pa.array(m[6])}),
                       os.path.join(outdir, "_aircraft.parquet"))
    with open(os.path.join(outdir, "_parse_stats.json"), "w") as f:
        json.dump(stats, f, indent=1)
    print(json.dumps({k: v for k, v in stats.items() if k != "trace_dirs"}, indent=1))

if __name__ == "__main__":
    main()
