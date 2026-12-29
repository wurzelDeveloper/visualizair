"""Lets a test decide how long an export takes and how it ends, by files in the folder VISUALIZAIR_TEST_EXPORTS."""

import errno
import os
import time
from pathlib import Path

import visualizair as vz
from visualizair import exports

plugin = vz.Plugin(id="slowexport", api=1, title="Slow export")
folder = Path(os.environ["VISUALIZAIR_TEST_EXPORTS"])
real = exports.export


def export(*arguments, progress, cancel, **options):
    if (folder / "full").exists():
        raise OSError(errno.ENOSPC, "No space left on device")
    progress(0.5, "Writing the positions")
    while (folder / "hold").exists():
        cancel.check()
        time.sleep(0.05)
    return real(*arguments, progress=progress, cancel=cancel, **options)


exports.export = export
