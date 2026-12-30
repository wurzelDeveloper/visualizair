"""Labels that were made elsewhere: a table with one row per flight, with its aircraft, its time and one or more labels."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from ..dataset import Dataset
from ..sources.base import ReaderError
from ..sources.tables.files import NotATable, UnusableTable, open_table
from ..sources.tables.sql import EPOCH_UNITS, TIME_ZONE_PATTERN
from ..sql import ident, literal
from ..style.colors import suggest
from . import places
from .content import Index, other_key
from .labelset import ColumnSummary, _defining, _label
from .model import (
    MAX_TEXT,
    MAX_TITLE,
    Label,
    LabelColumn,
    LabelError,
    Subject,
    checked_text,
    column_id,
    id_of,
    person_name,
    same_of,
)
from .rules import fits

if TYPE_CHECKING:
    from .labelset import LabelSet

#: The usual names of the columns that say which flight a row is about.
_USUAL = {
    "aircraft": ("icao24", "icao", "hex", "icao_address", "icao24bit", "aircraft", "address"),
    "callsign": ("callsign", "call_sign"),
    "track": ("track_key",),
    "start": ("start", "start_time", "first_seen", "firstseen", "begin", "from_time"),
    "end": ("end", "end_time", "last_seen", "lastseen", "stop", "stop_time", "to_time"),
}
#: Texts with more different values than this are free text, and not a choice.
_CHOICES = 30
#: In a column that is a choice already, more new values than this are a mistake.
_NEW_VALUES = 500
_MISSING = {"", "NULL", "null", "None", "NaN", "nan", "\\N"}
_YES, _NO = ("true", "yes"), ("false", "no")


@dataclass
class ImportReport:
    """What became of the rows. ``labels``: by column and value, those that are new and those that were there already."""

    rows: int = 0
    labels: dict[str, dict[Any, int]] = field(default_factory=dict)
    #: Labels that were written, and those that stood in the set already.
    new: int = 0
    known: int = 0
    #: Reason and number of labels, or of rows if the whole row could not be used.
    left_out: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: How the labels meet the flights of a recording, by column.
    matches: dict[str, ColumnSummary] | None = None

    def __str__(self) -> str:
        rows = "1 row" if self.rows == 1 else f"{self.rows:,} rows"
        labels = "1 new label" if self.new == 1 else f"{self.new:,} new labels"
        known = "1 that was" if self.known == 1 else f"{self.known:,} that were"
        lines = [f"{rows}, {labels}, {known} there already"]
        for column, values in self.labels.items():
            shown = list(values.items())[:10]
            more = f", and {len(values) - 10:,} other values" if len(values) > 10 else ""
            named = ", ".join(f"{value} {number:,}" for value, number in shown) or "none"
            lines.append(f"  {column}: {named}{more}")
        if self.left_out:
            lines.append("Left out:")
            lines += [f"  {number:,}: {reason}" for reason, number in self.left_out.items()]
        lines += [f"Note: {note}" for note in self.notes]
        for column, found in (self.matches or {}).items():
            lines.append(f"{column} and the flights of the recording:")
            lines += [f"  {text}" for text in in_words(found)]
        return "\n".join(lines)


def in_words(found: ColumnSummary) -> list[str]:
    """How the labels of a column meet the flights of a recording."""
    flights = ", ".join(f"{name} {number:,}" for name, number in found.agreement.items()) or "none"
    counts = [
        (
            found.carried,
            "flight has",
            "flights have",
            "a value only from a label for a longer or shorter flight",
        ),
        (found.several, "label lies", "labels lie", "on several flights"),
        (found.too_little, "label covers", "labels cover", "too little of a flight to give it a value"),
        (found.no_flight, "label finds", "labels find", "no flight in this recording"),
        (
            found.without_address,
            "label was",
            "labels were",
            "matched by callsign or track, because an address is missing",
        ),
    ]
    return [
        f"flights by agreement: {flights}",
        *(
            f"{number:,} {one if number == 1 else more} {text}"
            for number, one, more, text in counts
            if number
        ),
    ]


def import_labels(
    set: LabelSet,
    given: Any,
    columns: Mapping[str, str],
    by: str | None,
    person: str | None,
    by_rule: str | None,
    at: str | None,
    names: Mapping[str, str],
    values: Mapping[str, Any],
    source: str | None,
    ds: Dataset | None,
    subject: Mapping[str, str | None],
) -> ImportReport:
    judge = _Judge(by, person, by_rule, source, given)
    if not columns or not isinstance(columns, Mapping):
        raise LabelError(
            'Say which column goes where, such as columns={"label": "Flight rules"} or --column "label=Flight rules"'
        )
    table = _Table(given)
    report = ImportReport(rows=table.rows)
    try:
        rows = table.read(subject, columns, person, at, report)
    finally:
        table.close()
    judges = judge.of_rows(rows, person, names)
    subjects = _subjects(rows)
    whole = Counter(subject for subject in subjects if isinstance(subject, str))
    whole.update(["rows without the name of a person"] * judges.count(None))
    report.left_out.update({reason: number for reason, number in whole.items() if number})
    with set._writing() as now:
        set.refresh()
        targets = [
            _Target(set, rows[f"label:{name}"], name, title, values, table.is_text)
            for name, title in columns.items()
        ]
        ids = [target.column.id for target in targets]
        if twice := next((id for id in ids if ids.count(id) > 1), None):
            raise LabelError(
                f'Two columns of the file go into the column "{twice}". Choose another one for one of them'
            )
        lines: dict[str, list[dict[str, Any]]] = {}
        definitions = [line for target in targets for line in target.definitions]
        if definitions:
            owner = places.who(by)
            lines[owner] = [
                _defining(now + number, owner, type, content)
                for number, (type, content) in enumerate(definitions)
            ]
        for target in targets:
            new = _new_labels(set, target, rows, subjects, judges, judge, now + len(definitions), report)
            for one, line in new:
                lines.setdefault(one, []).append(line)
        if lines:
            set._append(lines)
    if ds is not None:
        found = set.summary(ds).columns
        report.matches = {id: found[id] for id in ids}
    return report


# --- Who has judged ---------------------------------------------------------------------------------------------


class _Judge:
    def __init__(
        self, by: str | None, person: str | None, by_rule: str | None, source: str | None, given: Any
    ):
        if by_rule is not None:
            if person is not None:
                raise LabelError(
                    "Labels are from a rule or from persons, not from both. Leave out one of the two"
                )
            if source:
                raise LabelError(
                    "Labels of a rule have the name of the rule as their source. Leave out the source"
                )
            self.rule = checked_text(by_rule, "The name of the rule", 200)
            if not self.rule:
                raise LabelError("The name of the rule is missing")
            self.by, self.how, self.source = places.who(by), "rule", self.rule
            return
        if (by is None) == (person is None):
            raise LabelError(
                "Say who has judged, with exactly one of these: by (one person), person (the column of the file with the names)"
                " or by_rule (the name of a rule or model). In a command: --by, --person or --by-rule"
            )
        self.by = None if by is None else person_name(by)
        self.rule, self.how = "", "import"
        is_file = isinstance(given, (str, Path))
        self.source = checked_text(
            source if source is not None else Path(given).name if is_file else "", "The source", 200
        )
        if any(sign in self.source for sign in "/\\"):
            raise LabelError(
                "The source is a short text and no path, because the files of a label set are shared"
            )

    def of_rows(
        self,
        rows: Mapping[str, list[Any]],
        person: str | None,
        names: Mapping[str, str],
    ) -> list[str | None]:
        """The short name for each row. Names that are none stop everything before a line is written."""
        if person is None:
            return [self.by] * len(rows["start"])
        short: dict[str, str] = {}
        wrong = []
        for name in dict.fromkeys(name for name in rows["person"] if name is not None):
            try:
                short[name] = person_name(names.get(name, name))
            except LabelError:
                wrong.append(name)
        if wrong:
            raise LabelError(
                f"{len(wrong):,} names in the column {person!r} cannot be short names, such as {wrong[0]!r}. Short names have 1"
                f" to 20 letters from a to z, digits and -. Give each one: names={{{wrong[0]!r}: 'ab'}} in Python, or"
                f' --person-name "{wrong[0]}=ab"'
            )
        return [None if name is None else short[name] for name in rows["person"]]


# --- Reading the table ------------------------------------------------------------------------------------------


class _Table:
    """The file or table in DuckDB, which knows the many forms of a time."""

    def __init__(self, given: Any):
        #: Whether everything is text, as in CSV, so that the texts have to say what they are.
        self.is_text = False
        arrow = self._open(given)
        self.rows = arrow.num_rows
        self._con = duckdb.connect()
        self._con.execute("SET TimeZone = 'UTC'")
        self._con.execute("SET threads = 2")
        self._con.register("given", arrow)
        self._types = {row[0]: row[1] for row in self._con.execute("DESCRIBE given").fetchall()}

    def close(self) -> None:
        self._con.close()

    def _open(self, given: Any) -> pa.Table:
        if not isinstance(given, (str, Path)):
            from ..plugins.errors import PluginError
            from ..plugins.tables import table_of

            try:
                return table_of("labels", given).arrow
            except PluginError as error:
                raise LabelError(f"This cannot be imported. {error}") from None
        path = Path(given).expanduser()
        try:
            found = open_table(path)
            if found.format == "parquet":
                return pq.ParquetFile(path).read()
            if found.format == "arrow":
                return pa.ipc.open_file(path).read_all()
        except NotATable:
            raise LabelError(f"{path} is no table. Possible are CSV and Parquet") from None
        except UnusableTable as error:
            raise LabelError(f"{path}: {error}.") from None
        except LabelError:
            raise
        except ReaderError as error:
            raise LabelError(str(error)) from None
        except (OSError, pa.ArrowException) as error:
            raise LabelError(f"{path} cannot be read: {getattr(error, 'strerror', None) or error}") from None
        self.is_text = True
        return _read_csv(path, [name for name, _ in found.columns], found.csv)

    def _find(self, what: str, name: str | None) -> str | None:
        """The name as it stands in the file."""
        known = {column.lower(): column for column in reversed(self._types)}
        if name is None:
            return next((known[usual] for usual in _USUAL.get(what, ()) if usual in known), None)
        if name in self._types:
            return name
        if name.lower() in known:
            return known[name.lower()]
        raise LabelError(f"The file has no column {name!r}{suggest(name, list(self._types))}")

    def read(
        self,
        subject: Mapping[str, str | None],
        columns: Mapping[str, str],
        person: str | None,
        at: str | None,
        report: ImportReport,
    ) -> dict[str, list[Any]]:
        places = {what: self._find(what, subject.get(what)) for what in _USUAL}
        for what in ("start", "end"):
            if places[what] is None:
                raise LabelError(
                    f"There is no column with the {what} of each flight. Name it: {what}=... in Python, --{what} NAME in a"
                    f" command. The file has: {', '.join(self._types)}"
                )
        if places["aircraft"] is None and places["callsign"] is None:
            raise LabelError(
                "There is no column with the aircraft address or the callsign. Name one: aircraft=... or callsign=... in"
                f" Python, --aircraft NAME or --callsign NAME in a command. The file has: {', '.join(self._types)}"
            )
        wanted = {name: self._text(places[name]) for name in ("aircraft", "callsign", "track")}
        without_zone: list[str] = []
        for what in ("start", "end"):
            wanted[what] = f"({self._time(places[what], without_zone)}) // 1000"
        wanted["at"] = f"({self._time(self._find('at', at), without_zone)}) // 1000" if at else "NULL"
        wanted["person"] = self._text(self._find("person", person) if person else None)
        for name in columns:
            wanted[f"label:{name}"] = ident(self._find("label", name))
        if without_zone:
            report.notes.append(
                f"The times in {' and '.join(dict.fromkeys(without_zone))} name no zone and were read as UTC."
            )
        query = ", ".join(f"{sql} AS {ident(name)}" for name, sql in wanted.items())
        try:
            arrow = self._con.sql(f"SELECT {query} FROM given").to_arrow_table()
        except duckdb.Error as error:
            raise LabelError(f"The table cannot be read: {error}") from None
        self._note_other_addresses(arrow, places["aircraft"], report)
        return {name: arrow[name].to_pylist() for name in arrow.column_names}

    def _text(self, column: str | None) -> str:
        return "NULL::VARCHAR" if column is None else f"nullif(trim({ident(column)}::VARCHAR), '')"

    def _time(self, name: str, without_zone: list[str]) -> str:
        """Microseconds since 1970, null for what is no time."""
        column, type_ = ident(name), self._types[name]
        if type_.startswith("TIMESTAMP WITH TIME ZONE") or type_.startswith("TIMESTAMPTZ"):
            micros = f"epoch_us({column}::TIMESTAMPTZ)"
        elif type_.startswith("TIMESTAMP") or type_ == "DATE":
            without_zone.append(name)
            micros = f"epoch_us({column}::TIMESTAMP)"
        elif type_ == "VARCHAR" and not self._are_numbers(column):
            has_zone = f"regexp_matches(trim({column}), {literal(TIME_ZONE_PATTERN)})"
            if self._con.execute(
                f"SELECT count(*) FROM given WHERE trim({column}) <> '' AND NOT {has_zone}"
            ).fetchall()[0][0]:
                without_zone.append(name)
            micros = f"""epoch_us(CASE WHEN {has_zone} THEN try_cast({column} AS TIMESTAMPTZ)
                ELSE try_cast({column} AS TIMESTAMP) AT TIME ZONE 'UTC' END)"""
        else:
            unit = self._unit(column)
            micros = f"try_cast(round(try_cast({column} AS DOUBLE) * {EPOCH_UNITS[unit]!r}) AS BIGINT)"
        return f"CASE WHEN {micros} BETWEEN 1 AND 4102444800000000 THEN {micros} END"  # until the year 2100

    def _are_numbers(self, column: str) -> bool:
        return self._con.execute(
            f"SELECT coalesce(bool_and(try_cast({column} AS DOUBLE) IS NOT NULL), false) FROM given WHERE trim({column}) <> ''"
        ).fetchall()[0][0]

    def _unit(self, column: str) -> str:
        """Of numbers that count from 1970, from their size: right for the years 1980 to 2286."""
        ((largest,),) = self._con.execute(
            f"SELECT max(try_cast({column} AS DOUBLE)) FILTER (isfinite(try_cast({column} AS DOUBLE))) FROM given"
        ).fetchall()
        for unit, micros in EPOCH_UNITS.items():
            if largest is not None and 3.1e8 <= largest * micros / 1e6 < 1e10:
                return unit
        return "s"

    def _note_other_addresses(self, arrow: pa.Table, column: str | None, report: ImportReport) -> None:
        """Such as 40060 for 040060, which a spreadsheet makes."""
        if column is None:
            return
        self._con.register("found", arrow)
        ((wrong,),) = self._con.execute(
            "SELECT count(*) FROM found WHERE NOT regexp_full_match(lower(aircraft), '~?[0-9a-f]{6}')"
        ).fetchall()
        if wrong:
            report.notes.append(
                f"{wrong:,} rows have something in {column} that is no aircraft address of six hexadecimal digits. They were"
                " matched by callsign."
            )


def _read_csv(path: Path, names: list[str], format: Any) -> pa.Table:
    """Everything as text. No line is passed over in silence, because each one is somebody's work."""
    cells: list[list[str | None]] = [[] for _ in names]
    try:
        with (gzip.open if format.gzipped else open)(path, "rt", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=format.delimiter, strict=True)
            for number, row in enumerate(reader):
                if not row or (number == 0 and format.has_header):
                    continue
                if len(row) != len(names):
                    raise LabelError(
                        f"{path}, line {reader.line_num}: there are {len(row)} values for {len(names)} columns. Correct the"
                        " line. Nothing was imported"
                    )
                for column, cell in zip(cells, row, strict=True):
                    column.append(None if cell.strip() in _MISSING else cell)
    except UnicodeDecodeError:
        raise LabelError(f"{path} is not saved as UTF-8. Save it as UTF-8 and try again") from None
    except (csv.Error, OSError, EOFError) as error:
        raise LabelError(f"{path} cannot be read: {error}") from None
    return pa.table([pa.array(column, pa.string()) for column in cells], names=names)


