"""What a label set consists of: columns, their values, and the lines of its files."""

from __future__ import annotations

import datetime as dt
import gc
import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from ..disk import is_device
from ..sources.base import ReaderError

Kind = Literal["choice", "choices", "yesno", "number", "text"]
KINDS: tuple[str, ...] = get_args(Kind)
#: Kinds whose value for a whole flight also holds for a piece of it. A route or a number does not.
INHERITED = ("choice", "yesno")
#: Who said so: a person here, one who saw what others said, one who settled a disagreement, one who judged elsewhere; or a rule.
How = Literal["hand", "check", "decision", "import", "rule"]
HOWS: tuple[str, ...] = get_args(How)

MAX_TITLE, MAX_TEXT = 80, 2_000
_MAX_ID = 60
_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
_MICROSECOND = dt.timedelta(microseconds=1)
#: Until the year 2200, in milliseconds since 1970. No clock that is only a little wrong says anything else.
END_OF_TIME = 7_258_118_400_000
_PERSON = re.compile(r"[a-z0-9-]{1,20}")
#: The sign of a number is no line between two words: -1 and 1 are often opposite classes.
_PLAIN = re.compile(r"(?!-[0-9])[a-z0-9 _äöüß-]*")
_COLUMN_ID = re.compile(r"[a-z0-9-]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_COLOR = re.compile(r"#[0-9a-f]{6}")
#: Endings that the columns of ``LabelSet.wide`` have beside the value.
ENDINGS = ("agreement", "people", "carried")


class LabelError(ReaderError):
    """Why something with labels is not possible, in words for the user."""

    def __init__(self, text: str):
        super().__init__(writable_text(text))  # it often repeats what somebody has given


class NotSaved(LabelError):
    """The labels are right, but the disk or another program is in the way. ``__cause__`` is the error of the system, None
    if another program does not come to an end."""


@dataclass(frozen=True)
class LabelValue:
    """One of the values of a column. ``retired``: it cannot be chosen any more, but labels with it still count."""

    id: str
    title: str
    #: "#rrggbb" or a name of the palette, None: chosen by whoever draws it.
    color: str | None = None
    key: str | None = None
    retired: bool = False


@dataclass(frozen=True)
class LabelColumn:
    """What people say about each flight. ``labels`` and ``people`` count the lines, also those that others have replaced."""

    id: str
    title: str
    kind: Kind
    description: str = ""
    #: Of ``choices``: whether the order of the values counts.
    ordered: bool = False
    unit: str = ""
    hidden: bool = False
    values: list[LabelValue] = field(default_factory=list)
    labels: int = 0
    people: dict[str, int] = field(default_factory=dict)

    @property
    def name(self) -> str:
        """In tables, where "-" would need quotes."""
        return self.id.replace("-", "_")

    def value(self, id: str) -> LabelValue | None:
        return next((value for value in self.values if value.id == id), None)

    def titles(self) -> dict[str, str]:
        return {value.id: value.title for value in self.values}


class Line:
    """One line of a file that could be read. ``text`` is the line as it stands there."""

    __slots__ = ("text", "id", "at", "by", "type", "_data")

    def __init__(self, text: str, id: str, at: int, by: str, data: dict[str, Any]):
        self.text = text
        self.id = id
        #: Microseconds since 1970.
        self.at = at
        self.by = by
        #: None for a label of a whole flight.
        self.type: Any = data.get("type")
        self._data: dict[str, Any] | None = data

    @property
    def data(self) -> dict[str, Any]:
        return json.loads(self.text) if self._data is None else self._data

    def forget(self) -> None:
        """Keep only the text. Of a hundred thousand lines the rest would take 100 MB."""
        self._data = None


class Label:
    """A label that counts, ready for being compared: times in whole milliseconds since 1970."""

    __slots__ = (
        *("order", "id", "at", "by", "aircraft", "track", "callsign", "start", "end"),
        *("value", "same", "how", "over", "blind"),
    )

    def __init__(self, line: Line, data: dict[str, Any], subject: Subject, value: Any, same: Any, how: str):
        self.id, self.at, self.by = line.id, line.at, line.by
        #: The later one of two is the larger one.
        self.order = (line.at, line.id)
        self.aircraft, self.track, self.callsign, self.start, self.end = subject
        #: As in the file, None if it takes back an older one.
        self.value = value
        #: Equal for values that mean the same.
        self.same = same
        self.how = how
        #: Of a decision: ids of the labels that it settles.
        self.over: tuple[str, ...] = tuple(data.get("over") or ()) if how == "decision" else ()
        self.blind = data.get("seen") == []

    @property
    def subject(self) -> Subject:
        return self.aircraft, self.track, self.callsign, self.start, self.end


#: Aircraft address, track key, callsign, start and end. What a label is about, whatever number the flight has.
Subject = tuple[str | None, str | None, str | None, int, int]


class Damaged(ValueError):
    """This is not a line of a label set, or only a part of one."""


def read_line(text: str) -> Line:
    try:
        data = _decode(text)
    except (ValueError, RecursionError):
        raise Damaged from None
    if type(data) is not dict:
        raise Damaged
    id, by = data.get("id"), data.get("by")
    if type(id) is not str or not id or type(by) is not str or not _PERSON.fullmatch(by):
        raise Damaged
    if ("\\ud" in text or "\\uD" in text) and not _is_text(json.dumps(data, ensure_ascii=False)):
        raise Damaged  # half of an emoji, which no table and no page can show
    return Line(text, id, _micros(data.get("at")), by, data)


def _is_text(text: str) -> bool:
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


def _no_constant(name: str) -> None:
    raise ValueError(name)


#: One for all lines, because making it takes as long as reading a line.
_decode = json.JSONDecoder(parse_constant=_no_constant).decode


def _micros(value: Any) -> int:
    """A time of a file. One without a zone is UTC. A time with which nobody can go on counting is none."""
    try:
        moment = dt.datetime.fromisoformat(value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=dt.UTC)
        micros = (moment - _EPOCH) // _MICROSECOND
    except (TypeError, ValueError, OverflowError):
        raise Damaged from None
    if not 0 <= micros < END_OF_TIME * 1000:
        raise Damaged
    return micros


def subject_of(data: dict[str, Any]) -> Subject:
    """Raises ``Damaged`` if nobody can say what the label is about."""
    names = data.get("aircraft") or None, data.get("track") or None, data.get("callsign") or None
    for name in names:
        if name is not None and type(name) is not str:
            raise Damaged
    if names[0] is not None:
        names = (names[0].lower(), *names[1:])
    start, end = _micros(data.get("start")) // 1000, _micros(data.get("end")) // 1000
    if end < start or names == (None, None, None):
        raise Damaged
    return (*names, start, end)


def writable_text(text: str) -> str:
    """Without halves of characters, which no file, no table and no page can take."""
    return text.encode("utf-8", "replace").decode()


def one_line(text: str) -> str:
    """Something from a file for a title or a message, without signs that would change the line or the terminal."""
    return " ".join(_CONTROL.sub(" ", writable_text(text)).split())


def is_column_id(id: Any) -> bool:
    """Whether it can be the id of a column, which stands in names of tables, of files and in queries."""
    return type(id) is str and _COLUMN_ID.fullmatch(id) is not None


def is_value_id(id: Any) -> bool:
    return type(id) is str and id != "" and not _CONTROL.search(id)


def write_line(data: dict[str, Any]) -> str:
    """Letters stay as they are, so that people can read the files."""
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def canonical(line: Line) -> str:
    """The same for lines that say the same with other spaces or in another order."""
    return json.dumps(line.data, sort_keys=True)


def time_text(millis: int) -> str:
    """``2026-12-30T19:00:00.123Z``"""
    moment = _EPOCH + dt.timedelta(milliseconds=millis)
    return moment.replace(tzinfo=None).isoformat(timespec="milliseconds") + "Z"


def moment_of(micros: int) -> dt.datetime:
    return _EPOCH + dt.timedelta(microseconds=micros)


@contextmanager
def without_pauses() -> Iterator[None]:
    """Python looks again and again through all objects for those that nobody needs. While hundreds of thousands are made
    that stay, this takes a third of the time and finds nothing."""
    was_on = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_on:
            gc.enable()


# --- Names ------------------------------------------------------------------------------------------------------


def id_of(title: str) -> str:
    """The id for a new column, value or set. Two people who think of the same title mean the same thing."""
    text = unicodedata.normalize("NFC", " ".join(title.split())).lower()
    id = re.sub(r"[^a-z0-9]+", "-", text.translate(_UMLAUTS)).strip("-")
    if not id or len(id) > _MAX_ID or not _PLAIN.fullmatch(text):
        digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:6]
        id = f"{id[:_MAX_ID].rstrip('-')}-{digest}".lstrip("-")
    return id


