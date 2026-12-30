"""What the lines of a label set mean together: a union by id, in which neither the order of the files nor that of the lines
matters. Nothing is dropped in silence: what does not count is kept and named."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Any

from .model import (
    HOWS,
    KINDS,
    Damaged,
    Label,
    LabelColumn,
    LabelValue,
    Line,
    canonical,
    is_column_id,
    is_value_id,
    one_line,
    same_of,
    subject_of,
    without_pauses,
)

#: What a line for a column and one for a value can set, with the types.
_COLUMN = {"title": str, "description": str, "ordered": bool, "unit": str, "hidden": bool}
_VALUE = {"title": str, "color": (str, type(None)), "key": (str, type(None)), "retired": bool}
#: Types of lines that make columns and values, and not labels.
_DEFINES = ("column", "value")
_DAY_US = 86_400_000_000

#: The callsign of a label or flight, or its track key if it has none.
OtherKey = tuple[str, str]


def other_key(callsign: str | None, track: str | None) -> OtherKey | None:
    """How a label finds a flight if one of them has no aircraft address."""
    return ("callsign", callsign) if callsign else ("track", track) if track else None


class Index:
    """The labels of one column that count, by what they are about. Never changed, so whoever has it can go on reading."""

    def __init__(self) -> None:
        self.by_aircraft: dict[str, list[Label]] = {}
        #: Labels without an address.
        self.others: dict[OtherKey, list[Label]] = {}
        #: Labels with an address, for flights without one. Made when somebody needs it.
        self._addressed: dict[OtherKey, list[Label]] | None = None

    def add(self, label: Label) -> None:
        if label.aircraft is not None:
            self.by_aircraft.setdefault(label.aircraft, []).append(label)
        elif key := other_key(label.callsign, label.track):
            self.others.setdefault(key, []).append(label)

    def with_labels(self, labels: Iterable[Label]) -> Index:
        added = Index()
        for label in labels:
            added.add(label)
        new = Index()
        # Each list that grows is copied once: a training aircraft can have ten thousands of labels.
        new.by_aircraft = self.by_aircraft | _joined(self.by_aircraft, added.by_aircraft)
        new.others = self.others | _joined(self.others, added.others)
        return new

    def addressed(self, key: OtherKey) -> list[Label]:
        if self._addressed is None:
            found: dict[OtherKey, list[Label]] = {}
            for labels in self.by_aircraft.values():
                for label in labels:
                    if other := other_key(label.callsign, label.track):
                        found.setdefault(other, []).append(label)
            self._addressed = found
        return self._addressed.get(key, [])

    def without_address(self) -> Iterator[Label]:
        for labels in self.others.values():
            yield from labels

    def __iter__(self) -> Iterator[Label]:
        for labels in self.by_aircraft.values():
            yield from labels
        yield from self.without_address()


def _joined(known: dict[Any, list[Label]], added: dict[Any, list[Label]]) -> dict[Any, list[Label]]:
    return {key: [*known.get(key, ()), *labels] for key, labels in added.items()}


@dataclass(frozen=True)
class Content:
    """Everything that a set held at one moment."""

    #: By id. Of two lines with one id the other one is in ``others``.
    lines: dict[str, Line]
    others: tuple[Line, ...]
    #: Those that make columns and values.
    definitions: tuple[Line, ...]
    columns: dict[str, LabelColumn]
    index: dict[str, Index]
    #: Labels that do not count, for example because somebody has used a value that nobody has defined.
    unused: tuple[Line, ...]
    problems: tuple[str, ...]
    #: Microseconds since 1970 of the newest line.
    newest: int

    def __iter__(self):
        """Every line, also those that do not count."""
        yield from self.lines.values()
        yield from self.others


@without_pauses()
def content_of(lines: Iterable[Line]) -> Content:
    known: dict[str, Line] = {}
    others: dict[str, dict[str, Line]] = {}
    for line in lines:
        if (other := known.setdefault(line.id, line)) is line or other.text == line.text:
            continue
        one, two = canonical(other), canonical(line)
        if one != two:  # one id with different contents: the earlier one counts, in every order of the files
            others.setdefault(line.id, {}).update({one: other, two: line})
    for id, contents in others.items():
        first = min(contents, key=lambda text: (contents[text].at, text))
        known[id] = contents.pop(first)
    definitions = tuple(line for line in known.values() if line.type in _DEFINES)
    columns = _columns(definitions)
    index = {id: Index() for id in columns}
    counts: dict[str, Counter[str]] = {id: Counter() for id in columns}
    reader = _Reader(columns)
    unused = []
    for line in known.values():
        if line.type is None and (read := reader.read(line)):
            id, label = read
            index[id].add(label)
            counts[id][line.by] += 1
        elif line.type not in _DEFINES:
            unused.append(line)
        line.forget()
    columns = {id: _counted(column, counts[id]) for id, column in columns.items()}
    left = tuple(line for contents in others.values() for line in contents.values())
    problems = tuple(_problems(reader.reasons, unused, len(others), known.values()))
    newest = max((line.at for line in known.values()), default=0)
    return Content(known, left, definitions, columns, index, tuple(unused), problems, newest)


#: Labels that are new, by column.
Found = dict[str, list[Label]]


def with_lines(content: Content, lines: Iterable[Line]) -> tuple[Content, Found] | None:
    """The same with a few more lines, quickly, and the labels that count since then. None if only ``content_of`` can say
    what they change."""
    known, new = dict(content.lines), []
    for line in lines:
        if (other := known.setdefault(line.id, line)) is line:
            new.append(line)
        elif other.text != line.text:
            return None
    if any(line.type not in (None, *_DEFINES) for line in new):
        return None
    limit = _tomorrow()
    # After one line of a clock that was wrong all others are from the future too, and labelling must not become slow.
    is_late = any(line.at > limit for line in new)
    labels = [line for line in new if line.type is None]
    definitions, columns, index = content.definitions, content.columns, dict(content.index)
    unused, problems = content.unused, content.problems
    if len(labels) < len(new):
        definitions = (*definitions, *(line for line in new if line.type is not None))
        columns = _columns(definitions)
        for id, before in content.columns.items():
            if (columns[id].kind, columns[id].ordered) != (before.kind, before.ordered):
                return None  # its labels mean something else now
            columns[id] = _counted(columns[id], Counter(before.people))
    if len(labels) < len(new) or is_late:
        labels += [line for line in unused if line.type is None]  # perhaps they have only waited for this
    reader, found, left = _Reader(columns), {}, []
    for line in labels:
        if read := reader.read(line):
            found.setdefault(read[0], []).append(read[1])
        else:
            left.append(line)
        line.forget()
    if definitions is not content.definitions or is_late:
        unused = (*(line for line in unused if line.type is not None), *left)
        double = len({line.id for line in content.others})
        problems = tuple(_problems(reader.reasons, unused, double, known.values()))
    elif left:
        return None
    columns = dict(columns)
    for id in columns:
        index.setdefault(id, Index())
    for id, added in found.items():
        index[id] = index[id].with_labels(added)
        columns[id] = _counted(
            columns[id], Counter(columns[id].people) + Counter(label.by for label in added)
        )
    newest = max([content.newest, *(line.at for line in new)])
    return Content(known, content.others, definitions, columns, index, tuple(unused), problems, newest), found


def _counted(column: LabelColumn, people: Counter[str]) -> LabelColumn:
    return replace(column, labels=people.total(), people=dict(sorted(people.items())))


class _Reader:
    """Makes labels of lines, and remembers why some cannot be used."""

    def __init__(self, columns: dict[str, LabelColumn]):
        self._columns = columns
        self._values = {id: {value.id for value in column.values} for id, column in columns.items()}
        #: Texts that are the same are the same object, which makes a large set much smaller.
        self._texts: dict[Any, Any] = {}
        self.reasons: Counter[tuple[str, str]] = Counter()

    def read(self, line: Line) -> tuple[str, Label] | None:
        """The column and the label."""
        data = line.data
        id, value, how = data.get("column"), data.get("value"), data.get("how")
        column = self._columns.get(id) if type(id) is str else None
        if column is None:
            self.reasons["column", str(id)[:80]] += 1
            return None
        if type(how) is not str or how not in HOWS:
            self.reasons["how", str(how)[:80]] += 1
            return None
        if how == "decision" and not _are_texts(data.get("over") or ()):
            self.reasons["form", id] += 1
            return None
        try:
            same = same_of(column, value, self._values[id])
            subject = subject_of(data)
        except Damaged:
            self.reasons["subject", id] += 1
            return None
        except ValueError as error:
            self.reasons[str(error), id] += 1
            return None
        share = self._texts.setdefault
        aircraft, track, callsign, start, end = subject
        subject = share(aircraft, aircraft), share(track, track), share(callsign, callsign), start, end
        return id, Label(line, data, subject, value, same, share(how, how))


def _are_texts(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(type(item) is str for item in value)


# --- Columns and values -----------------------------------------------------------------------------------------


def _columns(lines: Iterable[Line]) -> dict[str, LabelColumn]:
    """In the order in which they were made. For each property the newest line counts that names it."""
    made: dict[str, dict[str, Any]] = {}
    values: dict[tuple[str, str], dict[str, Any]] = {}
    kinds: dict[str, str] = {}
    for line in sorted(lines, key=lambda line: (line.at, line.id)):
        data = line.data
        column, value = data.get("column"), data.get("value")
        if not is_column_id(column):
            continue  # named in ``_problems``
        if line.type == "value":
            if is_value_id(value):
                _set(values.setdefault((column, value), {}), data, _VALUE)
        elif column in kinds:
            _set(made[column], data, _COLUMN)
        elif data.get("kind") in KINDS:  # a line before the first one with a kind only waits for it
            kinds[column] = data["kind"]
            _set(made.setdefault(column, {}), data, _COLUMN)
        else:
            _set(made.setdefault(column, {}), data, _COLUMN)
    found = {}
    for id, kind in kinds.items():
        given = {name: value for name, value in made[id].items() if name != "title"}
        of_column = [
            LabelValue(value, **{"title": value, **properties})
            for (column, value), properties in values.items()
            if column == id and kind in ("choice", "choices")
        ]
        found[id] = LabelColumn(id, made[id].get("title") or id, kind, values=of_column, **given)
    return found


def _set(known: dict[str, Any], data: dict[str, Any], names: dict[str, Any]) -> None:
    for name, type_ in names.items():
        if name in data and isinstance(value := data[name], type_):
            if name in ("title", "unit"):
                value = one_line(value)
            if value or name != "title":
                known[name] = value


# --- What does not count ----------------------------------------------------------------------------------------


def _problems(
    reasons: Counter[tuple[str, str]], unused: list[Line], double: int, lines: Collection[Line]
) -> Iterator[str]:
    texts = {
        "column": '[is|are] in the column "{}", which nobody has made in this set',
        "how": '[says|say] "{}" about how [it was|they were] given, which this version does not know',
        "value": 'in the column "{}" [has|have] a value that nobody has made in this set',
        "kind": 'in the column "{}" [has|have] a value of another kind',
        "form": 'in the column "{}" [is a decision that does|are decisions that do] not say over what',
        "subject": 'in the column "{}" [does|do] not say which flight [it is|they are] about',
    }
    kept = "[It is|They are] kept and [does|do] not count."
    for (reason, name), number in sorted(reasons.items()):
        yield _say(number, f"[label|labels] {texts[reason]}. {kept}", name)
    if strange := sum(line.type in _DEFINES and not _has_ids(line.data) for line in lines):
        yield _say(
            strange,
            "[line|lines] about columns and values cannot be used, because an id has signs that no id can have. Ids of"
            f" columns have only a to z, digits and -. {kept}",
        )
    if others := Counter(str(line.type)[:80] for line in unused if line.type is not None):
        yield _say(
            others.total(),
            f"[line is|lines are] of a kind that this version does not know ({{}}). {kept} A newer version of visualizAIR may"
            " use [it|them].",
            ", ".join(sorted(others)),
        )
    if double:
        yield _say(
            double,
            "[id stands|ids stand] for different lines, for example because two people have imported the same file, or because"
            " somebody has changed a file by hand. The earliest line of each counts.",
        )
    limit = _tomorrow()
    if late := sum(line.at > limit for line in lines):
        yield _say(
            late,
            "[line is|lines are] from the future, so the clock of a computer was wrong. [It counts|They count], and newer ones"
            " replace [it|them] all the same.",
        )


def _has_ids(data: dict[str, Any]) -> bool:
    return is_column_id(data.get("column")) and (data["type"] == "column" or is_value_id(data.get("value")))


def _say(number: int, text: str, name: str = "") -> str:
    """``[line is|lines are]`` becomes the one that goes with the number, and ``{}`` the name."""
    chosen = re.sub(r"\[([^|]*)\|([^]]*)\]", lambda found: found[1 if number == 1 else 2], text)
    return f"{number:,} {chosen}".replace("{}", one_line(name))


def _tomorrow() -> int:
    return int(dt.datetime.now(dt.UTC).timestamp() * 1e6) + _DAY_US
