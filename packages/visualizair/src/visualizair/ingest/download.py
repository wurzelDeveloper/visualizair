"""Download a recording from a source of a plugin, and import it.

    fetched = fetch_files("example-days", "my-day", {"date": "2026-12-29"})    # the network, no recording yet
    dataset = import_fetched(fetched, "my-day")                                # the import, no network

``download`` does both. They are apart because a server lets others import while a download waits for the network.

The files wait in a hidden folder beside the recording, ``.my-day.download-<digest>``. The digest stands for source,
options and area: the same choices continue there after a break, and other ones never get mixed up with them.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
import traceback
import warnings
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import keys, patient, shell
from ..dataset import Dataset
from ..plugins.errors import PluginError
from ..plugins.load import trajectory_sources
from ..publish import NotPublished
from ..sources.base import Area, Licence, ReaderError
from ..sources.download import (
    Download,
    DownloadContext,
    DownloadError,
    Estimate,
    MissingKey,
    TermsNotAccepted,
    TrajectorySource,
    chosen,
    estimate_of,
)
from ..style.colors import suggest
from .inputs import PathLike, make_options
from .kept import write_options
from .run import OpenQuestions, Origin, Progress, check_target, import_from

if os.name == "nt":
    import msvcrt

    def _lock(file: int) -> None:
        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _lock(file: int) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


#: Shows the user an address to sign in at, and a sentence about it. (None, "") when that is over.
SignIn = Callable[[str | None, str], None]

#: The package with the usual sources, for those who have none yet.
PACKAGE = "visualizair-downloads"
#: Not the name alone behind "pip install": the package is not on PyPI, where somebody else could take the name.
NO_SOURCES = (
    f"There is no source to download from. Sources come with plugins, for example with the package {PACKAGE}. To install"
    f" it, type this in the folder of visualizAIR: pip install ./packages/{PACKAGE}"
)
#: So long the files of a download that did not end well are kept.
KEEP_DAYS = 7
#: Share of the progress. An import is quick compared to a download.
FETCHING = 0.8
#: Shows that somebody works in the folder, and that the folder is one of ours.
_IN_USE = "in-use.lock"
_WORKING = re.compile(r"\.(.+)\.download-[0-9a-f]{12}")
#: In the message of an error after which the files wait for the next try.
CONTINUES = "the same download continues with it"


@dataclass(frozen=True)
class Fetched:
    """Files that are downloaded and not imported yet. ``answer`` and ``of`` carry them to another process as JSON."""

    folder: Path
    files: tuple[Path, ...]
    #: For the import, JSON.
    options: dict[str, Any]
    #: ``download`` of the manifest: source, title, url, plugin, options, area, time, notes.
    facts: dict[str, Any]
    licence: Licence

    def answer(self) -> dict[str, Any]:
        return {
            "folder": str(self.folder),
            "files": [str(file) for file in self.files],
            "options": self.options,
            "facts": self.facts,
            "licence": vars(self.licence),
        }

    @classmethod
    def of(cls, answer: Mapping[str, Any]) -> Fetched:
        return cls(
            Path(answer["folder"]),
            tuple(map(Path, answer["files"])),
            answer["options"],
            answer["facts"],
            Licence(**answer["licence"]),
        )


def download(
    source: str,
    out: PathLike,
    *,
    area: Any = None,
    overwrite: bool = False,
    keep: bool = False,
    accept_terms: bool = False,
    progress: Progress | None = None,
    **options: Any,
) -> Dataset:
    """Download a recording from a source, import it into the new folder ``out`` and open it.

    ``visualizair download`` lists the sources, which come with plugins, and ``visualizair download SOURCE --help`` their
    ``options``. ``area`` is (west, south, east, north) in degrees. Some sources have terms, which you accept with
    ``accept_terms=True`` after reading them, and some need a key of yours: set it with ``visualizair keys set``, not here.

    After a break the same call continues. ``keep`` keeps the downloaded files beside the recording, in ``<out>-download``,
    with a file from which ``import_tracks`` learns how to import them again.
    """
    report = progress or (lambda fraction, text: None)
    fetched = fetch_files(
        source,
        out,
        options,
        area=area,
        overwrite=overwrite,
        accept_terms=accept_terms,
        progress=lambda fraction, text: report(FETCHING * fraction, text),
        sign_in=_print_sign_in,
    )
    return import_fetched(
        fetched,
        out,
        overwrite=overwrite,
        keep=keep,
        progress=lambda fraction, text: report(FETCHING + (1 - FETCHING) * fraction, text),
    )


def _print_sign_in(url: str | None, text: str) -> None:
    if url:
        print(f"{text}\n{url}", flush=True)


def find_source(id: str) -> TrajectorySource:
    known = trajectory_sources()
    if id in known:
        return known[id]
    if not known:
        raise DownloadError(NO_SOURCES)
    names = list(known)
    # Without a similar name, ``suggest`` itself lists all of them.
    guess = suggest(id, names) if "did you mean" in suggest(id, names) else "."
    raise DownloadError(f'There is no source "{id}"{guess} Available: {", ".join(sorted(names))}')


def estimate(source: str, options: Mapping[str, Any] | None = None, area: Any = None) -> Estimate:
    """What the download would cost. Without the network and without keys. ``DownloadError`` names a wrong ``field``."""
    return estimate_of(find_source(source), options or {}, area)


def fetch_files(
    source: str,
    out: PathLike,
    options: Mapping[str, Any] | None = None,
    *,
    area: Any = None,
    overwrite: bool = False,
    accept_terms: bool = False,
    progress: Progress | None = None,
    sign_in: SignIn | None = None,
) -> Fetched:
    """The first half: everything that needs the network. All that can be checked is checked before it is used.

    Some sources ask the user to sign in in the browser. ``sign_in`` gets the address, which belongs to the user and
    nowhere else, and None as soon as it is of no use any more. Without ``sign_in`` such a download stops.

    Raises ``DownloadError``; ``MissingKey`` and ``TermsNotAccepted`` are kinds of it.
    """
    offered = find_source(source)
    chosen_options, box = chosen(offered, options or {}, area)
    if offered.terms and not accept_terms:
        raise TermsNotAccepted(
            f"{offered.title} has terms that you have to accept first (accept_terms=True, or --accept-terms):\n"
            f"{offered.terms}",
            offered.terms,
        )
    check_keys(offered)
    guess = estimate_of(offered, options or {}, box)
    target = Path(out).expanduser().resolve()
    choices = chosen_options.model_dump(mode="json", by_alias=True)
    folder = working_folder(target, offered.id, choices, box)
    check_target(target, [folder], overwrite)
    if guess.size is not None:
        _check_disk(folder, guess.size - _size(folder))
    clean_downloads(target.parent)
    context = DownloadContext(
        folder,
        box,
        progress=progress,
        variables=[key.variable for key in offered.keys],
        need=lambda size: _check_disk(folder, size),
        sign_in=sign_in and _outside_of_the_mask(sign_in),
        hosts=offered.hosts,
    )
    with alone(folder):
        found = _fetched_by(offered, context, chosen_options)
        facts = {
            "source": offered.id,
            "title": offered.title,
            "url": offered.url,
            "plugin": _plugin_of(offered.id),
            "options": choices,
            "area": box and box.model_dump(),
            "time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "notes": [str(note) for note in found.notes],
        }
        return Fetched(
            folder,
            _checked_files(offered, found, context.folder),
            keys.mask_all(_import_options(offered, found, box)),
            keys.mask_all(facts),
            offered.licence,
        )


def import_fetched(
    fetched: Fetched,
    out: PathLike,
    *,
    overwrite: bool = False,
    keep: bool = False,
    progress: Progress | None = None,
    finishing: Callable[[], None] = lambda: None,
) -> Dataset:
    """The second half: a recording from the files, with the note where they are from. Then the files go, unless ``keep``.

    ``finishing`` as in ``import_from``.
    """
    target = Path(out).expanduser().resolve()
    kept = kept_folder(target) if keep else None

    def path_of(file: Path) -> str:
        """What is deleted afterwards has no place any more, only a name."""
        if not file.is_relative_to(fetched.folder):
            return str(file)
        inside = file.relative_to(fetched.folder)
        return str(kept / inside) if kept else inside.as_posix()

    origin = Origin(fetched.facts, fetched.facts["title"], fetched.licence, path_of)
    try:
        with alone(fetched.folder):
            dataset = import_from(
                fetched.files,
                target,
                make_options(fetched.options),
                overwrite=overwrite,
                progress=progress,
                origin=origin,
                finishing=finishing,
            )
    except OpenQuestions as error:
        _write_options(fetched)  # the command below shall not ask for what is known already
        texts = " ".join(question.text for question in error.questions)
        command = shell.join(["visualizair", "import", str(fetched.folder), "--out", str(target)])
        problem = f"The import of what was downloaded needs answers first. {texts} Give them with: {command}"
    except NotPublished:  # its message says where the finished recording is
        raise
    except (ReaderError, OSError) as error:
        problem = f"{error} {_continues(fetched.folder)}"
    else:
        if kept:
            _write_options(fetched)
            patient.unlink(fetched.folder / _IN_USE)
            patient.rename(fetched.folder, kept)
        else:
            patient.remove_folder(fetched.folder)
        return dataset
    raise DownloadError(keys.mask(problem))


def _write_options(fetched: Fetched) -> None:
    """Beside the files, so that they can be imported again in the same way. Without it that is only harder."""
    try:
        write_options(fetched.folder, fetched.files, fetched.options, fetched.facts, fetched.licence)
    except OSError as error:
        warnings.warn(
            f"The options of the import could not be written beside the downloaded files ({error.strerror or error})."
            " If you import them again, state units and other options yourself.",
            stacklevel=3,
        )


def check_keys(source: TrajectorySource) -> None:
    """``MissingKey`` if one is not set, with what to do."""
    missing = [key for key in source.keys if keys.where(key.variable) is None]
    if not missing:
        return
    names = " and ".join(f"{key.title} ({key.variable})" for key in missing)
    where = f" You get it at {source.keys_url}." if source.keys_url else ""
    raise MissingKey(
        f"{source.title} needs your own key, and this is not set: {names}.{where}"
        f" Then save it with: visualizair keys set {source.id}",
        [key.variable for key in missing],
    )


# --- The folder of a download -----------------------------------------------------------------------------------


def working_folder(target: Path, source: str, options: Mapping[str, Any], area: Area | None) -> Path:
    """Hidden, beside the recording, and the same for the same choices."""
    request = [source, options, area and area.model_dump()]
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:12]
    return target.with_name(f".{target.name}.download-{digest}")


@contextmanager
def alone(folder: Path) -> Iterator[None]:
    """Make the folder and keep other downloads out of it. Afterwards it goes if nothing is in it.

    The system itself takes a lock away from a program that was killed.
    """
    folder.mkdir(parents=True, exist_ok=True)
    try:
        opened = _locked(folder)
    except _Link as link:
        raise DownloadError(
            f"{link} is a link to another place, and visualizAIR has not made it. Delete it and try again."
        ) from None
    if opened is None:
        raise DownloadError(
            f"The same download is running already, in {folder}. Wait until it is finished, or choose another name for"
            " the recording."
        )
    try:
        os.utime(folder)  # it is in use, so it is not old
        yield
    finally:
        opened.close()
        with suppress(OSError):  # what stays does no harm
            if [file.name for file in folder.iterdir()] == [_IN_USE]:
                patient.remove_folder(folder)


class _Link(Exception):
    """Something of the folder of a download is a link. Its name can be foreseen, so somebody else may have planted it."""


def _locked(folder: Path) -> Any:
    """The open file that holds the lock, None if somebody else has it. ``_Link`` if it leads somewhere else."""
    file = folder / _IN_USE
    if link := next((place for place in (folder, file) if place.is_symlink()), None):
        raise _Link(link)
    try:
        # "a" empties nothing, should there be a link since a moment ago.
        opened = open(file, "ab", opener=_no_link)
    except OSError:
        if file.is_symlink():
            raise _Link(file) from None
        raise
    try:
        _lock(opened.fileno())
    except (BlockingIOError, PermissionError):
        opened.close()
        return None
    except OSError:  # some network disks know no locks
        pass
    return opened


def _no_link(file: str, flags: int) -> int:
    return os.open(file, flags | getattr(os, "O_NOFOLLOW", 0), 0o666)


def clean_downloads(folder: Path, days: float = KEEP_DAYS) -> list[Path]:
    """Delete what downloads that did not end well have left in ``folder``, if nobody has continued them for so long."""
    try:
        places = [place for place in folder.iterdir() if _WORKING.fullmatch(place.name)]
    except OSError:
        return []
    removed = []
    for old in places:
        with suppress(OSError, _Link):  # one that makes trouble must not keep the others
            if not (old / _IN_USE).is_file() or time.time() - _last_change(old) < days * 86_400:
                continue
            if (opened := _locked(old)) is None:
                continue
            opened.close()  # Windows deletes nothing that is open
            if patient.remove_folder(old):
                removed.append(old)
    return removed


def _last_change(folder: Path) -> float:
    """Of the links themselves, because what they lead to may be gone or belong to somebody else."""
    return max(place.lstat().st_mtime for place in (folder, *folder.rglob("*")))


def _size(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file()) if folder.is_dir() else 0


def _check_disk(folder: Path, needed: int) -> None:
    there = folder
    while not there.exists():
        there = there.parent
    free = shutil.disk_usage(there).free
    if needed > free:
        raise DownloadError(
            f"The download needs {_megabytes(needed)} more, but the disk with {folder.parent} has only"
            f" {_megabytes(free)} free. Make room, or choose a folder on another disk."
        )


def _megabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:,.0f} MB"


def kept_folder(target: Path) -> Path:
    """Where the files of a download go with ``keep``: a name beside the recording that nothing has yet."""
    folder = target.with_name(f"{target.name}-download")
    number, found = 1, folder
    while found.exists():
        number += 1
        found = folder.with_name(f"{folder.name}-{number}")
    return found


# --- What a source does ------------------------------------------------------------------------------------------


def _fetched_by(source: TrajectorySource, context: DownloadContext, options: Any) -> Download:
    """Runs the code of the source. No error with a key in it gets out, neither in the message nor in the traceback, and
    nothing that it prints: a notebook keeps both."""
    try:
        with keys.masked_output():
            found = source.fetch(context, options)
    except (ReaderError, OSError) as error:
        hint = _hint(context.folder) if getattr(error, "continues", True) else ""
        text = f"{keys.mask(str(error))}{hint}"
        if isinstance(error, MissingKey):
            problem: DownloadError = MissingKey(text, error.variables)
        else:
            problem = DownloadError(text, getattr(error, "field", None))
    except (Exception, SystemExit) as error:
        detail = "".join(traceback.format_exception(error))
        # The end of the program is not for a source to decide, so that one is always an error like others.
        if (clean := keys.mask(detail)) == detail and isinstance(error, Exception):
            raise
        what = f"{type(error).__name__}: {keys.mask(str(error))}"
        if isinstance(error, SystemExit):
            what = f"it ended the program with sys.exit({keys.mask(repr(error.code))}) instead of raising an error"
        problem = DownloadError(f"The source {source.id} has failed ({what}).{_hint(context.folder)}")
        problem.detail = clean
    else:
        if isinstance(found, Download):
            return found
        raise PluginError(
            f"fetch of the source {source.id} must return a vz.Download, not {type(found).__name__}"
        )
    finally:
        context.sign_in(None)
    # Out here nothing leads from the new error to the old one, whose message can hold a key.
    raise problem


def _hint(folder: Path) -> str:
    has_files = any(file.name != _IN_USE for file in folder.iterdir()) if folder.is_dir() else False
    return f" {_continues(folder)}" if has_files else ""


def _continues(folder: Path) -> str:
    """With the name of the recording, because a proposed one can be another one by the time of the next try."""
    name = _WORKING.fullmatch(folder.name)
    under = f", if the recording gets the same name again: {name[1]}" if name else ""
    return f"What was downloaded is kept for {KEEP_DAYS} days, and {CONTINUES}{under}"


def _outside_of_the_mask(sign_in: SignIn) -> SignIn:
    """The address of a sign-in is masked wherever it is printed, except here, where the user has to see it."""
    out, err = sys.stdout, sys.stderr

    def shown(url: str | None, text: str) -> None:
        with redirect_stdout(out), redirect_stderr(err):
            sign_in(url, text)

    return shown


def _checked_files(source: TrajectorySource, found: Download, folder: Path) -> tuple[Path, ...]:
    given = [found.files] if isinstance(found.files, (str, Path)) else found.files
    files = tuple((folder / file).absolute() for file in given)
    if not files:
        raise PluginError(f"The source {source.id} has returned no files and has not said why")
    for file in files:
        if keys.mask(str(file)) != str(file):
            raise PluginError(f"The source {source.id} has a key in the name of a file, which would show it")
        if not file.exists():
            raise PluginError(f"The source {source.id} has returned {file}, which does not exist")
    return files


def _import_options(source: TrajectorySource, found: Download, area: Area | None) -> dict[str, Any]:
    """Checked now, because they are a matter of the source and not of the user. The area is the user's in any case."""
    given = dict(found.options) | ({"area": area} if area else {})
    try:
        return make_options(given).model_dump(mode="json", exclude_unset=True)
    except ReaderError as error:
        raise PluginError(
            f"The source {source.id} has given options that the import does not take. {error}"
        ) from None


def _plugin_of(source: str) -> str:
    from ..plugins.load import current

    return next((plugin.id for plugin in current().plugins if source in plugin.trajectory_sources), "")
