"""Folders that appear in one step, when everything in them is complete: datasets and exports."""

from __future__ import annotations

import glob
import secrets
import sys
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from itertools import count
from pathlib import Path

from . import patient

#: The folder that is about to be replaced, in the work folder.
_OLD = "replaced"
_IN_USE = "Perhaps another program has a file in it open, or a terminal is in it."


class NotPublished(OSError):
    """The finished folder could not take its place. The message names where it is, and nothing was deleted."""

    #: Whether that is still in the work folder.
    in_work = False


@contextmanager
def working_folder(target: Path, what: str) -> Iterator[Path]:
    """A hidden folder next to the target, so that the finished one can be renamed into place. Removed again, unless
    something in it is needed.

    ``what`` is "import" or "export". The caller has just made sure that a folder at ``target`` may be replaced.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob(f".{glob.escape(target.name)}.{what}-*"):
        text = (
            f"{old} belongs to an {what} that is still running or was killed. In the second case, delete it."
        )
        if _holds_the_old(old, target):
            text += f" But first move the folder {_OLD!r} in it back to {target}, which it was before."
        warnings.warn(text, stacklevel=3)
    _check_that_it_moves(target)
    work = target.parent / f".{target.name}.{what}-{secrets.token_hex(4)}"
    needed = False
    try:  # already around mkdir, because Ctrl+C can come right after it
        # Windows would keep others out of the finished folder for ever, because it takes its rights along when it moves.
        work.mkdir(mode=0o777 if sys.platform == "win32" else 0o700)
        yield work
    except NotPublished as error:
        needed = error.in_work
        raise
    finally:
        if not (needed or _holds_the_old(work, target)) and not patient.remove_folder(work):
            warnings.warn(
                f"{work} could not be deleted, because another program uses it. Nobody needs it any more.",
                stacklevel=3,
            )


def publish(finished: Path, target: Path, work: Path, replace: bool) -> None:
    """Swap the finished folder in. The old one is moved out of the way first and deleted with the work folder.

    The caller has just made sure that a folder at ``target`` may be replaced. Raises ``NotPublished`` if one of them cannot
    be moved. Then the old one is where it was, if that is possible, and the finished one beside it.
    """
    old, replace = work / _OLD, replace and target.exists()
    try:
        if replace:
            patient.rename(target, old)
        patient.rename(finished, target)  # fails if a folder with content has appeared there
    except BaseException as error:  # also Ctrl+C
        lies = _moved(old, target) if _holds_the_old(work, target) else target
        if lies == target and not isinstance(error, OSError):
            raise
        text = (
            f"{target} could not be replaced" if replace else f"The finished folder could not become {target}"
        )
        text += f" ({_reason(error)}). {_IN_USE}"
        if finished.exists():
            place = _moved(finished, _free(target, "new"))
            text += (
                f" The new one is complete and is now {place}. Rename it when the other program is closed."
            )
        if lies != target:
            text += f" The old one is now {_moved(lies, _free(target, 'old'))}."
        failure = NotPublished(text)
        failure.in_work = finished.exists() or old.exists()
        raise failure from error


def holds_one_of(folder: Path, paths: Iterable[Path]) -> bool:
    """Whether one of the paths is the folder or lies in it, whatever links and capitals are in their names."""
    resolved = [path.resolve() for path in paths]
    above = {place for path in resolved for place in (path, *path.parents)}
    # macOS finds "Day" under "day" too, but neither ``resolve`` nor the comparison of paths knows that there.
    return folder.resolve() in above or (
        sys.platform != "win32" and any(_is_same(place, folder) for place in above)
    )


def _is_same(one: Path, other: Path) -> bool:
    try:
        return one.samefile(other)
    except OSError:  # one of them does not exist
        return False


def _check_that_it_moves(target: Path) -> None:
    """Windows moves no folder that is in use. Better to hear that now than after hours of work."""
    if sys.platform != "win32" or not target.exists():
        return
    aside = _free(target, "old")
    try:
        patient.rename(target, aside)
    except OSError as error:
        raise OSError(
            f"{target} cannot be replaced now ({_reason(error)}). {_IN_USE} Close it first."
        ) from error
    finally:  # also after Ctrl+C
        if aside.exists() and not target.exists() and _moved(aside, target) != target:
            raise NotPublished(f"{target} is now {aside}, because another program uses it. Rename it back.")


def _holds_the_old(work: Path, target: Path) -> bool:
    return (work / _OLD).exists() and not target.exists()


def _moved(folder: Path, place: Path) -> Path:
    """Where the folder is afterwards: at the new place, or still at the old one."""
    try:
        return patient.rename(folder, place)
    except OSError:
        return folder


def _free(target: Path, what: str) -> Path:
    """Beside the target, with a name that everybody sees and that nothing has yet."""
    names = (f"{target.name}-{what}" + (f"-{number}" if number > 1 else "") for number in count(1))
    return next(place for name in names if not (place := target.with_name(name)).exists())


def _reason(error: BaseException) -> str:
    return getattr(error, "strerror", None) or str(error) or type(error).__name__
