"""A label set: its columns, its labels for the flights of a recording, and new ones."""

from __future__ import annotations

import os
import secrets
import threading
import time
from collections import Counter, OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from ..dataset import Dataset
from ..plugins.tables import Table
from ..style.colors import suggest
from . import files, places
from .content import Content, Found, content_of, with_lines
from .files import About, PersonFile
from .matching import (
    Flights,
    arrow_of,
    flights_of,
    patched,
    rows_of,
    schema_of,
    table_of,
    values_in_order,
    verdict_of,
    verdicts,
)
from .model import (
    END_OF_TIME,
    ENDINGS,
    INHERITED,
    KINDS,
    Kind,
    Label,
    LabelColumn,
    LabelError,
    LabelValue,
    Line,
    checked_color,
    checked_text,
    checked_title,
    checked_value,
    column_id,
    id_of,
    time_text,
    write_line,
)

if TYPE_CHECKING:
    from .importing import ImportReport
    from .merging import MergeReport

#: Tables that a set remembers: a column of a recording each.
_TABLES = 32
#: After more new labels at once, a table is made anew instead of changing its rows.
_FEW = 5_000


@dataclass(frozen=True)
class Change:
    """What a new label has changed. ``before`` and ``version`` are those of the set. ``rows``: how the table looks now for
    ``flights``, which are all whose rows may be others. ``before`` is empty if somebody else has written into the files at
    the same moment: then other flights may have changed too."""

    before: str
    version: str
    flights: list[int]
    rows: list[dict[str, Any]] = field(repr=False)


@dataclass(frozen=True)
class State:
    """What was read of the files at one moment. Never changed, so a calculation can go on with it while people label."""

    about: About
    content: Content
    stats: files.Stats
    problems: tuple[str, ...]
    version: str


@dataclass
class ColumnSummary:
    """Labels that somebody has replaced or taken back do not count here."""

    title: str
    labels: int = 0
    values: dict[Any, int] = field(default_factory=dict)
    people: dict[str, int] = field(default_factory=dict)
    #: Flights by agreement: one, agreed, decided, differ, unclear, rule. Only with a recording, like all that follows.
    agreement: dict[str, int] = field(default_factory=dict)
    #: Flights whose value comes only from a label for a longer or shorter flight.
    carried: int = 0
    #: Labels that find no flight, that cover too little of one to give it a value, also together with others, that count for
    #: several, and that were found by callsign.
    no_flight: int = 0
    too_little: int = 0
    several: int = 0
    without_address: int = 0


@dataclass
class Summary:
    columns: dict[str, ColumnSummary]
    #: None without a recording.
    flights: int | None = None
    #: Of the set when it was counted.
    version: str = ""