# --- Into which column ------------------------------------------------------------------------------------------


class _Target:
    """A column of the set for a column of the file, and what the values there become here."""

    def __init__(
        self,
        set: LabelSet,
        raw: list[Any],
        name: str,
        title: str,
        values: Mapping[str, Any],
        is_text: bool,
    ):
        own = values.get(name)
        renamed = own if isinstance(own, Mapping) else values
        self._renamed = {str(old): new for old, new in renamed.items() if not isinstance(new, Mapping)}
        #: Type and content of the lines that have to be written first.
        self.definitions: list[tuple[str, dict[str, Any]]] = []
        cells = [self._cell(value) for value in raw]
        #: Ids of the values by every title that they ever had, so that a table can be imported again after a change.
        self._titles: dict[str, str] = {}
        known = set.columns
        id = title if title in known else column_id(title)
        if id in known:
            self.column = known[id]
            self._titles = _all_titles(set, id)
        else:
            kind, ordered = _kind_of(cells, is_text)
            line = set.new_column(title, kind, f"Imported from the column {name}"[:MAX_TEXT], ordered)
            self.definitions.append(("column", line))
            self.column = LabelColumn(line["column"], line["title"], kind, ordered=ordered)
        self.values: list[tuple[Any, str]] = self._convert(cells)

    def _cell(self, value: Any) -> Any:
        """Without spaces, renamed, and None for nothing."""
        if isinstance(value, str):
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                value = _list_of(value)
        if isinstance(value, list):
            items = [self._cell(item) for item in value]
            return [item for item in items if item is not None] or None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if self._renamed and value is not None and _word(value) in self._renamed:
            value = self._renamed[_word(value)]
        return None if value is None or value == "" else value

    def _convert(self, cells: list[Any]) -> list[tuple[Any, str]]:
        """Value and problem for each row. None without a problem: there is nothing in this row."""
        convert: Callable[[Any], Any] = {
            "choice": self._choice(cells),
            "choices": self._choice(cells),
            "yesno": _yesno,
            "number": _number,
            "text": _free_text,
        }[self.column.kind]
        if self.column.kind == "choices":
            single, ordered = convert, self.column.ordered

            def convert(value: Any) -> Any:
                found = [single(item) for item in (value if isinstance(value, list) else [value])]
                return found if ordered else list(dict.fromkeys(found))

        converted = []
        for cell in cells:
            try:
                converted.append((None if cell is None else convert(cell), ""))
            except ValueError as error:
                converted.append((None, str(error)))
        return converted

    def _choice(self, cells: list[Any]) -> Callable[[Any], str]:
        """Texts to ids. Unknown ones become new values, in the order of the alphabet. Two texts never become one value,
        unless they differ only in capitals and spaces."""
        if self.column.kind not in ("choice", "choices"):
            return str
        #: The value for each text: ids, all titles that somebody has given, and before all others those of now.
        known = self._titles | {_folded(value.title): value.id for value in self.column.values}
        known |= {value.id: value.id for value in self.column.values}
        titles = {value.id: value.title for value in self.column.values}
        found = {
            _word(item)
            for cell in cells
            for item in (cell if isinstance(cell, list) else [cell])
            if item is not None
        }
        ids: dict[str, str] = {}
        new: dict[str, str] = {}
        first: dict[str, str] = {}  # text for each id
        for text in sorted(found):
            if len(text) > MAX_TITLE:
                continue
            id = known.get(text) or known.get(_folded(text))
            if id is None:
                id = id_of(text)
                first.setdefault(id, titles.get(id, text))
                if id not in titles:
                    new.setdefault(id, text)
            other = first.setdefault(id, text)
            if _folded(other) != _folded(text):
                raise LabelError(
                    f'"{other}" and "{text}" would be the same value ({id}) in "{self.column.title}". If they mean the same,'
                    f' say so: values={{{text!r}: {other!r}}} in Python, or --value "{text}={other}" in a command. If not, give'
                    " one of them another name in the same way. Nothing was imported"
                )
            ids[text] = id
        if len(new) > _NEW_VALUES:
            raise LabelError(
                f'"{self.column.title}" would get {len(new):,} new values, such as "{next(iter(new.values()))}". Make a column of'
                " the kind text for them first"
            )
        self.definitions += [
            (
                "value",
                {
                    "column": self.column.id,
                    "value": id,
                    "title": text,
                    "color": None,
                    "key": None,
                    "retired": False,
                },
            )
            for id, text in new.items()
        ]

        def convert(value: Any) -> str:
            if isinstance(value, list):
                raise ValueError(f"several values for {self.column.id}, which takes one")
            if (id := ids.get(_word(value))) is None:
                raise ValueError(f"values longer than {MAX_TITLE} characters in {self.column.id}")
            return id

        return convert


