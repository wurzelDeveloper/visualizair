"""Folders that appear in one step, when everything in them is complete: datasets and exports."""

from __future__ import annotations

import glob
import secrets
import shutil
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def working_folder(target: Path, what: str) -> Iterator[Path]:
    """A hidden folder next to the target, so that the finished one can be renamed into place. Always removed again.

    ``what`` is "import" or "export".
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob(f".{glob.escape(target.name)}.{what}-*"):
        warnings.warn(
            f"{old} belongs to an {what} that is still running or was killed. In the second case, delete it.",
            stacklevel=3,
        )
    work = target.parent / f".{target.name}.{what}-{secrets.token_hex(4)}"
    try:  # already around mkdir, because Ctrl+C can come right after it
        work.mkdir(mode=0o700)
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


def publish(finished: Path, target: Path, work: Path, replace: bool) -> None:
    """Swap the finished folder in. The old one is moved out of the way first and deleted with the work folder.

    The caller has just made sure that a folder at ``target`` may be replaced.
    """
    old = work / "replaced"
    try:
        if replace and target.exists():
            target.rename(old)
        finished.rename(target)  # fails if a folder with content has appeared there
    except BaseException:  # also Ctrl+C
        if old.exists() and not target.exists():
            old.rename(target)
        raise
