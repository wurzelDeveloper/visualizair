"""Cut a small render Arrow file (about 100k vertices) for the plugin-claim probe (no GPU lock needed at this size)."""
import sys, numpy as np, pyarrow as pa, pyarrow.ipc as ipc
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
src = HERE.parent / "data/out/real/render/real_r1M_L2_subset.arrow"
cap = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
tb = ipc.open_file(src).read_all()
k = int(np.searchsorted(np.cumsum(tb["n_vertices"].to_numpy()), cap)) + 1
tb = tb.slice(0, k).combine_chunks()
out = HERE / "probedata" / f"real_probe_{cap//1000}k.arrow"
with ipc.new_file(out, tb.schema) as w:
    w.write_table(tb)
rb = ipc.open_file(out).read_all()
pos = rb["positions"].combine_chunks()
print(out, rb.num_rows, "flights", int(pos.offsets[-1].as_py()) - int(pos.offsets[0].as_py()), "vertices; first offset", pos.offsets[0].as_py(), "values len", len(pos.values))