def _all_titles(set: LabelSet, column: str) -> dict[str, str]:
    known = {value.id for value in set.columns[column].values}
    lines = [line.data for line in set._state.content.definitions if line.type == "value"]
    return {
        _folded(data["title"]): data["value"]
        for data in lines
        if data.get("column") == column and data.get("value") in known and isinstance(data.get("title"), str)
    }


def _folded(title: str) -> str:
    return unicodedata.normalize("NFC", " ".join(title.split()).casefold())


def _word(value: Any) -> str:
    """As a person would write it: 5 for 5.0, true for True."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _list_of(text: str) -> list[str] | str:
    """A list in a CSV file, as JSON or as DuckDB writes it: [a, b]."""
    try:
        found = json.loads(text)
        return [_word(item) for item in found] if isinstance(found, list) else text
    except ValueError:
        return [item.strip().strip("'\"") for item in text[1:-1].split(",")]


def _kind_of(cells: list[Any], is_text: bool) -> tuple[str, bool]:
    """The kind for a new column, and whether the order counts."""
    values = [cell for cell in cells if cell is not None]
    if not values:
        return "text", False
    if any(isinstance(value, list) for value in values):
        return "choices", True
    if all(isinstance(value, bool) for value in values):
        return "yesno", False
    if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values):
        return "number", False
    words = {_word(value) for value in values}
    if is_text:
        if {word.lower() for word in words} <= {*_YES, *_NO}:
            return "yesno", False
        if all(_is_number(word) for word in words):
            return "number", False
    return ("choice" if len(words) <= _CHOICES and max(map(len, words)) <= MAX_TITLE else "text"), False


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


def _yesno(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = _word(value).lower()
    if word in (*_YES, "1"):
        return True
    if word in (*_NO, "0"):
        return False
    raise ValueError("neither yes nor no")


def _number(value: Any) -> float | int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or isinstance(value, bool):
        raise ValueError("no number")
    return int(number) if number.is_integer() and abs(number) < 2**53 else number


def _free_text(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False) if isinstance(value, list) else _word(value)
    try:
        return checked_text(text, "")
    except LabelError:
        raise ValueError(
            f"texts longer than {MAX_TEXT:,} characters, or with signs that no file takes"
        ) from None


# --- Labels -----------------------------------------------------------------------------------------------------


def _subjects(rows: Mapping[str, list[Any]]) -> list[Subject | str]:
    """What each row is about, or why nobody can say it."""
    found: list[Subject | str] = []
    names = (rows[name] for name in ("aircraft", "track", "callsign", "start", "end"))
    for aircraft, track, callsign, start, end in zip(*names, strict=True):
        aircraft = aircraft and aircraft.lower()
        if aircraft and not (
            len(aircraft.removeprefix("~")) == 6 and _is_hexadecimal(aircraft.removeprefix("~"))
        ):
            aircraft = None
        if start is None or end is None:
            found.append("rows without a start or end that can be read")
        elif end < start:
            found.append("rows that end before they start")
        elif not (aircraft or callsign):
            found.append("rows without an aircraft address and without a callsign")
        else:
            found.append((aircraft or None, track, callsign, start, end))
    return found


def _is_hexadecimal(text: str) -> bool:
    return all(sign in "0123456789abcdef" for sign in text)


def _new_labels(
    set: LabelSet,
    target: _Target,
    rows: Mapping[str, list[Any]],
    subjects: Sequence[Subject | str],
    judges: Sequence[str | None],
    judge: _Judge,
    now: int,
    report: ImportReport,
) -> list[tuple[str, dict[str, Any]]]:
    column = target.column
    values = {value.id for value in column.values}
    values |= {line["value"] for type, line in target.definitions if type == "value"}
    left_out: Counter[str] = Counter()
    chosen: dict[tuple[str, Subject], tuple[tuple[int, int], int | None, Any, Any]] = {}
    for number, (subject, person, at, (value, problem)) in enumerate(
        zip(subjects, judges, rows["at"], target.values, strict=True)
    ):
        if isinstance(subject, str) or person is None:
            continue
        if problem or value is None:
            left_out[problem or "nothing in the column"] += 1
            continue
        same = same_of(column, value, values)
        order = (at if at is not None else -1, number)
        if (before := chosen.get((person, subject))) is not None:
            left_out["the same flight again in the file, of which the last row counts"] += 1
            if before[0] > order:
                continue
        chosen[person, subject] = order, at, value, same
    index = set._state.content.index.get(column.id) or Index()
    standing = _standing_imports(set, index, judge)
    counts: Counter[Any] = Counter()
    lines, without_time, below = [], 0, 0
    for (person, subject), (_, at, value, same) in chosen.items():
        known = standing.get((person, subject))
        if known is not None and known.same == same:
            report.known += 1
        else:
            moment, earliest = now if at is None else at, 0 if known is None else known.at // 1000 + 1
            if at is None:
                own = _said_here(index, person, subject) if judge.how == "import" else []
                latest = min((label.at // 1000 - 1 for label in own), default=now)
                if latest < earliest or any(_settles(label, subject) for label in own):
                    left_out["labels that the same person has given here for this flight, which stay"] += 1
                    continue
                without_time += 1
                below += bool(own)
                moment = min(moment, latest)
            moment = max(moment, earliest)
            id = _id(person, judge.rule, column.id, subject, value, known.id if known else "")
            line = _label(
                moment, person, subject, column.id, value, judge.how, None, source=judge.source, id=id
            )
            lines.append((person, line))
            report.new += 1
        counts.update(value if isinstance(value, list) else [value])
    if without_time and any(at is not None for at in rows["at"]):
        report.notes.append(
            f"{without_time:,} new labels in {column.id} have no time of labelling in the file, so they have that of the import."
        )
    if below:
        report.notes.append(
            f"{below:,} new labels in {column.id} share time with something that the same person has said here. That stays: the"
            " new ones count only for the rest of the time."
        )
    report.labels[column.id] = dict(counts.most_common())
    for reason, number in left_out.most_common():
        report.left_out[f"{column.id}: {reason}"] = number
    return lines


def _standing_imports(set: LabelSet, index: Index, judge: _Judge) -> dict[tuple[str, Subject], Label]:
    """What stands now from imports, for each person and subject. Of rules only the labels of this one."""
    found: dict[tuple[str, Subject], Label] = {}
    lines = set._state.content.lines
    for label in index:
        if label.how != judge.how or (judge.rule and lines[label.id].data.get("from") != judge.rule):
            continue
        key = (label.by, label.subject)
        if key not in found or found[key].order < label.order:
            found[key] = label
    return found


def _said_here(index: Index, person: str, subject: Subject) -> list[Label]:
    """What the person has said here, and not in a file, about flights that share time with the row."""
    aircraft, track, callsign, start, end = subject
    near: list[Label] = list(index.by_aircraft.get(aircraft, ())) if aircraft else []
    if key := other_key(callsign, track):
        near += index.others.get(key, ())
        if not aircraft:
            near += index.addressed(key)
    return [
        label
        for label in near
        if label.by == person
        and label.how in ("hand", "check", "decision")
        and label.start <= end
        and label.end >= start
    ]


def _settles(label: Label, subject: Subject) -> bool:
    """Whether nothing is left that the row could say: the label is for this flight, or it is a decision, against which every
    other opinion speaks, however old it is."""
    return fits(*subject[3:], label.start, label.end) or label.how == "decision"


def _id(person: str, rule: str, column: str, subject: Subject, value: Any, replaced: str) -> str:
    """The same for the same label, so that two imports of one file, also on two computers, add it once."""
    text = json.dumps([person, rule, column, *subject, value, replaced])
    return hashlib.sha256(text.encode()).hexdigest()[:20]
