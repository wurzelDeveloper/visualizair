"""Moving and removing files where other programs may look at them.

Windows refuses both while anybody has a file open: a virus scanner for a moment after it was written, a query for as long
as it reads. Linux and macOS do not mind, so there everything happens at once.
"""

from __future__ import annotations

import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

#: How long a file may be busy. A scanner needs less than a second, a query on a large recording some.
PATIENCE_S = 5.0


def patiently(work: Callable[[], T], seconds: float | None = None) -> T:
    """Does ``work`` again as long as Windows says that a file is in use. Raises its ``PermissionError`` in the end.

    A real lack of rights looks the same there and takes the whole time.
    """
    deadline = time.monotonic() + (PATIENCE_S if seconds is None else seconds)
    pause = 0.02
    while True:
        try:
            return work()
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() >= deadline:
                raise
        time.sleep(pause)
        pause = min(2 * pause, 0.5)


def rename(path: Path, target: Path) -> Path:
    """Fails if ``target`` exists; use ``replace`` for a file that may."""
    return patiently(lambda: path.rename(target))


def replace(file: Path, target: Path) -> Path:
    return patiently(lambda: file.replace(target))


def unlink(file: Path) -> None:
    """Does nothing if it does not exist."""
    patiently(lambda: file.unlink(missing_ok=True))


def remove_folder(folder: Path) -> bool:
    """Never raises. False if something of it is left."""
    try:
        patiently(lambda: shutil.rmtree(folder))
    except FileNotFoundError:
        pass
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
    return not folder.exists()
