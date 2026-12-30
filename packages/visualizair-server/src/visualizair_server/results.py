"""Stored results: one folder per result, in the user's cache folder. The engine writes and names what is in them.

Several servers and notebooks may use the folder at the same time, so a result appears and disappears in one step.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import zlib
from functools import partial
from pathlib import Path

import duckdb
from visualizair import patient, plugins

from .models import ResultInfo

MAX_BYTES = 2_000_000_000
#: A folder that is still not finished after so many seconds belongs to a server that was killed.
ABANDONED_SECONDS = 24 * 3600
#: Of an analysis in the page a checksum, of a notebook a random number, also if labels were written during an analysis.
_ID = re.compile(r"[0-9a-f]{32}|[0-9a-f]{64}")
_WORK, _TRASH = ".work-", ".trash-"
#: Checksums of the files beside it.
_SUMS = "checksums.json"
#: Beginning and end of complete files, so that a cut one is noticed without reading it.
_PARQUET = b"PAR1"
_END_OF_ARROW = b"\xff\xff\xff\xff\x00\x00\x00\x00"


class Results:
    def __init__(self, folder: Path | None = None, max_bytes: int = MAX_BYTES):
        self._folder = folder or plugins.results_folder()
        self._max_bytes = max_bytes
        self._tidying = threading.Lock()

    def find(self, id: str) -> ResultInfo | None:
        """The result, if it is there and complete. A damaged one is removed, so that it is calculated again."""
        if not _ID.fullmatch(id) or not (self._folder / id).exists():
            return None
        try:
            info = patient.patiently(lambda: self._read(self._folder / id, id))
        except (OSError, ValueError, RecursionError) as error:
            if not _is_busy(error):
                self._remove(self._folder / id)
            return None
        with contextlib.suppress(OSError):
            os.utime(self._folder / id / "result.json")  # the time of the last use, see tidy
        return info

    def is_intact(self, id: str) -> bool:
        """Before a stored result is used instead of a new one. Reads everything, so that running an analysis again
        always helps if a file was damaged."""
        if self.find(id) is None:
            return False
        folder = self._folder / id
        try:
            sums = json.loads(patient.patiently((folder / _SUMS).read_bytes))
            if all(patient.patiently(partial(_sum, folder / name)) == sums[name] for name in sums):
                return True
        except (OSError, ValueError) as error:
            if _is_busy(error):
                return False
        self._remove(folder)
        return False

    @staticmethod
    def _read(folder: Path, id: str) -> ResultInfo:
        """Raises if something is missing or cut off."""
        info = ResultInfo.model_validate(json.loads((folder / "result.json").read_bytes()))
        if info.id != id:
            raise ValueError("it has the name of another result")
        for table in info.tables:
            _check_complete(folder / f"{table.name}.parquet", _PARQUET)
            _check_complete(folder / f"{table.name}.arrow", _END_OF_ARROW)
        for number, chart in enumerate(info.charts):
            if chart.kind == "image":
                _check_complete(folder / f"chart-{number}.png", b"")
        return info

    def table(self, id: str, name: str, kind: str) -> Path | None:
        """The file of a table: "arrow", "parquet" or "csv"; the last one is made when it is first asked for."""
        info = self.find(id)
        if info is None or name not in [table.name for table in info.tables]:
            return None
        file = self._folder / id / f"{name}.{kind}"
        if kind == "csv" and not file.exists():
            with self._place_for_one_file() as work:
                made = Path(work) / file.name
                try:
                    plugins.write_csv(file.with_suffix(".parquet"), made)
                except duckdb.Error:
                    self._remove(self._folder / id)
                    return None
                patient.replace(made, file)
        return file

    def chart(self, id: str, number: int) -> Path | None:
        info = self.find(id)
        if info is None or not 0 <= number < len(info.charts) or info.charts[number].kind != "image":
            return None
        return self._folder / id / f"chart-{number}.png"

    def adopt(self, id: str, dataset: str, version: str) -> None:
        """A notebook knows only the folder of the dataset, not its name in this server."""
        file = self._folder / id / "result.json"
        info = json.loads(patient.patiently(file.read_bytes))
        with self._place_for_one_file() as work:
            new = Path(work) / file.name
            new.write_text(json.dumps({**info, "dataset": dataset, "datasetVersion": version}), "utf-8")
            patient.replace(new, file)

    def _place_for_one_file(self) -> tempfile.TemporaryDirectory[str]:
        # If something in it is in use at the end, ``clean`` removes it later.
        return tempfile.TemporaryDirectory(prefix=_WORK, dir=self._folder, ignore_cleanup_errors=True)

    # --- Writing ------------------------------------------------------------------------------------------------

    def work_folder(self) -> Path:
        """The name of a folder for everything that is being written, to be made with ``make``. The finished result is
        its folder ``result``, for ``publish``."""
        return self._folder / f"{_WORK}{secrets.token_hex(8)}"

    def make(self, work: Path) -> None:
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        work.mkdir(mode=0o700)

    def name_anew(self, work: Path) -> str:
        """Gives a finished result a name that nobody will ask for again."""
        file, id = work / "result" / "result.json", secrets.token_hex(16)
        info = json.loads(patient.patiently(file.read_bytes))
        file.write_text(json.dumps({**info, "id": id}), "utf-8")
        return id

    def publish(self, work: Path, id: str) -> None:
        """Raises OSError or ValueError if there is no complete result now."""
        self._read(work / "result", id)
        files = [file for file in _entries(work / "result") if file.name != "result.json"]
        sums = {file.name: _sum(file) for file in files}
        (work / "result" / _SUMS).write_text(json.dumps(sums), "utf-8")
        if self.find(id) is None:  # otherwise another server was faster
            try:
                patient.rename(work / "result", self._folder / id)
            except OSError:
                if self.find(id) is None:
                    raise
        self.tidy(keep=id)

    def discard(self, work: Path) -> None:
        patient.remove_folder(work)

    def clean(self) -> None:
        """Remove what servers that were killed have left. Another one may be working now, so only what is old."""
        for folder in _entries(self._folder):
            if folder.name.startswith((_WORK, _TRASH)) and time.time() - _time(folder) > ABANDONED_SECONDS:
                shutil.rmtree(folder, ignore_errors=True)

    def tidy(self, keep: str = "") -> None:
        """Remove what has not been used for longest until the rest fits."""
        with self._tidying:
            self.clean()
            total, found = 0, []
            for folder in _entries(self._folder):
                if _ID.fullmatch(folder.name):
                    size = sum(_size(file) for file in _entries(folder))
                    total += size
                    found.append((_time(folder / "result.json"), size, folder))
            for _, size, folder in sorted(found):
                if total <= self._max_bytes:
                    return
                if folder.name != keep and self._remove(folder, patience_s=0):
                    total -= size

    def _remove(self, folder: Path, patience_s: float | None = None) -> bool:
        """In one step for everybody else, so nobody finds half a result. False if it is still there: Windows does not move
        what somebody reads."""
        try:
            trash = Path(tempfile.mkdtemp(prefix=_TRASH, dir=self._folder))
        except OSError:
            return False
        try:
            patient.patiently(lambda: folder.rename(trash / "result"), patience_s)
        except OSError:
            return not folder.exists()
        finally:
            shutil.rmtree(trash, ignore_errors=True)
        return True


def _is_busy(error: Exception) -> bool:
    """Windows says so of a file that another program has open. That is no damage."""
    return sys.platform == "win32" and isinstance(error, PermissionError)


def _sum(file: Path) -> int:
    found = 0
    with file.open("rb") as stream:
        while part := stream.read(1 << 20):
            found = zlib.crc32(part, found)
    return found


def _check_complete(file: Path, end: bytes) -> None:
    with file.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        if not size:
            raise ValueError(f"{file.name} is empty")
        stream.seek(-min(size, len(end)), os.SEEK_END)
        if stream.read() != end and end:
            raise ValueError(f"{file.name} is not complete")


def _entries(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _size(file: Path) -> int:
    try:
        return file.stat().st_size
    except OSError:
        return 0


def _time(file: Path) -> float:
    try:
        return file.stat().st_mtime
    except OSError:
        return 0.0
