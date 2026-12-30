"""The label sets of this server: reading and writing them, and telling open pages what has changed.

The sets themselves are in the engine, which keeps in memory what it has read of the files. A new label is added to the end
of a file, and after that only the rows of the flights that it touches are made anew.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import pyarrow as pa
import pyarrow.compute as pc
from visualizair import labels
from visualizair.dataset import Dataset
from visualizair.sql import is_disk_full
from visualizair.style.colors import suggest

from .imports import Refused
from .library import Entry, version_of
from .models import ChangedLabelColumn, NewLabel, NewLabelColumn

T = TypeVar("T")
Tell = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class LabelTable:
    """Arrow, as it was when the set had this version."""

    version: str
    batch: pa.RecordBatch


class Labels:
    """Several threads may use it at the same time. What is written is on the disk when a method returns."""

    def __init__(self, folders: Sequence[Path], tell: Tell):
        """``tell`` may be called from any thread."""
        #: For the workers, which do not know what this process was started with.
        self.folders = [str(folder) for folder in folders]
        labels.use_folders(folders)
        self._tell = tell
        #: One lock for each set, so that nobody waits for the labels of another one. They are taken before those of the
        #: engine. The one of None is for the list of sets.
        self._locks: dict[str | None, threading.Lock] = {}
        #: Versions of the sets that the pages know, or have been told of.
        self._told = labels.versions()
        #: A page has seen something else than was told, for example while a drive was away for a second.
        self._is_unsure = False
        #: The last one of each set. Counting takes a second in a large one, and several pages may ask.
        self._summaries: dict[str, dict[str, Any]] = {}

    # --- Reading ------------------------------------------------------------------------------------------------

    def overview(self) -> dict[str, Any]:
        # The version first: if somebody writes meanwhile, the page reads once more, and never once too little.
        version = labels.version()
        answer = {
            "me": labels.me(),
            "folder": str(labels.folder()),
            "version": version,
            "sets": [found.info() for found in labels.sets().values()],
            "problems": labels.problems(),
        }
        # If all is as before at the next look, nobody else would notice, and this page would never hear of it.
        if labels.versions() != self._told:
            self._is_unsure = True
        return answer

    def version(self, name: str, column: str) -> str:
        """Of the set as its files are now."""
        found = self._set(name)
        _check_column(found, column)
        return found.version

    def table(self, name: str, column: str, recording: Entry) -> LabelTable:
        found = self._set(name)
        _check_column(found, column)
        with self._lock(name):
            state = found.state()
            arrow = _of_recording(recording, lambda ds: found.table_at(state, column, ds).arrow)
        return LabelTable(state.version, _for_page(arrow))

    def history(self, name: str, recording: Entry, flight: int) -> dict[str, Any]:
        found = self._set(name)

        def read(ds: Dataset) -> dict[str, Any]:
            return {
                "datasetVersion": recording.version,
                "rows": [{"column": row["column"], **_row(row)} for row in found.rows(ds, flight)],
                "labels": [_entry(entry) for entry in found.history(ds, flight)],
                "version": found.version,
            }

        with self._lock(name):
            return _of_recording(recording, read)

    def summary(self, name: str, recording: Entry) -> dict[str, Any]:
        """How the labels meet the flights, as far as the tables do not say it."""
        found = self._set(name)
        known = self._summaries.get(name)
        if known and (known["datasetVersion"], known["version"]) == (recording.version, found.version):
            return known
        counted = _of_recording(recording, found.summary)
        columns = [
            {
                "column": id,
                "noFlight": one.no_flight,
                "tooLittle": one.too_little,
                "several": one.several,
                "withoutAddress": one.without_address,
            }
            for id, one in counted.columns.items()
        ]
        answer = {"datasetVersion": recording.version, "version": counted.version, "columns": columns}
        self._summaries[name] = answer
        return answer

    def check(self, name: str, columns: Sequence[str] | None) -> None:
        """Whether there is this set with these columns."""
        found = self._set(name)
        for column in columns or ():
            _check_column(found, column)

    # --- Writing ------------------------------------------------------------------------------------------------

    def set_me(self, name: str) -> dict[str, str]:
        return {"name": labels.set_me(name)}

    def create(self, title: str, by: str) -> dict[str, Any]:
        with self._lock(None):
            found = labels.create(title, by=by)
            self._told[found.name] = found.version
        self._say(None, None, labels.version())
        return found.info()

    def add_column(self, name: str, new: NewLabelColumn) -> dict[str, Any]:
        given = new.model_dump(exclude_none=True)

        def add(found: labels.LabelSet) -> None:
            found.add_column(**given)

        return self._define(name, add)

    def change_column(self, name: str, column: str, changed: ChangedLabelColumn) -> dict[str, Any]:
        # In a value, null for the colour means something else than no colour.
        given = changed.model_dump(exclude_unset=True, exclude={"by"})
        given = {name: value for name, value in given.items() if value is not None}

        def change(found: labels.LabelSet) -> None:
            _check_column(found, column)
            found.change_column(column, changed.by, **given)

        return self._define(name, change)

    def _define(self, name: str, work: Callable[[labels.LabelSet], None]) -> dict[str, Any]:
        found = self._set(name)
        with self._lock(name):
            work(found)
            answer = found.info()
            is_news = self._told.get(name) != answer["version"]
            self._told[name] = answer["version"]
        if is_news:
            self._say(name, None, answer["version"])
        return answer

    def add(self, name: str, recording: Entry, new: NewLabel) -> dict[str, Any]:
        """One label for one or several flights. All of them are written, or none."""

        found = self._set(name)
        # The page sends a label again by itself when the server is back, and then this may be the set of somebody else.
        if new.set_id != found.id:
            raise Refused(409, OTHER_SET.format(name))
        _check_column(found, new.column)

        def write(ds: Dataset) -> labels.Change:
            if new.over is None:
                return found.set(ds, new.flights, new.column, new.value, new.by, new.seen, new.note or "")
            (flight,) = new.flights
            return found.decide(ds, flight, new.column, new.value, new.by, new.over, new.note or "")

        with self._lock(name):
            change = _of_recording(recording, write)
            told = self._told.get(name)
            self._told[name] = change.version
        if change.version != told:
            # If others have written too, nobody knows into which columns.
            self._say(name, [new.column] if change.before == told else None, change.version)
        return {
            "datasetVersion": recording.version,
            "before": change.before,
            "version": change.version,
            "flights": change.flights,
            "rows": [_row(row) for row in change.rows],
        }

    # --- What others write --------------------------------------------------------------------------------------

    def look(self) -> None:
        """Called every few seconds: a merge, a cloud drive or a notebook can change the files at any time. Looks at size
        and time of the files, because messages from the system do not reach a container, and opens none."""
        now = labels.versions()
        if self._is_unsure or now.keys() != self._told.keys():
            with self._lock(None):
                is_unsure, self._is_unsure = self._is_unsure, False
                now = labels.versions()
                is_news = is_unsure or now.keys() != self._told.keys()
                if is_news:
                    self._told = dict(now)
            if is_news:
                self._say(None, None, labels.version())
            return
        for name in [name for name, version in now.items() if version != self._told.get(name)]:
            with self._lock(name):  # perhaps this server was just writing it
                version = labels.versions().get(name)
                if version is None or version == self._told.get(name):
                    continue
                self._told[name] = version
            self._say(name, None, version)

    def _say(self, name: str | None, columns: list[str] | None, version: str) -> None:
        self._tell({"type": "labels", "set": name, "columns": columns, "version": version})

    def _lock(self, name: str | None) -> threading.Lock:
        return self._locks.setdefault(name, threading.Lock())

    @staticmethod
    def _set(name: str) -> labels.LabelSet:
        """As its files are now."""
        if found := labels.named(name):
            return found
        known = sorted(labels.versions())
        more = suggest(name, known) if known else ", and no other one yet"
        raise Refused(404, f'There is no label set "{name}"{more}')


def _check_column(found: labels.LabelSet, column: str) -> None:
    known = found.columns
    if column not in known:
        more = suggest(column, list(known)) if known else ", and no other one yet"
        raise Refused(404, f'The label set "{found.name}" has no column "{column}"{more}')


def _of_recording(recording: Entry, work: Callable[[Dataset], T]) -> T:
    """What is about flights by their numbers, which are those of others as soon as the recording is replaced. A label for
    the wrong flight would stay for ever, so nothing is done then."""
    ds = recording.dataset  # it is opened when somebody first asks, and may be a newer one already
    _check_version(recording)
    try:
        return work(ds)
    except labels.LabelError:  # the engine looks again after it has read the flights
        _check_version(recording)
        raise


def _check_version(recording: Entry) -> None:
    now = version_of(recording.path)
    if now != recording.version:
        # It may only be out of reach for a moment. Only if there is another one, a label for this one can be given up.
        raise Refused(409, REPLACED, None if now is None else "version")


REPLACED = (
    "The recording was replaced in the meantime, and its flights have other numbers now. Reload the page."
)
OTHER_SET = (
    'The label set "{}" is another one now than the page has shown, so the label was not saved. Start visualizAIR with the'
    " folder of that set and try again, or give the label anew."
)


def status_of(error: labels.NotSaved) -> int:
    cause = error.__cause__
    if not isinstance(cause, OSError):  # another program is writing
        return 503
    return 507 if is_disk_full(cause) else 500


# --- For the page -----------------------------------------------------------------------------------------------


def _for_page(arrow: pa.Table) -> pa.RecordBatch:
    """In one piece, and with the time as all other times of the page: seconds since 1970."""
    place = arrow.schema.get_field_index("labelled_at")
    moments = pc.divide(pc.cast(pc.cast(arrow["labelled_at"], pa.int64()), pa.float64()), 1e6)
    batches = arrow.set_column(place, "labelled_at", moments).combine_chunks().to_batches()
    if batches:
        return batches[0]
    schema = arrow.schema.set(place, pa.field("labelled_at", pa.float64()))
    return pa.RecordBatch.from_pylist([], schema=schema)


def _row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "flightId": row["flight_id"],
        **{name: row[name] for name in ("value", "place", "agreement", "people", "blind", "carried", "how")},
        "labelledAt": row["labelled_at"].timestamp(),
    }


def _entry(entry: dict[str, Any]) -> dict[str, Any]:
    seen = entry["seen"]  # as somebody may have written it by hand
    return {**entry, "seen": seen and [text for text in seen if isinstance(text, str)]}
