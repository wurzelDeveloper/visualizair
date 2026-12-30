"""The datasets that this server shows. Addresses contain only names from here, never paths."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
from collections.abc import Iterable, Sequence
from functools import cached_property
from pathlib import Path
from typing import Any

import visualizair as vz
from visualizair import limits, render
from visualizair.dataset import FLIGHT_COLUMNS, MANIFEST, is_dataset
from visualizair.exports.terms import sources_of
from visualizair.sources.base import ReaderError

from . import __version__
from .models import ChunkInfo, DatasetDetail, DatasetSummary, SourceInfo
from .places import is_elsewhere, is_same, no_folder

#: Threads of DuckDB per dataset. More make a chunk only a little faster, and the browser needs processors too.
QUERY_THREADS = 8
#: Bytes per dataset, and the largest share of what there is. DuckDB keeps files it has read in this memory, so a busy
#: dataset uses all of it.
MEMORY, MEMORY_SHARE = 2_000_000_000, 1 / 4


class Entry:
    """One dataset in one version. If its files change, a new entry takes its place.

    Everything the list of datasets needs is read here, so that a damaged dataset fails now and alone.
    """

    def __init__(self, id: str, path: Path, version: str):
        self.id = id
        self.path = path
        self.version = version
        self._manifest = _complete_manifest(path)
        vz.open(path)
        start, end = (_seconds(moment) for moment in self._manifest["time_range"])
        box = self._manifest["box"]
        self.summary = DatasetSummary(
            id=id,
            title=path.name,
            start=start,
            end=end,
            flights=self._manifest["counts"]["flights"]["total"],
            box=None if None in box.values() else (box["west"], box["south"], box["east"], box["north"]),
            sources=_sources(sources_of(self._manifest)),
        )

    @cached_property
    def dataset(self) -> vz.Dataset:
        dataset = vz.open(self.path)
        dataset.sql(f"SET threads = {min(QUERY_THREADS, limits.processors())}")
        dataset.sql(f"SET memory_limit = '{limits.memory(MEMORY, MEMORY_SHARE)} B'")
        return dataset

    @cached_property
    def detail(self) -> DatasetDetail:
        chunks = [
            ChunkInfo(
                key=chunk.key,
                epoch=chunk.epoch,
                start=chunk.start,
                end=chunk.end,
                first_flight=chunk.first_flight,
                end_flight=chunk.end_flight,
                points=chunk.points,
            )
            for chunk in render.chunks(self.dataset)
        ]
        return DatasetDetail(
            **dict(self.summary),
            version=self.version,
            points=self._manifest["rows"],
            chunks=chunks,
            gaps=render.gaps(self.dataset),
            extra_flight_columns=[
                name for name in self.dataset.flights.columns if name not in FLIGHT_COLUMNS
            ],
            manifest=self._manifest,
        )


class Library:
    def __init__(self, paths: Sequence[str | Path]):
        """``paths`` are datasets or folders that contain datasets."""
        self._roots = [Path(path).expanduser().absolute() for path in paths]
        for root in self._roots:
            if not root.is_dir():
                raise ReaderError(no_folder(root))
        #: Datasets and folders that cannot be shown, and why.
        self.problems: list[str] = []
        #: Whether there are any, also damaged ones and those that are still being copied.
        self.has_recordings = False
        self._entries: dict[str, Entry] = {}
        #: A dataset keeps its name in addresses for as long as the server runs.
        self._ids: dict[Path, str] = {}
        self._lock = threading.Lock()
        self.refresh()

    def entries(self) -> list[Entry]:
        return list(self._entries.values())

    def get(self, id: str) -> Entry | None:
        return self._entries.get(id)

    def at(self, path: str | Path) -> Entry | None:
        """The dataset in this folder, whichever way leads there."""
        try:
            wanted = Path(path)
            places = [entry.path for entry in self.entries()]
            if not wanted.is_absolute() or is_elsewhere(wanted, (*places, *(p.resolve() for p in places))):
                return None
            return next((entry for entry in self.entries() if is_same(entry.path, wanted)), None)
        except (OSError, ValueError, RuntimeError):
            return None

    @property
    def folders(self) -> list[Path]:
        return list(self._roots)

    def folder_for_new(self) -> Path | None:
        """The first served folder that contains datasets and is not one itself."""
        return next((root for root in self._roots if not (root / MANIFEST).exists()), None)

    def refresh(self) -> bool:
        """Look at the folders again. Returns whether a dataset came, went or changed.

        A dataset that cannot be opened is tried again every time: it may still be on its way into the folder.
        """
        with self._lock:
            known = {entry.path: entry for entry in self._entries.values()}
            entries: dict[str, Entry] = {}
            problems: list[str] = []
            damaged = False
            for path in self._folders(problems):
                version = None
                try:
                    version = version_of(path)
                    entry = known.get(path)
                    if version and not (entry and entry.version == version):
                        _check_readable(path)
                        entry = Entry(self._id_of(path), path, version) if is_dataset(path) else None
                    if version and entry:
                        entries[entry.id] = entry
                except Exception as error:  # whatever is wrong with one dataset, the others are shown
                    damaged = damaged or version is not None  # else only a folder that nobody may look into
                    problems.append(f"{path} cannot be shown: {error or type(error).__name__}")
            changed = entries != self._entries
            self._entries, self.problems = entries, problems
            self.has_recordings = bool(entries) or damaged
            return changed

    def _folders(self, problems: list[str]) -> Iterable[Path]:
        """The folders that may be a dataset."""
        for root in self._roots:
            try:
                names = os.listdir(root)
            except FileNotFoundError:  # it is gone, or an import is just replacing it
                continue
            except OSError as error:
                problems.append(f"{root} cannot be read: {error.strerror}")
                continue
            if MANIFEST in names:
                yield root
            else:
                yield from (root / name for name in sorted(names) if not _is_of_the_system(name))

    def _id_of(self, path: Path) -> str:
        """The name of the folder if it can stand in an address, otherwise what is left of it and a hash of the name.

        The hash keeps two names apart that differ only in letters an address cannot have.
        """
        if path not in self._ids:
            id = re.sub(r"[^A-Za-z0-9_.-]+", "-", path.name).strip(".-")
            if id != path.name:
                id = f"{id or 'dataset'}-{_digest(path.name)}"
            if id in self._ids.values():  # a folder of the same name in another place
                id = f"{id}-{_digest(str(path))}"
            self._ids[path] = id
        return self._ids[path]


def _is_of_the_system(name: str) -> bool:
    """Hidden, or on Windows one of the folders at the top of a disk that nobody may open."""
    names = (".", "$", "System Volume Information") if sys.platform == "win32" else (".",)
    return name.startswith(names)


def _check_readable(folder: Path) -> None:
    """A manifest that is no JSON would otherwise pass for one of another program, and the dataset be left out in silence."""
    try:
        json.loads((folder / MANIFEST).read_bytes())
    except (ValueError, RecursionError) as error:
        raise ReaderError(f"its {MANIFEST} is damaged. If it is being copied, wait a little.") from error


def _complete_manifest(folder: Path) -> dict[str, Any]:
    """The manifest, if all files that it lists are there. It is not the last one to arrive when a folder is copied."""
    manifest = json.loads((folder / MANIFEST).read_bytes())
    for file in manifest.get("files", ()):
        try:
            complete = (folder / file["path"]).stat().st_size == file["bytes"]
        except FileNotFoundError:
            complete = False
        if not complete:
            raise ReaderError(
                "some of its files are missing or incomplete. If it is being copied, wait a little."
            )
    return manifest


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:6]


def version_of(folder: Path) -> str | None:
    """Changes with every import, and with the program, because another one may pack the same data differently."""
    try:
        manifest, flights = ((folder / name).stat() for name in (MANIFEST, "flights.parquet"))
    except (FileNotFoundError, NotADirectoryError):
        return None
    parts = (
        __version__,
        vz.__version__,
        *((s.st_mtime_ns, s.st_size, s.st_ino) for s in (manifest, flights)),
    )
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def _seconds(moment: str) -> float:
    return dt.datetime.fromisoformat(moment).timestamp()


def _sources(sources: Iterable[dict]) -> list[SourceInfo]:
    """Each source once, however many folders came from it."""
    found = []
    for source in sources:
        licence = source["licence"] or {}
        info = SourceInfo(
            name=source["name"] or None,
            licence=licence.get("name") or None,
            attribution=licence.get("attribution") or None,
            url=licence.get("url") or None,
        )
        if info not in found:
            found.append(info)
    return found