class LabelSet:
    """What people say about flights: ``vz.labels.open("eddh-rules")``.

    Several threads and programs may use a set at the same time. Every method first reads what is new in the files.
    """

    def __init__(self, folder: str | os.PathLike[str]):
        self.folder = Path(folder).expanduser().absolute()
        self.name = places.name_of(self.folder)
        self._lock = threading.RLock()
        self._files: dict[str, PersonFile] = {}
        self._unreadable: dict[str, str] = {}
        #: Ids of lines that were in a file and are not in it any more.
        self._lost: dict[str, set[str]] = {}
        self._tables: OrderedDict[tuple[str, str, str], pa.Table] = OrderedDict()
        about = files.read_about(self.folder)
        self._state = State(about, content_of(()), {}, (), "")
        self.refresh()

    def __repr__(self) -> str:
        columns = ", ".join(column.id for column in self.columns.values()) or "none yet"
        return f"LabelSet({self.name!r}, {self.labels:,} labels, columns: {columns})"

    # --- What is in it -----------------------------------------------------------------------------------------

    @property
    def id(self) -> str:
        """The same for all copies of the set."""
        return self._state.about.id

    @property
    def title(self) -> str:
        return self._state.about.title or self.folder.name

    @property
    def note(self) -> str:
        return self._state.about.note

    @property
    def anonymous(self) -> bool:
        """From an export without names. It can be read, but nothing can be added."""
        return self._state.about.anonymous

    @property
    def version(self) -> str:
        """Of what was read last. Changes with every label."""
        return self._state.version

    @property
    def problems(self) -> list[str]:
        return list(self._state.problems)

    @property
    def writable(self) -> bool:
        people = self.folder / files.PEOPLE
        place = people if people.is_dir() else self.folder
        return not (self.anonymous or people.is_symlink()) and os.access(place, os.R_OK | os.W_OK | os.X_OK)

    @property
    def columns(self) -> dict[str, LabelColumn]:
        return dict(self._state.content.columns)

    @property
    def labels(self) -> int:
        """Lines, also those that others have replaced."""
        return sum(column.labels for column in self._state.content.columns.values())

    @property
    def people(self) -> dict[str, int]:
        """How many labels each person has given."""
        found: Counter[str] = Counter()
        for column in self._state.content.columns.values():
            found.update(column.people)
        return dict(sorted(found.items()))

    def info(self) -> dict[str, Any]:
        """Plain JSON, for the page."""
        with self._lock:
            return {
                "name": self.name,
                "id": self.id,
                "title": self.title,
                "note": self.note,
                "folder": str(self.folder),
                "writable": self.writable,
                "anonymous": self.anonymous,
                "version": self.version,
                "labels": self.labels,
                "columns": [_column_info(column) for column in self.columns.values()],
                "people": _people_info(self.people),
                "problems": self.problems,
            }

    # --- Reading -----------------------------------------------------------------------------------------------

    def refresh(self) -> bool:
        """Read what is new in the files. True if something was."""
        with self._lock:
            changed = False
            for _ in range(5):  # somebody may be writing all the time
                stats = files.stats_of(self.folder)
                if stats == self._state.stats:
                    break
                self._read(stats)
                changed = True
            return changed

    def _read(self, stats: files.Stats) -> None:
        before, new = self._state, []
        about = before.about
        about_name = f"/{files.ABOUT}"
        if stats.get(about_name) != before.stats.get(about_name) or not before.version:
            about = files.read_about(self.folder)
        names = [name for name in stats if not name.startswith("/")]
        starts_over = not self._files.keys() <= set(names)
        for name in self._files.keys() - set(names):
            self._lose(name)
        for name in self._unreadable.keys() - set(names):
            del self._unreadable[name]
        for name in names:
            if stats[name] == before.stats.get(name):
                continue
            self._unreadable.pop(name, None)
            try:
                content = files.read_file(self.folder / files.PEOPLE / name, stats[name][0])
            except OSError as error:
                self._unreadable[name] = error.strerror or str(error)
                starts_over = self._files.pop(name, None) is not None or starts_over
                continue
            file = self._files.get(name)
            found = file.take(content) if file else None
            if found is None:
                if file:
                    self._lose(name)
                    starts_over = True
                file = self._files[name] = PersonFile()
                found = file.append(content)
            new += found
        self._take(about, stats, None if starts_over else new)

    def _lose(self, name: str) -> None:
        """A file is gone or was replaced, perhaps by an older copy. ``_take`` finds out which lines are still somewhere."""
        self._lost.setdefault(name, set()).update(line.id for line in self._files.pop(name).lines)

    def _take(self, about: About, stats: files.Stats, new: list[Line] | None) -> Found | None:
        """Make the state of now. ``new``: the only lines that are new; None if others have gone. Returns the labels among
        them, None if everything had to be looked at again."""
        content = self._state.content
        grown = None if new is None else with_lines(content, new) if new else (content, {})
        if grown:
            content, found = grown
        else:
            content, found = content_of(line for file in self._files.values() for line in file.lines), None
        lost = {name: ids - content.lines.keys() for name, ids in self._lost.items()}
        self._lost = {name: ids for name, ids in lost.items() if ids}
        problems = [about.problem] if about.problem else []
        problems += files.problems_of_folder(self.folder, stats)
        if files.CLOSED not in stats:  # otherwise nobody knows whether lines are missing
            problems += self.problems_of_files()
        self._state = State(
            about, content, dict(stats), (*problems, *content.problems), files.digest_of(stats)
        )
        self._renew_tables(found)
        return found

    def problems_of_files(self) -> list[str]:
        """What of the files could not be read, as far as it is about labels."""
        return [
            *files.problems_of(self._files),
            *(
                f"{files.PEOPLE}/{name} cannot be read ({reason}), so its labels are missing here."
                for name, reason in sorted(self._unreadable.items())
            ),
            *(files.loss(name, len(ids)) for name, ids in sorted(self._lost.items())),
        ]

    def _renew_tables(self, found: Found | None) -> None:
        if found is None or sum(map(len, found.values())) > _FEW:
            self._tables.clear()
            return
        for key, arrow in list(self._tables.items()):
            column = self._state.content.columns[key[2]]
            if labels := found.get(column.id):
                flights = flights_of_key(key[:2])
                if flights is None:
                    del self._tables[key]
                    continue
                self._tables[key] = self._with_new(arrow, column, flights, _touched(flights, labels))

    def _with_new(
        self, arrow: pa.Table, column: LabelColumn, flights: Flights, touched: Iterable[int]
    ) -> pa.Table:
        touched = list(touched)
        return patched(
            arrow, [flights.id[flight] for flight in touched], self._rows(column, flights, touched)
        )

    def _rows(self, column: LabelColumn, flights: Flights, touched: Iterable[int]) -> list[dict[str, Any]]:
        index = self._state.content.index[column.id]
        rows = []
        for flight in touched:
            if verdict := verdict_of(column, index, flights, flight):
                rows += rows_of(column, flights.id[flight], verdict)
        return rows

    # --- Labels of flights -------------------------------------------------------------------------------------

    def table(self, column: str, ds: Dataset) -> Table:
        """What counts for each flight of the recording, one row per labelled flight, of ``choices`` one per value.

        ``agreement`` is one, agreed, decided, differ, unclear or rule. With differ and unclear there is no value.
        """
        with self._lock:
            self.refresh()
            return self.table_at(self._state, column, ds)

    def table_at(self, state: State, column: str, ds: Dataset) -> Table:
        """The same for what the set held at another moment."""
        found = self._column(column, state)
        return table_of(f"labels.{self.name}.{found.id}", found, self._arrow(state, found, ds))

    def _arrow(self, state: State, column: LabelColumn, ds: Dataset) -> pa.Table:
        with self._lock:
            flights = flights_of(ds)
            key = (str(ds.path), ds.version or "", column.id)
            is_now = state.content is self._state.content and ds.version is not None
            if is_now and key in self._tables:
                self._tables.move_to_end(key)
                return self._tables[key]
            arrow = arrow_of(column, verdicts(column, state.content.index[column.id], flights), flights)
            if is_now:
                self._tables[key] = arrow
                while len(self._tables) > _TABLES:
                    self._tables.popitem(last=False)
            return arrow

    def state(self) -> State:
        """What the set holds now, for a calculation that reads several tables."""
        with self._lock:
            self.refresh()
            return self._state

    def wide(self, ds: Dataset, columns: Sequence[str] | None = None) -> pa.Table:
        """One row per flight with a label, and four columns for each one of the set: the value, and with the endings
        ``_agreement``, ``_people`` and ``_carried`` what stands behind it. In names "-" becomes "_"; several values are a
        list. ``columns``: by default all that are not hidden."""
        return self.wide_at(self.state(), ds, columns)

    def wide_at(self, state: State, ds: Dataset, columns: Sequence[str] | None = None) -> pa.Table:
        found = [(column, self.per_flight(state, column, ds)) for column in self.chosen(state, columns)]
        ids = sorted({id for _, rows in found for id in rows})
        wide: dict[str, pa.Array] = {"flight_id": pa.array(ids, pa.int64())}
        for column, rows in found:
            wide |= wide_columns(column, column.name, [rows.get(id) for id in ids])
        return pa.table(wide)

    def per_flight(self, state: State, column: LabelColumn, ds: Dataset) -> dict[int, OfFlight]:
        """Value (of ``choices`` a list), agreement, people, blind and carried of each flight with a row."""
        arrow = self._arrow(state, column, ds)
        names = ("flight_id", "value", "agreement", "people", "blind", "carried")
        found: dict[int, OfFlight] = {}
        for id, value, *others in zip(*(arrow[name].to_pylist() for name in names), strict=True):
            if column.kind == "choices" and value is not None:
                value = [*found[id][0], value] if id in found else [value]
            found[id] = (value, *others)
        return found

    def chosen(self, state: State, columns: Sequence[str] | None) -> list[LabelColumn]:
        if isinstance(columns, str):
            columns = [columns]
        if columns:
            return [self._column(column, state) for column in dict.fromkeys(columns)]
        known = [column for column in state.content.columns.values() if not column.hidden]
        if not known:
            raise LabelError(f'The label set "{self.name}" has no columns yet')
        return known

    def rows(
        self, ds: Dataset, flights: int | Iterable[int], columns: Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """The rows of ``table`` for a few flights, for all columns or some, with the name of the column."""
        with self._lock:
            state = self.state()
            chosen = [self._column(column, state) for column in columns or state.content.columns]
            found = flights_of(ds)
            wanted = [found.place(id) for id in _ids(flights)]
            return [
                {"column": column.id, **row} for column in chosen for row in self._rows(column, found, wanted)
            ]

    def history(self, ds: Dataset, flight_id: int) -> list[dict[str, Any]]:
        """All labels that have to do with a flight, newest first, also those that were replaced.

        ``fit`` is "exact" if a label was made for this flight, and "part" if for a longer or shorter one. ``counts`` says
        whether the value of the flight comes from it.
        """
        with self._lock:
            state, found = self.state(), flights_of(ds)
            flight, entries = found.place(flight_id), []
            for column in state.content.columns.values():
                index = state.content.index[column.id]
                verdict = verdict_of(column, index, found, flight)
                counting = {label.id for label in verdict.counting} if verdict else set()
                for label in found.labels_at(flight, index):
                    data = state.content.lines[label.id].data
                    entry = {
                        "id": label.id,
                        "at": time_text(label.at // 1000),
                        "by": label.by,
                        "column": column.id,
                        "value": label.value,
                        "how": label.how,
                        "seen": data.get("seen") if isinstance(data.get("seen"), list) else None,
                        "note": _text(data.get("note")),
                        "from": _text(data.get("from")),
                        "over": list(label.over) if label.how == "decision" else None,
                        "fit": "exact" if found.fits(flight, label) else "part",
                        "counts": label.id in counting,
                    }
                    entries.append((label.order, entry))
            return [entry for _, entry in sorted(entries, key=lambda item: item[0], reverse=True)]

    def summary(self, ds: Dataset | None = None) -> Summary:
        """Counts for each column. With a recording also how the labels meet its flights."""
        with self._lock:
            state = self.state()
            columns = list(state.content.columns.values())
            by_flight = {} if ds is None else {one.id: self.per_flight(state, one, ds) for one in columns}
        # The rest takes longer, and nobody who labels waits for it.
        flights = None if ds is None else flights_of(ds)
        found = {}
        for column in columns:
            standing = _standing(state.content.index[column.id])
            one = found[column.id] = _counts(column, standing)
            if flights is not None:
                rows = by_flight[column.id]
                one.agreement = dict(Counter(row[1] for row in rows.values()).most_common())
                one.carried = sum(row[4] for row in rows.values())
                _count_flights(one, column, standing, flights, rows)
        return Summary(found, None if flights is None else len(flights), state.version)

    # --- New labels --------------------------------------------------------------------------------------------

    def set(
        self,
        ds: Dataset,
        flights: int | Iterable[int],
        column: str,
        value: Any,
        by: str | None = None,
        seen: Sequence[str] | None = None,
        note: str = "",
    ) -> Change:
        """Say something about one or several flights: ``s.set(ds, 17, "rules", "vfr", by="lt")``. None takes it back.

        ``value`` is the id of a value, a list of them, True or False, a number or a text, as the column wants it. ``seen``
        says what was on the screen: ``["others"]`` what others have said, ``[]`` nothing of it, None is not known. It is on
        the disk when this returns, and nobody's older label is lost.
        """
        by, note = places.who(by), checked_text(note, "The note")
        if seen is not None and (isinstance(seen, str) or any(what != "others" for what in seen)):
            raise LabelError(f'seen must be ["others"], [] or None, not {seen!r}')
        with self._writing() as now:
            found, about = flights_of(ds), self._column(column)
            value = checked_value(about, value)
            index = self._state.content.index[about.id]
            lines = []
            for id in _ids(flights):
                flight = found.place(id)
                near = found.labels_at(flight, index)
                own = [label for label in near if label.by == by and label.how not in ("rule", "decision")]
                if value is None and not own:
                    continue  # there is nothing to take back
                of_flight = None if seen is None else list(seen)
                if seen and not any(label.value is not None and label not in own for label in near):
                    of_flight = []  # there was nothing that could influence anybody
                how = "check" if of_flight else "hand"
                lines.append(
                    _label(now, by, found.subject(flight), about.id, value, how, of_flight, note=note)
                )
            return self._add_labels(ds, about.id, by, lines)

    def decide(
        self,
        ds: Dataset,
        flight_id: int,
        column: str,
        value: Any,
        by: str | None = None,
        over: Sequence[str] | None = None,
        note: str = "",
    ) -> Change:
        """Settle a disagreement about one flight. ``over``: ids of the labels that were compared, by default all that count
        now. A label that comes later and says something else opens the question again. None takes the decision back."""
        by, note = places.who(by), checked_text(note, "The note")
        with self._writing() as now:
            found, about = flights_of(ds), self._column(column)
            value = checked_value(about, value, retired=True)
            flight, index = found.place(flight_id), self._state.content.index[about.id]
            if value is None:
                over = []
                if not any(label.how == "decision" for label in found.labels_at(flight, index)):
                    return self._add_labels(ds, about.id, by, [])
            elif over is None:
                verdict = verdict_of(about, index, found, flight)
                counting = verdict.counting if verdict else ()
                over = [label.id for label in counting if label.how not in ("rule", "decision")]
            elif isinstance(over, str) or any(id not in self._state.content.lines for id in over):
                raise LabelError("over must be the ids of labels of this set, as history gives them")
            line = _label(now, by, found.subject(flight), about.id, value, "decision", ["others"], note=note)
            return self._add_labels(ds, about.id, by, [{**line, "over": list(over)}])

    def _add_labels(self, ds: Dataset, column: str, by: str, lines: list[dict[str, Any]]) -> Change:
        before, flights = self.version, flights_of(ds)
        if not lines:
            return Change(before, before, [], [])
        found = self._append({by: lines})
        if found is None:  # everything was read anew
            new = {line["id"] for line in lines}
            labels = [label for label in self._state.content.index[column] if label.id in new]
            before = ""
        else:
            labels = found.get(column, [])
        if not labels:
            raise LabelError("The new labels cannot be read again. Look at the problems of the label set")
        touched = _touched(flights, labels)
        ids = [flights.id[flight] for flight in touched]
        rows = self._rows(self._state.content.columns[column], flights, touched)
        return Change(before, self.version, ids, rows)

    @contextmanager
    def _writing(self) -> Iterator[int]:
        """Alone, with everything read that others have written, and with the time for the new lines in milliseconds: that of
        the clock, but after every other line of the set, so that a clock that is wrong cannot make a correction void."""
        with self._lock, files.writing():
            self.refresh()
            self.check_open()
            files.check_folder(self.folder)
            now = max(time.time_ns() // 1_000_000, self._state.content.newest // 1000 + 1)
            # A line from the last second that can be read must not make all new ones unreadable.
            yield min(now, END_OF_TIME - 1_000_000)

    def check_open(self) -> None:
        if self.anonymous:
            raise LabelError(
                f'The label set "{self.name}" is an export without names. It can be read, but nothing can be added, because'
                " nobody could tell whose opinion that is"
            )

    def _append(self, lines: Mapping[str, Sequence[dict[str, Any]]]) -> Found | None:
        """New lines of this computer, by person. Returns the labels among them, None if everything was read anew."""
        writer = places.writer()
        return self._append_texts(
            {f"{by}.{writer}.jsonl": [write_line(line) for line in own] for by, own in lines.items()}
        )

    def _append_texts(self, texts: Mapping[str, Sequence[str]]) -> Found | None:
        """By name of the file. Call it inside ``_writing``."""
        stats, new, rest = dict(self._state.stats), [], dict(texts)
        try:
            for name, lines in texts.items():
                file = self.folder / files.PEOPLE / name
                added = files.append(file, lines)
                del rest[name]
                known, facts = self._files.setdefault(name, PersonFile()), files.facts_of(file.stat())
                if facts[0] != stats.get(name, (0,))[0] + len(added):
                    break  # somebody else has written into it too, perhaps a program that copies
                new += known.append(added)
                stats[name] = facts
        finally:  # what is on the disk counts, also if the next file cannot be written
            found = self._take(self._state.about, stats, new)
        if self.refresh():
            if rest:
                self._append_texts(rest)
            return None
        return found

    # --- Columns -----------------------------------------------------------------------------------------------

    def add_column(
        self,
        title: str,
        kind: Kind,
        values: Iterable[str | Mapping[str, Any] | LabelValue] = (),
        description: str = "",
        ordered: bool = False,
        unit: str = "",
        by: str | None = None,
    ) -> LabelColumn:
        """A new column: ``s.add_column("Flight rules", "choice", ["VFR", "IFR"])``.

        ``kind``: "choice" for one of ``values``, "choices" for several of them (``ordered`` if the order counts), "yesno",
        "number" (with a ``unit`` if it has one) or "text". It never changes. ``values`` are titles, or dictionaries with
        ``title``, ``color`` and ``key``. Its id is made from the title, and other people who add the same one mean the same.
        """
        by = places.who(by)
        with self._writing() as now:
            line = self.new_column(title, kind, description, ordered, unit)
            made = LabelColumn(line["column"], line["title"], kind)
            lines = [_defining(now, by, "column", line)]
            for number, value in enumerate(self._new_values(made, values), 1):
                lines.append(_defining(now + number, by, "value", value))
            self._append({by: lines})
            return self.columns[made.id]

    def new_column(
        self, title: str, kind: str, description: str = "", ordered: bool = False, unit: str = ""
    ) -> dict[str, Any]:
        """What the line of a new column says, after all checks."""
        title = checked_title(title, "The title of a column")
        if kind not in KINDS:
            raise LabelError(
                f"kind must be one of {', '.join(KINDS)}, not {kind!r}{suggest(str(kind), KINDS)}"
            )
        if ordered and kind != "choices":
            raise LabelError('Only a column of the kind "choices" can be ordered')
        if unit and kind != "number":
            raise LabelError('Only a column of the kind "number" has a unit')
        id = column_id(title)
        if known := self.columns.get(id):
            hidden = " It is hidden: show it again instead" if known.hidden else ""
            raise LabelError(f'There is already a column "{known.title}" ({id}).{hidden}')
        return {
            "column": id,
            "title": title,
            "description": checked_text(description, "The description"),
            "kind": kind,
            "ordered": bool(ordered),
            "unit": checked_text(unit, "The unit", 20),
            "hidden": False,
        }

    def change_column(
        self,
        id: str,
        by: str | None = None,
        *,
        title: str | None = None,
        description: str | None = None,
        hidden: bool | None = None,
        unit: str | None = None,
        values: Iterable[str | Mapping[str, Any]] = (),
    ) -> LabelColumn:
        """Change what is given. ``values``: with an ``id`` those that change, without one new ones. The rest stay.

        Nothing is ever deleted: a value that is in use gets ``retired=True``, and a column ``hidden=True``.
        """
        by = places.who(by)
        with self._writing() as now:
            column = self._column(id)
            changed: dict[str, Any] = {}
            if title is not None:
                changed["title"] = checked_title(title, "The title of a column")
            if description is not None:
                changed["description"] = checked_text(description, "The description")
            if unit is not None:
                if unit and column.kind != "number":
                    raise LabelError('Only a column of the kind "number" has a unit')
                changed["unit"] = checked_text(unit, "The unit", 20)
            if hidden is not None:
                changed["hidden"] = bool(hidden)
            changed = {name: value for name, value in changed.items() if value != getattr(column, name)}
            lines = [_defining(now, by, "column", {"column": id, **changed})] if changed else []
            for number, value in enumerate(self._changed_values(column, values), 1):
                lines.append(_defining(now + number, by, "value", value))
            if lines:
                self._append({by: lines})
            return self.columns[id]

    def _new_values(self, column: LabelColumn, values: Iterable[Any]) -> Iterator[dict[str, Any]]:
        values = [_given(value) for value in ([values] if isinstance(values, (str, Mapping)) else values)]
        if values and column.kind not in ("choice", "choices"):
            raise LabelError(f'Only the kinds "choice" and "choices" have values, not "{column.kind}"')
        seen: dict[str, str] = {}
        for value in values:
            title = checked_title(value.get("title"), "The title of a value")
            id = id_of(title)
            if id in seen:
                raise LabelError(
                    f'"{seen[id]}" and "{title}" are the same value ({id}). Choose another title'
                )
            seen[id] = title
            yield {
                "column": column.id,
                "value": id,
                "title": title,
                "color": checked_color(value.get("color")),
                "key": _key(value.get("key")),
                "retired": bool(value.get("retired", False)),
            }

    def _changed_values(self, column: LabelColumn, values: Iterable[Any]) -> Iterator[dict[str, Any]]:
        given = [_given(value) for value in ([values] if isinstance(values, (str, Mapping)) else values)]
        for line in self._new_values(column, [value for value in given if value.get("id") is None]):
            known = column.value(line["value"])
            if known and not known.retired:
                raise LabelError(f'"{column.title}" has the value "{known.title}" ({known.id}) already')
            yield line
        for value in given:
            if (id := value.get("id")) is None:
                continue
            known = column.value(id)
            if known is None:
                ids = [one.id for one in column.values]
                raise LabelError(f'"{column.title}" has no value {id!r}{suggest(str(id), ids)}')
            wanted: dict[str, Any] = {}
            if value.get("title") is not None:
                wanted["title"] = checked_title(value["title"], "The title of a value")
            if "color" in value:
                wanted["color"] = checked_color(value["color"])
            if "key" in value:
                wanted["key"] = _key(value["key"])
            if value.get("retired") is not None:
                wanted["retired"] = bool(value["retired"])
            wanted = {name: new for name, new in wanted.items() if new != getattr(known, name)}
            if wanted:
                yield {"column": column.id, "value": id, **wanted}

    def _column(self, id: str, state: State | None = None) -> LabelColumn:
        known = (state or self._state).content.columns
        if isinstance(id, str) and id in known:
            return known[id]
        what = f'The label set "{self.name}" has no column "{id}"'
        raise LabelError(
            f"{what}{suggest(str(id), list(known))}" if known else f"{what}, and no other one yet"
        )

    # --- Labels from elsewhere ----------------------------------------------------------------------------------

    def import_labels(
        self,
        labels: Any,
        columns: Mapping[str, str],
        *,
        by: str | None = None,
        person: str | None = None,
        by_rule: str | None = None,
        at: str | None = None,
        names: Mapping[str, str] | None = None,
        values: Mapping[str, Any] | None = None,
        source: str | None = None,
        ds: Dataset | None = None,
        aircraft: str | None = None,
        callsign: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> ImportReport:
        """Take over labels from a CSV or Parquet file, or from a table: Arrow, pandas or Polars.

        ``s.import_labels("old.csv", {"label": "Flight rules"}, by="lt")``: ``columns`` says which column of the file goes
        into which one of the set. One that the set does not have yet is made. The file needs the start and end of each
        flight, and its aircraft address or callsign. They are found by their usual names, or named with ``aircraft``,
        ``callsign``, ``start`` and ``end``.

        Who has judged is said by exactly one of ``by`` (one person), ``person`` (a column with names; ``names`` makes short
        ones of them) and ``by_rule`` (the name of a rule or model, and ``by`` is then who imports). ``at`` is the column with
        the time of labelling. ``values`` renames: ``{"invalid": "nonsense"}``. ``source`` is stored with each label, by
        default the name of the file. With ``ds`` the report says how the labels meet its flights.

        Importing twice adds nothing, and what somebody has corrected here since then stays.
        """
        from .importing import import_labels

        subject = {"aircraft": aircraft, "callsign": callsign, "start": start, "end": end}
        return import_labels(
            self, labels, columns, by, person, by_rule, at, names or {}, values or {}, source, ds, subject
        )

    def merge(
        self,
        source: LabelSet | str | os.PathLike[str],
        rename: Mapping[str, str] | None = None,
        other_set: bool = False,
    ) -> MergeReport:
        """Bring in everything from another copy of this set that is missing here: ``s.merge("copy-of-ann")``.

        Nothing is replaced, and merging twice changes nothing. ``rename={"rules": "rules-2"}`` brings a column in under
        another id, for one that is of another kind here. ``other_set`` allows a set that is no copy of this one.
        """
        from .merging import merge

        return merge(self, source, rename or {}, other_set)


#: Value, agreement, people, blind and carried.
OfFlight = tuple[Any, str, int, int, bool]


def wide_columns(column: LabelColumn, name: str, rows: Sequence[OfFlight | None]) -> dict[str, pa.Array]:
    """What stands side by side for one column of labels, with a row for each flight."""
    type_ = schema_of(column).field("value").type
    kinds = (pa.list_(type_) if column.kind == "choices" else type_, pa.string(), pa.int32(), pa.bool_())
    cells = [[None if row is None else row[place] for row in rows] for place in (0, 1, 2, 4)]
    names = (name, *(f"{name}_{ending}" for ending in ENDINGS))
    return {name: pa.array(values, kind) for name, values, kind in zip(names, cells, kinds, strict=True)}


def flights_of_key(key: tuple[str, ...]) -> Flights | None:
    """Those of a recording that was used before, None if they are forgotten."""
    from . import matching

    return matching._flights.get(key)


def _touched(flights: Flights, labels: Iterable[Label]) -> list[int]:
    """In the order of their numbers, like the tables."""
    found = {flight for label in labels for flight, _ in flights.touched(label)}
    return sorted(found, key=flights.id.__getitem__)


def _ids(flights: int | Iterable[int]) -> list[int]:
    if hasattr(flights, "to_pylist"):  # a column of Arrow
        flights = flights.to_pylist()
    ids = [flights] if isinstance(flights, int) or not isinstance(flights, Iterable) else list(flights)
    return list(dict.fromkeys(int(id) if hasattr(id, "__index__") else id for id in ids))


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _given(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return {"title": value}
    if isinstance(value, LabelValue):
        return {"title": value.title, "color": value.color, "key": value.key}
    if isinstance(value, Mapping):
        return dict(value)
    raise LabelError(f"A value needs a title, not {value!r}")


def _key(key: Any) -> str | None:
    return checked_text(key, "The key", 20) or None if key is not None else None


def new_id() -> str:
    return secrets.token_hex(10)


def _label(
    at: int,
    by: str,
    subject: tuple[str | None, str | None, str | None, int, int],
    column: str,
    value: Any,
    how: str,
    seen: list[str] | None,
    note: str = "",
    source: str = "",
    id: str | None = None,
) -> dict[str, Any]:
    aircraft, track, callsign, start, end = subject
    return {
        "id": id or new_id(),
        "at": time_text(at),
        "by": by,
        "aircraft": aircraft,
        "track": track,
        "callsign": callsign,
        "start": time_text(start),
        "end": time_text(end),
        "column": column,
        "value": value,
        "how": how,
        "seen": seen,
        "note": note,
        "from": source,
    }


def _defining(at: int, by: str, type: str, content: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": new_id(), "at": time_text(at), "by": by, "type": type, **content}


def _column_info(column: LabelColumn) -> dict[str, Any]:
    return {
        "id": column.id,
        "title": column.title,
        "description": column.description,
        "kind": column.kind,
        "ordered": column.ordered,
        "unit": column.unit,
        "hidden": column.hidden,
        "values": [
            {name: getattr(value, name) for name in ("id", "title", "color", "key", "retired")}
            for value in column.values
        ],
        "labels": column.labels,
        "people": _people_info(column.people),
    }


def _people_info(people: Mapping[str, int]) -> list[dict[str, Any]]:
    return [{"name": name, "labels": labels} for name, labels in people.items()]


# --- Counting ---------------------------------------------------------------------------------------------------


def _standing(labels: Iterable[Label]) -> list[Label]:
    """Of what one voice has said about exactly the same subject only the last, and nothing that was taken back."""
    last: dict[Any, Label] = {}
    for label in labels:
        voice = label.how if label.how in ("rule", "decision") else (label.by,)
        key = (voice, label.subject)
        if key not in last or last[key].order < label.order:
            last[key] = label
    return [label for label in last.values() if label.value is not None]


def _counts(column: LabelColumn, labels: list[Label]) -> ColumnSummary:
    found = ColumnSummary(column.title, len(labels))
    values: Counter[Any] = Counter()
    for label in labels:
        if column.kind == "choices":
            values.update(values_in_order(column, set(label.value)))
        elif column.kind == "text":
            values[label.same] += 1
        else:
            values[label.value] += 1
    found.values = dict(values.most_common())
    found.people = dict(Counter(label.by for label in labels).most_common())
    return found


def _count_flights(
    found: ColumnSummary,
    column: LabelColumn,
    labels: list[Label],
    flights: Flights,
    rows: Mapping[int, OfFlight],
) -> None:
    for label in labels:
        touched, counted, is_sure, has_row = 0, 0, False, False
        for flight, by_address in flights.touched(label):
            fitting = flights.fits(flight, label)
            if not (by_address or fitting):
                continue
            touched += 1
            is_sure = is_sure or by_address
            start, end = flights.start[flight], flights.end[flight]
            common = min(end, label.end) - max(start, label.start) + 1
            counted += fitting or (column.kind in INHERITED and 2 * common >= end - start + 1)
            has_row = has_row or flights.id[flight] in rows
        found.no_flight += not touched
        found.too_little += bool(touched) and not (counted or has_row)
        found.several += counted > 1
        found.without_address += bool(touched) and not is_sure