def column_id(title: str) -> str:
    """Its name stands beside the columns of recordings and exports, and must not take the place of one."""
    id = id_of(title)
    taken = {name.lower() for name in _taken_names()}
    if id.replace("-", "_") in taken or id.endswith(tuple(f"-{ending}" for ending in ENDINGS)):
        id += "-label"
    return id


def _taken_names() -> frozenset[str]:
    from ..dataset import RESERVED_COLUMNS
    from ..exports.columns import FLIGHTS, POINTS, TRAFFIC

    return RESERVED_COLUMNS | {*FLIGHTS, *POINTS, *TRAFFIC}


def person_name(text: Any) -> str:
    """The short name in the form in which it stands in the files."""
    name = text.strip().lower() if isinstance(text, str) else ""
    if not _PERSON.fullmatch(name) or is_device(name):
        raise LabelError(
            f"{text!r} cannot be your short name: use 1 to 20 letters from a to z, digits and -. Initials or a number are"
            " enough, because the files are shared"
        )
    return name


def checked_text(text: Any, what: str, most: int = MAX_TEXT) -> str:
    if not isinstance(text, str):
        raise LabelError(f"{what} must be a text, not {text!r}")
    try:
        text.encode()
    except UnicodeEncodeError:
        raise LabelError(f"{what} has a character that cannot be written into a file") from None
    text = text.strip()
    if len(text) > most:
        raise LabelError(f"{what} can have at most {most:,} characters, not {len(text):,}")
    return text


