"""The labels of an export: a set of flights for teaching and testing a classifier, which says of every value how sure it is.

An export has the labels twice: as columns of its flights and positions, for programs that learn from them, and as a label
set in the folder ``labels``, for people who want to look, correct and merge.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from ..dataset import Dataset
from ..disk import is_device, is_of_no_interest
from ..exports.about import LABELS as FOLDER
from ..exports.about import SUMS
from . import places
from .files import ABOUT, GIT, PEOPLE, About, about_text
from .labelset import LabelSet, OfFlight, wide_columns
from .matching import flights_of
from .model import ENDINGS, Damaged, Label, LabelColumn, Line, _taken_names, subject_of, write_line

if TYPE_CHECKING:
    from ..exports.terms import Terms

#: Where the table with the labels stands beside those of the flights, so that no column of the source is hidden by it.
PREFIX = "label:"
#: What tells an aircraft from others. A classifier would learn the aircraft instead of how it flies.
_IDENTITY = ("flight_id", "track_key", "icao24", "registration", "callsign", "source_flight")
#: What everybody may know about an unknown person's label. The rest of a line can name somebody.
_NAMELESS = (
    *("id", "at", "by", "type", "aircraft", "track", "callsign", "start", "end", "column", "value", "how"),
    *("seen", "over", "title", "description", "kind", "ordered", "unit", "hidden", "color", "key", "retired"),
)

_REASONS = {
    "none": "nobody has given a label",
    "rule": "only a rule or model has given a label, which is no opinion of a person",
    "differ": "people say different things, and nobody has decided",
    "unclear": "it is unclear which label holds for this flight",
    "carried": "the label was given for a longer or shorter flight",
    "one": "only one person has given a label",
    "together": (
        "several people agree, but at most one of them has labelled exactly this flight, the others a longer or shorter one"
    ),
    "other": "there is a value here, but not in another column",
}


@dataclass(frozen=True)
class Wish:
    """What somebody wants of the labels in an export. The options are explained at ``visualizair.exports.export``."""

    set: LabelSet
    columns: Sequence[str] | None = None
    checked: bool = False
    carried: bool = False
    unlabelled: bool = False
    anonymous: bool = False


@dataclass
class _OfColumn:
    column: LabelColumn
    #: In the files.
    name: str
    found: dict[int, OfFlight]


class Gold:
    """The labels of one export. All of it is about the one moment in which the set was read."""

    def __init__(self, dataset: Dataset, wish: Wish):
        self.set, self.wish = wish.set, wish
        self.dataset = dataset
        self.state = self.set.state()
        self.anonymous = wish.anonymous or self.state.about.anonymous
        self._columns: list[_OfColumn] = []
        taken = {name.lower() for name in _taken_names()}
        for column in self.set.chosen(self.state, wish.columns):
            name = column.name
            while name.lower() in taken:  # an id that somebody has written by hand
                name += "_label"
            taken |= {name.lower(), *(f"{name}_{ending}".lower() for ending in ENDINGS)}
            found = self.set.per_flight(self.state, column, dataset)
            self._columns.append(_OfColumn(column, name, found))
        self.flights: list[int] = []
        self.left_out = 0
        self._reasons: dict[str, Counter[str]] = {}
        self._single: dict[str, Counter[str]] = {}
        #: Lines that are not in the label set of an export without names.
        self._kept_back = 0
        #: In the folder of the label set, one for each person.
        self._people_files = 0

    def choose(self, flights: Collection[int]) -> list[int]:
        """Those of the flights that belong into the export. The others are counted by the reason."""
        chosen = []
        for one in self._columns:
            self._reasons[one.column.id], self._single[one.column.id] = Counter(), Counter()
        for flight in flights:
            reasons = [self._reason(one, flight) for one in self._columns]
            if self.wish.unlabelled or not any(reasons):
                chosen.append(flight)
            for one, reason in zip(self._columns, reasons, strict=True):
                if reason is None and any(reasons) and not self.wish.unlabelled:
                    reason = "other"
                if reason:
                    self._reasons[one.column.id][reason] += 1
                if reason == "one":
                    self._single[one.column.id].update(_words(one.column, one.found[flight][0]))
        self.flights, self.left_out = chosen, len(flights) - len(chosen)
        return chosen

    def _reason(self, one: _OfColumn, flight: int) -> str | None:
        """Why the value does not count here, None if it does."""
        if (found := one.found.get(flight)) is None:
            return "none"
        _, agreement, people, _, carried = found
        if agreement in ("rule", "differ", "unclear"):
            return agreement
        if carried and not self.wish.carried:
            return "carried"
        if self.wish.checked and agreement == "one":
            return "one" if people == 1 else "together"
        return None

    # --- As columns of the flights ------------------------------------------------------------------------------

    @property
    def names(self) -> dict[str, str]:
        """The columns in the files, and their names in ``table``."""
        return {name: PREFIX + name for one in self._columns for name in _names(one.name)}

    @property
    def titles(self) -> list[str]:
        return [one.column.title for one in self._columns]

    def table(self) -> pa.Table:
        wide: dict[str, pa.Array] = {"flight_id": pa.array(self.flights, pa.int64())}
        for one in self._columns:
            rows = []
            for flight in self.flights:
                found = one.found.get(flight)
                rows.append((None, *found[1:]) if found and self._reason(one, flight) else found)
            for name, values in wide_columns(one.column, one.name, rows).items():
                wide[PREFIX + name] = values
        return pa.table(wide)

    def explained(self) -> dict[str, tuple[str, str]]:
        """Name -> unit and meaning, as for all other columns of an export."""
        found = {}
        for one in self._columns:
            column = one.column
            text = f'label "{column.title}"'
            if column.description:
                text += f": {column.description}"
            if column.values:
                titles = [
                    value.id if value.id == value.title else f"{value.id} = {value.title}"
                    for value in column.values
                ]
                text += f". Values: {', '.join(titles)}"
            if column.kind == "choices" and column.ordered:
                text += ". The order counts"
            values = (
                "one: one person says so, or several of whom at most one has labelled exactly this flight; agreed: at least two do",
                "decided: people differed, and somebody has settled it",
            )
            meanings = (
                (column.unit, " ".join(text.split())),
                ("", f"how sure {one.name} is. {'; '.join(values)}"),
                ("", f"how many people have judged {one.name}"),
                ("", f"true: {one.name} comes from a label for a longer or shorter flight"),
            )
            found |= dict(zip(_names(one.name), meanings, strict=True))
        return found

    # --- What the export says about them ------------------------------------------------------------------------

    def about(self, own: Collection[str], written: Collection[str]) -> dict[str, Any]:
        """For ``about.json``, after ``write``. ``own``: columns of the recording itself, which get another name if a label
        has it. ``written``: all columns in the files."""
        flights = flights_of(self.dataset)
        has_address = all(flights.aircraft[flights.place(flight)] is not None for flight in self.flights)
        names = self.names
        renamed = {name.lower() for name in own} & {name.lower() for name in names}
        about = self.state.about
        others = (*names, *_IDENTITY, *(f"{name}_source" for name in own if name.lower() in renamed))
        return {
            "set": self.set.name,
            "title": about.title or self.set.name,
            "id": about.id,
            "version": self.state.version,
            "folder": FOLDER,
            "checked": self.wish.checked,
            "carried": self.wish.carried,
            "unlabelled": self.wish.unlabelled,
            "anonymous": self.anonymous,
            "flights_left_out": self.left_out,
            "columns": [self._about_column(one) for one in self._columns],
            "matching": list(_MATCHING),
            # The format traffic has no track key. Its icao24 is the key if there is no address.
            "split_by": "icao24" if has_address or "track_key" not in written else "track_key",
            "not_features": [name for name in others if name in written],
            "people_files": self._people_files,
        }

    def _about_column(self, one: _OfColumn) -> dict[str, Any]:
        column = one.column
        values: Counter[str] = Counter()
        agreement: Counter[str] = Counter()
        blind = carried = together = 0
        for flight in self.flights:
            if self._reason(one, flight):
                continue
            value, how_sure, people, without_influence, is_carried = one.found[flight]
            values.update(_words(column, value))
            agreement[how_sure] += 1
            blind += how_sure == "agreed" and without_influence >= 2
            carried += is_carried
            together += how_sure == "one" and people > 1
        about: dict[str, Any] = {
            "name": one.name,
            "id": column.id,
            "title": column.title,
            "kind": column.kind,
            "flights": agreement.total(),
            "agreement": {name: agreement[name] for name in ("one", "agreed", "decided")},
            "one_but_several_people": together,
            "agreed_by_two_without_influence": blind,
            "from_longer_or_shorter_flights": carried,
        }
        if column.kind in ("number", "text"):  # nearly every flight can have another one
            about["different_values"] = len(values)
        else:
            about["values"] = dict(sorted(values.items(), key=lambda item: (-item[1], item[0])))
        about["without_value"] = self._without_value(column)
        if single := self._single.get(column.id):
            about["only_one_person"] = dict(sorted(single.items(), key=lambda item: (-item[1], item[0]))[:50])
        return about

    def _without_value(self, column: LabelColumn) -> dict[str, int]:
        """How many of the flights have no value, or one that does not count here, by the reason."""
        reasons = self._reasons.get(column.id, Counter())
        return {name: reasons[name] for name in _REASONS if reasons[name]}

    def without_values(self) -> list[dict[str, Any]]:
        """The same for all columns, for somebody who has not exported yet."""
        return [
            {"column": one.column.id, "without_value": self._without_value(one.column)}
            for one in self._columns
        ]

    def notes(self, own: Collection[str]) -> list[str]:
        """What nobody should have to find out the hard way. After ``write``."""
        notes = []
        taken = {name.lower() for name in self.names}
        for name in own:
            if name.lower() in taken:
                notes.append(
                    f"The recording has a column {name} itself. It is called {name}_source here, because {name} is the label."
                )
        if self._kept_back:
            notes.append(
                f"Lines of the label set that do not count, and could name somebody, are not in {FOLDER}: {self._kept_back:,}."
            )
        if self.anonymous and any(one.column.kind == "text" for one in self._columns):
            notes.append(
                "Labels that are free text stand here as people have written them. Look whether they name anybody."
            )
        return notes

    # --- As a label set -----------------------------------------------------------------------------------------

    def write(self, folder: Path, terms: Terms) -> None:
        """A label set with everything that anybody has said about these flights in these columns. It gives the same values
        for them, and can be merged back into the set that it is from."""
        lines = sorted(self._lines(), key=lambda line: (line.at, line.id, line.text))
        by_person: dict[str, list[str]] = {}
        if self.anonymous:
            given = _without_names(lines, self._persons())
        else:
            given = ((line.by, line.text) for line in lines)
        for by, text in given:
            by_person.setdefault(by, []).append(text)
        about, licence = self.state.about, terms.sentences[0]
        note = licence if self.anonymous or not about.note else f"{licence} {about.note}"
        target = folder / FOLDER
        (target / PEOPLE).mkdir(parents=True)
        places.write_text(target / GIT[0], GIT[1])
        places.write_text(
            target / ABOUT, about_text(About(about.id, about.title or self.set.name, note, self.anonymous))
        )
        for by, texts in by_person.items():
            # Names of devices come only from files that nobody has made here. "_" is in no short name.
            name = f"{by}_" if is_device(by) else by
            places.write_text(
                target / PEOPLE / f"{name}.export.jsonl", "".join(f"{text}\n" for text in texts)
            )
        self._people_files = len(by_person)

    def _lines(self) -> Iterator[Line]:
        """Also labels that others have replaced, and those that do not count in this version."""
        content, flights = self.state.content, flights_of(self.dataset)
        columns = {one.column.id for one in self._columns}
        chosen = {flights.place(flight) for flight in self.flights}

        def touches(label: Any) -> bool:
            return any(
                flight in chosen and (is_sure or flights.fits(flight, label))
                for flight, is_sure in flights.touched(label)
            )

        ids = {label.id for column in columns for label in content.index[column] if touches(label)}
        # What does not count here: values that nobody has defined, or the second line with one id.
        unsure = [*content.unused, *content.others]
        for line in unsure:
            if line.type not in ("column", "value") and line.id not in ids:
                data = line.data
                if data.get("column") in columns or (line.type is not None and "column" not in data):
                    try:
                        label = Label(line, data, subject_of(data), None, None, "")
                    except Damaged:
                        continue
                    if touches(label):
                        ids.add(line.id)
        counting = {id(line) for line in content.lines.values()}
        for line in content:
            if line.type in ("column", "value"):
                if line.data.get("column") not in columns:
                    continue
            elif line.id not in ids:
                continue
            if self.anonymous and (id(line) not in counting or line.type not in (None, "column", "value")):
                self._kept_back += 1  # nobody can say what an unknown line tells
                continue
            yield line

    def _persons(self) -> list[str]:
        """In an order that says nothing. It comes from the ids of the whole set, which nobody else knows."""
        content = self.state.content
        salt = hashlib.sha256("".join(sorted(content.lines)).encode("utf-8", "surrogatepass")).hexdigest()
        people = {line.by for line in content}
        return sorted(people, key=lambda by: hashlib.sha256((salt + by).encode()).digest())


def _names(name: str) -> tuple[str, ...]:
    return name, *(f"{name}_{ending}" for ending in ENDINGS)


def _words(column: LabelColumn, value: Any) -> list[str]:
    """The value as it can be counted in JSON."""
    if column.kind == "choices":
        return list(dict.fromkeys(value))
    return [json.dumps(value) if not isinstance(value, str) else value]


def _without_names(lines: Sequence[Line], people: Sequence[str]) -> Iterator[tuple[str, str]]:
    """Person and text of each line. The ids are new too, because those of imports are made from the name."""
    ids = {line.id: f"{number:08d}" for number, line in enumerate(lines, 1)}
    # Only those who are in this export, so that the numbers have no holes.
    here = {line.by for line in lines}
    numbers = {by: f"p{n}" for n, by in enumerate((by for by in people if by in here), 1)}
    for line in lines:
        data = {name: value for name, value in line.data.items() if name in _NAMELESS}
        data |= {"id": ids[line.id], "by": numbers[line.by]}
        if isinstance(data.get("over"), list):
            data["over"] = [ids[id] for id in data["over"] if isinstance(id, str) and id in ids]
        yield numbers[line.by], write_line(data)


# --- In words ---------------------------------------------------------------------------------------------------

_MATCHING = (
    "A label names the aircraft and the first and last moment of a flight, not its number. It is for a flight if both"
    " have at least 90 % of their time in common, or if both ends are at most 30 seconds apart and at least half is"
    " common.",
    "A label for a longer or shorter flight counts only as carried, and only for one value of a list and for yes or no.",
    "At every moment the newest label of a person counts. If people differ, there is no value until somebody decides.",
)


def in_words(about: Mapping[str, Any]) -> list[str]:
    """For the README, one paragraph each."""
    return [*counts_in_words(about), *_advice(about)]


def counts_in_words(about: Mapping[str, Any]) -> list[str]:
    """Which labels, which flights, and why the others are missing."""
    texts = [
        f"The labels are from the label set {about['title']} ({about['id']}, version {about['version']})."
        + (" The names of the people are not in it." if about["anonymous"] else "")
    ]
    wanted = "with a value in every one of these columns"
    if about["checked"]:
        wanted += " that at least two people or a decision agree on"
    if about["unlabelled"]:
        texts.append("All flights that meet the filters are in it, also those without a label.")
    else:
        texts.append(f"Only flights {wanted} are in it. Left out: {about['flights_left_out']:,} flights.")
    if about["checked"] and about["unlabelled"]:
        texts.append(
            "Values are here only where at least two people or a decision agree on them. The others are empty, and they are the"
            " difficult ones. A classifier that never sees them looks better than it is, so say how many there are."
        )
    elif about["checked"]:
        texts.append(
            "CHECKED FLIGHTS ARE THE EASY ONES. Those on which people do not agree, or which only one person has looked at,"
            " are missing, so a classifier looks better on these flights than it is. Say so, and test it on others too."
        )
    empty = "No value" if about["unlabelled"] else "Left out"
    for column in about["columns"]:
        sure = column["agreement"]
        text = f"{column['name']}: {column['flights']:,} flights with a value"
        if values := column.get("values"):
            text += f" ({', '.join(f'{name} {number:,}' for name, number in values.items())})"
        several = column["one_but_several_people"]
        text += f". One person: {sure['one'] - several:,}, "
        if several:
            text += f"several of whom at most one has labelled exactly this flight: {several:,}, "
        text += f"at least two who agree: {sure['agreed']:,}"
        if sure["agreed"]:
            text += f" (of which {column['agreed_by_two_without_influence']:,} have two who did not see what others said)"
        text += f", decided: {sure['decided']:,}."
        if carried := column["from_longer_or_shorter_flights"]:
            text += f" From labels for longer or shorter flights: {carried:,}."
        if missing := column["without_value"]:
            text += f" {empty}: {'; '.join(f'{number:,} because {_REASONS[name]}' for name, number in missing.items())}."
        if single := column.get("only_one_person"):
            text += f" Those of one person say: {', '.join(f'{name} {number:,}' for name, number in single.items())}."
        texts.append(text)
    return texts


def _advice(about: Mapping[str, Any]) -> list[str]:
    texts = list(about["matching"])
    texts.append(
        f"For training and testing, put all flights of one aircraft on the same side: split by {about['split_by']}. Otherwise"
        " a classifier recognises the aircraft and seems to be better than it is."
    )
    texts.append(
        "These columns must not be features, because they are the answer or name the aircraft:"
        f" {', '.join(about['not_features'])}."
    )
    texts.append(
        f"The folder {FOLDER} is a label set with everything that people have said about these flights in these columns."
        + (
            " It can be opened and read. Nothing can be added to it, because nobody could say whose opinion that is."
            if about["anonymous"]
            else " It can be opened, checked and corrected, and then merged back: visualizair labels merge"
            f" {FOLDER} SET"
        )
    )
    texts.append(
        f"{SUMS} has the checksum of every other file. On Linux, sha256sum --check {SUMS} says whether one of them was changed."
        " It does not see files that were added, and somebody who labels here adds a file:"
        f" {FOLDER}/{PEOPLE} has {_files(about['people_files'])} if nobody has."
    )
    return texts


def _files(number: int) -> str:
    return "1 file" if number == 1 else f"{number:,} files"


# --- Is everything as it was written? ---------------------------------------------------------------------------


def write_sums(folder: Path) -> None:
    """In the form that ``sha256sum --check`` reads."""
    names = sorted(file.relative_to(folder).as_posix() for file in folder.rglob("*") if file.is_file())
    places.write_text(folder / SUMS, "".join(f"{_sum(folder / name)}  {name}\n" for name in names))


def is_as_written(folder: Path) -> bool:
    """Whether nobody has changed the labels in the export, or put something beside them."""
    try:
        lines = (folder / SUMS).read_text(encoding="utf-8").splitlines()
        sums = dict(reversed(line.split("  ", 1)) for line in lines if "  " in line)
        for file in sorted((folder / FOLDER).rglob("*")):
            name = file.relative_to(folder).as_posix()
            if file.is_file() and not is_of_no_interest(file.name) and sums.get(name) != _sum(file):
                return False
    except (OSError, ValueError):
        return False
    return True


def _sum(file: Path) -> str:
    with open(file, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
