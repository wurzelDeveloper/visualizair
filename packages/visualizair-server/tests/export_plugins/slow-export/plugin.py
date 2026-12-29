"""No plugin at all: it takes the place of the function of the engine that writes the files, so that a test can decide
how long an export takes and how it ends. The words of the filter say what shall happen."""

import errno
import time
from pathlib import Path

import visualizair as vz
from visualizair import exports

plugin = vz.Plugin(id="slow-export", api=1, title="Slow export")
real = exports.export


def export(dataset, out, *, filters=(), progress=None, cancel=None, **choice):
    how, _, detail = filters[0].partition(":") if filters else ("", "", "")
    if how == "full disk":
        out.mkdir(parents=True)
        (out / "points.csv").write_text("half")
        raise OSError(errno.ENOSPC, "No space left on device", str(out / "points.csv"))
    if how == "mistake":
        raise ValueError(detail)
    if how == "wait":  # until the file is there
        out.mkdir(parents=True)
        (out / "points.csv").write_text("half")
        progress(0.25, "Writing the positions")
        while not Path(detail).exists():
            cancel.check()
            time.sleep(0.02)
        (out / "points.csv").unlink()
        out.rmdir()
    if how == "pack slowly":  # half a second for each of 12 MB
        out.mkdir(parents=True)
        (out / "points.csv").write_bytes(bytes(12 << 20))
        check = cancel.check
        cancel.check = lambda: time.sleep(0.5) or check()
        return None
    if how == "stubborn":
        out.mkdir(parents=True)
        (out / "points.csv").write_text("half")
        progress(0.25, "Not listening")
        while True:
            try:
                time.sleep(0.1)
            except BaseException:
                pass
    return real(dataset, out, filters=filters, progress=progress, cancel=cancel, **choice)


exports.export = export