def checked_title(text: Any, what: str) -> str:
    title = " ".join(checked_text(text, what, MAX_TITLE).split())
    if not title:
        raise LabelError(f"{what} is missing")
    return title


def checked_color(color: Any) -> str | None:
    if color is None or color == "":
        return None
    from .. import style

    text = color.strip() if isinstance(color, str) else color
    names = tuple(style.load().values["palette"])
    if isinstance(text, str) and (_COLOR.fullmatch(text.lower()) or text in names):
        return text.lower() if text.startswith("#") else text
    raise LabelError(
        f'{color!r} is not a colour: write # and six digits from 0 to f, such as "#338ced", or one of {", ".join(names)}'
    )


# --- Values -----------------------------------------------------------------------------------------------------


def same_of(column: LabelColumn, value: Any, known: frozenset[str] | set[str]) -> Any:
    """What two labels have in common if they mean the same. Raises ``ValueError`` with the reason if the value does not
    fit the column. ``known``: ids of its values."""
    if value is None:
        return None
    kind = column.kind
    if kind == "choice":
        if type(value) is not str:
            raise ValueError("kind")
        if value not in known:
            raise ValueError("value")
        return value
    if kind == "choices":
        if type(value) is not list or not value or not all(type(item) is str for item in value):
            raise ValueError("kind")
        if not known.issuperset(value):
            raise ValueError("value")
        if len(set(value)) != len(value) and not column.ordered:
            raise ValueError("kind")
        return tuple(value) if column.ordered else frozenset(value)
    if kind == "yesno":
        if type(value) is not bool:
            raise ValueError("kind")
        return value
    if kind == "number":
        if type(value) not in (int, float):
            raise ValueError("kind")
        try:
            number = float(value)
        except OverflowError:
            raise ValueError("kind") from None
        if not math.isfinite(number):
            raise ValueError("kind")
        return number
    if type(value) is not str or not value.strip():
        raise ValueError("kind")
    return value.strip()


def checked_value(column: LabelColumn, value: Any, retired: bool = False) -> Any:
    """What stands in the file for a value that somebody gives, None for taking it back. ``retired`` ones are refused
    unless they are allowed."""
    if value is None or (isinstance(value, (list, tuple, str)) and not value):
        return None
    if column.kind == "choices" and isinstance(value, (list, tuple)):
        value = list(value)
    if column.kind == "text":
        value = checked_text(value, column.title) or None
    try:
        same_of(column, value, {known.id for known in column.values})
    except ValueError as error:
        if str(error) == "value":
            known = ", ".join(known.id for known in column.values if not known.retired) or "none yet"
            raise LabelError(f'"{column.title}" has no value {_shown(value)}. It has: {known}') from None
        raise LabelError(f'"{column.title}" needs {_NEEDS[column.kind]}, not {_shown(value)}') from None
    if not retired:
        for id in value if column.kind == "choices" else [value]:
            known = column.value(id) if column.kind in ("choice", "choices") else None
            if known and known.retired:
                raise LabelError(
                    f'The value "{known.title}" of "{column.title}" is retired. Choose another one'
                )
    if column.kind == "number":  # the file says what the tables can say
        number = float(value)
        return int(number) if number.is_integer() and abs(number) < 2**53 else number
    return value


def _shown(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 80 else f"{text[:80]}..."


_NEEDS = {
    "choice": "the id of one value",
    "choices": "a list of different values",
    "yesno": "true or false",
    "number": "a number",
    "text": "a text",
}
