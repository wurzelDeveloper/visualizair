"""Two copies of a label set become one. Reading would do the same with all files in one folder; here it is written."""

from __future__ import annotations

import hashlib
import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import files, places
from .content import Content
from .model import LabelError, Line, canonical, column_id, write_line

if TYPE_CHECKING:
    from .labelset import LabelSet


@dataclass
class MergeReport:
    #: New labels by column, and by person.
    labels: dict[str, int] = field(default_factory=dict)
    people: dict[str, int] = field(default_factory=dict)
    #: Ids of columns and values that were not known here: "rules", "rules: vfr".
    columns: list[str] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    #: Lines that change titles, colours and the like, and lines of a kind that this version does not know.
    changes: int = 0
    others: int = 0
    #: "rules: vfr is "VFR" there and "Visual" here"
    titles: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        total = sum(self.labels.values())
        if not (total or self.columns or self.values or self.changes or self.others):
            lines = ["Nothing new: everything was there already"]
        else:
            lines = ["1 new label" if total == 1 else f"{total:,} new labels"]
            lines += [f"  {name}: {number:,}" for name, number in self.labels.items()]
            if self.people:
                lines.append(
                    f"  from {', '.join(f'{name} {number:,}' for name, number in self.people.items())}"
                )
            for what, names in (("New columns", self.columns), ("New values", self.values)):
                if names:
                    lines.append(f"{what}: {', '.join(names)}")
            if self.changes:
                lines.append(f"{self.changes:,} lines about columns and values")
            if self.others:
                lines.append(f"{self.others:,} lines that this version does not know")
        lines += [f"Two titles: {text}" for text in self.titles]
        lines += [f"Note: {note}" for note in self.notes]
        return "\n".join(lines)


def merge(
    into: LabelSet, given: LabelSet | str | os.PathLike[str], rename: Mapping[str, str], other_set: bool
) -> MergeReport:
    source = places.open_set(given) if isinstance(given, (str, os.PathLike)) else given
    if source.folder.resolve() == into.folder.resolve():
        raise LabelError("These are two names of the same label set, so there is nothing to merge")
    for one in (into, source):
        if one.anonymous:
            raise LabelError(
                f"{one.folder} is an export without names. It cannot be merged, because nobody could tell which opinions are"
                " from the same person, and one would count twice"
            )
    there = source.state()
    if files.CLOSED in there.stats:
        why = next(files.problems_of_folder(source.folder, there.stats))
        raise LabelError(f"The other copy cannot be merged. {why}")
    lines = {name: list(file.lines) for name, file in source._files.items()}
    names = _checked_names(rename, there.content)
    if names:
        lines = {name: [_renamed(line, names) for line in own] for name, own in lines.items()}
    with into._writing():
        here = into._state.content
        _check_id(into, source, there.content, other_set)
        _check_kinds(here, there.content, names)
        ids = {line.id for own in lines.values() for line in own}
        known: dict[str, list[Line]] = {}
        for line in here:
            if line.id in ids:
                known.setdefault(line.id, []).append(line)
        missing: dict[str, list[Line]] = {}
        for name, own in sorted(lines.items()):
            for line in own:
                same = known.setdefault(line.id, [])
                if not any(_says_the_same(line, other) for other in same):
                    same.append(line)
                    missing.setdefault(name, []).append(line)
        report = _report(here, there.content, names, [line for own in missing.values() for line in own])
        if missing:
            into._append_texts({name: [line.text for line in own] for name, own in missing.items()})
    report.notes += [f"In the other copy, {text}" for text in source.problems_of_files()]
    return report


def _says_the_same(one: Line, other: Line) -> bool:
    return one.text == other.text or canonical(one) == canonical(other)


def _checked_names(rename: Mapping[str, str], there: Content) -> dict[str, str]:
    names = {}
    for old, new in rename.items():
        if old not in there.columns:
            known = ", ".join(there.columns) or "none"
            raise LabelError(f'The label set that comes in has no column "{old}". It has: {known}')
        names[old] = column_id(new)
    return names


def _renamed(line: Line, names: Mapping[str, str]) -> Line:
    """The line for another column. Its new id is made of both, so that merging again adds nothing."""
    data = line.data
    column = data.get("column")
    if not isinstance(column, str) or column not in names:
        return line
    new = names[column]
    data = {**data, "id": _new_id(line.id, new), "column": new}
    if isinstance(data.get("over"), list):  # a decision is about labels of its own column
        data["over"] = [_new_id(id, new) if isinstance(id, str) else id for id in data["over"]]
    return Line(write_line(data), data["id"], line.at, line.by, data)


def _new_id(id: str, column: str) -> str:
    return hashlib.sha256(f"{id} {column}".encode("utf-8", "surrogatepass")).hexdigest()[:20]


def _check_id(into: LabelSet, source: LabelSet, there: Content, other_set: bool) -> None:
    if other_set or (into.id and into.id == source.id):
        return
    columns = ", ".join(f'"{column.title}" ({column.labels:,} labels)' for column in there.columns.values())
    raise LabelError(
        f'"{source.title}" is no copy of "{into.title}", but another label set. It would bring these columns: '
        f"{columns or 'none'}. If you want that, allow it with other_set=True, or --other-set in a command"
    )


def _check_kinds(here: Content, there: Content, names: Mapping[str, str]) -> None:
    for id, column in there.columns.items():
        known = here.columns.get(names.get(id, id))
        if known and known.kind != column.kind:
            raise LabelError(
                f'The column "{known.id}" is of the kind {known.kind} here and {column.kind} there, so their labels cannot stand in'
                f' one column. Bring it in under another name: rename={{"{id}": "{id}-{column.kind}"}}, or --rename'
                f" {id}={id}-{column.kind} in a command. Nothing was merged"
            )


def _report(here: Content, there: Content, names: Mapping[str, str], missing: list[Line]) -> MergeReport:
    report = MergeReport()
    columns, people = Counter(), Counter()
    for line in missing:
        if line.type is None:
            columns[str(line.data.get("column"))] += 1
            people[line.by] += 1
        elif line.type in ("column", "value"):
            report.changes += 1
        else:
            report.others += 1
    report.labels, report.people = dict(columns.most_common()), dict(people.most_common())
    for id, column in there.columns.items():
        new = names.get(id, id)
        if (known := here.columns.get(new)) is None:
            report.columns.append(new)
            continue
        if known.title != column.title:
            report.titles.append(f'the column {new} is "{column.title}" there and "{known.title}" here')
        for value in column.values:
            if (same := known.value(value.id)) is None:
                report.values.append(f"{new}: {value.id}")
            elif same.title != value.title:
                report.titles.append(f'{new}: {value.id} is "{value.title}" there and "{same.title}" here')
    if report.titles:
        report.notes.append(
            "Of two titles the newer one counts. The ids are the same, so the labels mean the same."
        )
    return report
