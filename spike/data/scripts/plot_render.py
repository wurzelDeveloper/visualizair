"""Plot a render-ready Arrow file exactly as a consumer would read it (sanity check)."""
import sys, numpy as np, pyarrow as pa
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
f, out = sys.argv[1], sys.argv[2]
b = pa.ipc.open_file(pa.memory_map(f)).get_batch(0)
pos = b.column("positions"); o = pos.offsets.to_numpy()
xyz = pos.values.values.to_numpy().reshape(-1, 3); t = b.column("timestamps").values.to_numpy()
cat = b.column("category").to_numpy()
fig, ax = plt.subplots(2, 3, figsize=(24, 15))
H, _, _ = np.histogram2d(xyz[:, 0], xyz[:, 1], bins=[1400, 1200], range=[[5.5, 15.5], [47, 55.5]])
ax[0,0].imshow(np.log1p(H.T), origin="lower", extent=[5.5, 15.5, 47, 55.5], aspect=1.6, cmap="magma")
ax[0,0].set_title(f"{f.split('/')[-1]}: log vertex density, {b.num_rows} flights, {len(xyz)} vertices")
def zoom(a, lon, lat, w, title, maxf=4000):
    x0, x1, y0, y1 = lon - w*1.6, lon + w*1.6, lat - w, lat + w
    inside = (xyz[:,0] > x0) & (xyz[:,0] < x1) & (xyz[:,1] > y0) & (xyz[:,1] < y1)
    seg_ok = inside[:-1] | inside[1:]
    seg_ok[o[1:-1] - 1] = False           # no segment across flights
    idx = np.flatnonzero(seg_ok)
    segs = np.stack([xyz[idx, :2], xyz[idx + 1, :2]], axis=1)
    a.add_collection(LineCollection(segs, linewidths=0.3, colors="k", alpha=0.15))
    a.set_xlim(x0, x1); a.set_ylim(y0, y1); a.set_aspect(1.6); a.set_title(f"{title}: {len(idx)} segments")
zoom(ax[0,1], 8.57, 50.03, 0.6, "Frankfurt +-0.6 deg lat")
zoom(ax[0,2], 11.79, 48.35, 0.35, "Munich +-0.35 deg lat")
zoom(ax[1,0], 10.5, 51.25, 4.25, "whole box as lines")
rng = np.random.default_rng(3)
for i in rng.choice(b.num_rows, 60, replace=False):
    s = slice(o[i], o[i+1]); ax[1,1].plot(t[s] - t[s][0], xyz[s, 2], lw=0.6)
ax[1,1].set_title("altitude m vs s since first vertex (60 flights)")
ax[1,2].hist(np.diff(o), bins=80); ax[1,2].set_yscale("log"); ax[1,2].set_title("vertices per flight; categories " + str(dict(zip(*np.unique(cat, return_counts=True)))))
plt.tight_layout(); plt.savefig(out, dpi=70)
