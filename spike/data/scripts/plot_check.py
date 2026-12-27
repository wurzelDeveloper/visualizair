import sys, duckdb, numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
src, meta, out = sys.argv[1], sys.argv[2], sys.argv[3]
key = sys.argv[4] if len(sys.argv) > 4 else "fkey"
con = duckdb.connect()
df = con.execute(f"select {key} as k, t, lat, lon, alt_ft, gs_kt, vrate_fpm, track_deg from read_parquet('{src}') order by k, t").fetchnumpy()
print("rows", len(df["k"]))
fig, ax = plt.subplots(2, 3, figsize=(24, 15))
H, xe, ye = np.histogram2d(df["lon"], df["lat"], bins=[1400, 1200], range=[[5.5, 15.5], [47, 55.5]])
ax[0,0].imshow(np.log1p(H.T), origin="lower", extent=[5.5, 15.5, 47, 55.5], aspect=1.6, cmap="magma"); ax[0,0].set_title("log density, whole box")
def zoom(a, lon, lat, w, title):
    m = (abs(df["lon"]-lon) < w*1.6) & (abs(df["lat"]-lat) < w)
    k = df["k"][m]; brk = np.nonzero(np.diff(k) != 0)[0] + 1
    lo = np.split(df["lon"][m], brk); la = np.split(df["lat"][m], brk)
    for x, y in list(zip(lo, la))[:1500]:
        # break lines where the flight leaves the window
        a.plot(x, y, lw=0.3, color="k", alpha=0.25)
    a.set_xlim(lon-w*1.6, lon+w*1.6); a.set_ylim(lat-w, lat+w); a.set_title(title); a.set_aspect(1.6)
zoom(ax[0,1], 8.57, 50.03, 0.6, "Frankfurt +-0.6 deg")
zoom(ax[0,2], 11.79, 48.35, 0.35, "Munich +-0.35 deg")
ks = np.unique(df["k"]); rng = np.random.default_rng(1); pick = rng.choice(ks, 40, replace=False)
for k in pick:
    m = df["k"] == k
    ax[1,0].plot(df["t"][m]-df["t"][m][0], df["alt_ft"][m], lw=0.7)
    ax[1,1].plot(df["t"][m]-df["t"][m][0], df["gs_kt"][m], lw=0.7)
ax[1,0].set_title("altitude ft vs s since first point (40 flights)"); ax[1,1].set_title("ground speed kt")
ax[1,2].hist(df["t"]/3600, bins=96); ax[1,2].set_title("points per 15 min (UTC h)")
plt.tight_layout(); plt.savefig(out, dpi=70)
