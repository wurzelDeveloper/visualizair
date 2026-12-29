"""Assign the columns of files to roles, and collect files that can be read by the same query."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from visualizair.exports.files import original_name
from visualizair.model import POINT_SCHEMA
from visualizair.sources.base import ImportOptions
from visualizair.sources.profiles import (
    FLIGHT_ROLES,
    UNIT_ROLES,
    Mapped,
    fitting_profiles,
    map_roles,
    named_profile,
)
from visualizair.sql import ident

from .files import CsvFormat, TableFile, UnusableTable

#: Columns that only number the rows, as pandas writes them.
INDEX_COLUMN = re.compile(r"__index_level_\d+__|level_\d+|index|unnamed: \d+", re.IGNORECASE)

TIME_ROLES = ("time", "position_time", "flight_start", "flight_end")

NUMBER_ROLES = ("latitude", "longitude", *UNIT_ROLES, "track")


@dataclass(frozen=True)
class Part:
    """Files that agree in everything the query depends on."""

    files: tuple[Path, ...]
    format: str
    csv: CsvFormat | None
    columns: tuple[str, ...]  # of a CSV file, in order; needed to read it
    profile: str
    roles: dict[str, Mapped]
    kinds: dict[str, str]  # kind per column
    extras: dict[str, str]  # column -> name in the result
    key: str | None = None
    time_formats: dict[str, str] | None = None  # role -> see _time_format
    units: dict[str, str] | None = None
    sampled: bool = False  # inspect has seen only the beginning of the files
    exported: bool = False  # see Profile.exported

    def column(self, role: str) -> str:
        return ident(self.roles[role].column)

    def kind(self, role: str) -> str:
        return self.kinds[self.roles[role].column]

    def without(self, role: str) -> Part:
        """The same part with the column of a role as an ordinary extra."""
        column = self.roles[role].column
        roles = {other: mapped for other, mapped in self.roles.items() if other != role}
        return replace(self, roles=roles, extras={**self.extras, column: _extra_name(column)})


def split(part: Part, value: Callable[[str], Hashable]) -> list[tuple[Hashable, Part]]:
    """Divide a part by a value per file."""
    groups: dict[Hashable, list[Path]] = defaultdict(list)
    for file in part.files:
        groups[value(str(file))].append(file)
    return [(key, replace(part, files=tuple(files))) for key, files in groups.items()]


def _extra_name(column: str) -> str:
    """Extras keep their name unless it would clash with a column of the point model."""
    return f"{column}_source" if column.lower() in POINT_SCHEMA.names else column


def map_file(table: TableFile, options: ImportOptions) -> Part:
    """Find the profile for a file and assign its columns."""
    kinds = {name: kind for name, kind in table.columns if kind != "empty"}
    names = Counter(name.lower() for name, _ in table.columns)
    twice = [name for name, n in names.items() if n > 1]
    if twice:
        raise UnusableTable(f"it has several columns named {', '.join(twice)}. Rename or remove them")
    if options.profile:
        profile = named_profile(options.profile)
        if problem := profile.missing(kinds):
            raise UnusableTable(f"it does not fit the profile {profile.name}: {problem}")
    else:
        profile = fitting_profiles(kinds)[0]
    exported = profile.exported and not options.columns  # with other columns nothing is certain any more
    roles = {
        role: mapped
        for role, mapped in map_roles(profile, kinds, options.columns).items()
        if role in options.columns or _can_hold(role, kinds[mapped.column])
    }
    for role in options.columns.keys() & roles.keys():
        column = roles[role].column
        if not _can_hold(role, kinds[column]):
            raise UnusableTable(
                f"the column {column!r} cannot be used as {role}, because it holds: {kinds[column]}"
            )
    if not {"flight_start", "flight_end"} <= roles.keys() and not exported:
        for role in FLIGHT_ROLES:
            roles.pop(role, None)
    if "latitude" not in roles and "longitude" not in roles:
        raise UnusableTable(
            f"no columns with positions were found. It has: {', '.join(kinds)}. Needed is one row "
            "per position, with columns for time, latitude and longitude. If they have names that nobody can guess, name "
            "them in a shell: visualizair import FILE --out FOLDER --column latitude=Y --column longitude=X"
        )
    wanted = options.key or ("track_key" if exported else "")
    key = next((name for name in kinds if name.lower() == wanted.lower()), None)
    if key and "source_flight" in roles and roles["source_flight"].column == key:
        del roles["source_flight"]  # it would only repeat the key
    # The emitter category only tells vehicles from aircraft. The column itself stays, as it may mean something else.
    used = {mapped.column for role, mapped in roles.items() if role != "emitter_category"} | {key}
    ignored = {name.lower() for name in profile.ignore}
    extras = {
        name: _extra_name(original_name(name) if exported and table.csv else name)
        for name in kinds
        if name not in used and name.lower() not in ignored and not INDEX_COLUMN.fullmatch(name)
    }
    return Part(
        files=(table.path,),
        format=table.format,
        csv=table.csv,
        columns=tuple(name for name, _ in table.columns) if table.csv else (),
        profile=profile.name,
        roles=roles,
        kinds=kinds,
        extras=extras,
        key=key,
        exported=exported,
    )


def _can_hold(role: str, kind: str) -> bool:
    if role in TIME_ROLES:
        return kind in ("timestamp", "timestamp with zone", "integer", "float", "text")
    if role in (*NUMBER_ROLES, "position_age"):
        return kind in ("integer", "float", "text")
    if role in ("on_ground", "gap_before"):
        return kind in ("bool", "integer", "text")
    return kind in ("text", "integer", "float")


def merge(parts: Iterable[Part]) -> list[Part]:
    """Join the files of parts that are otherwise equal. Extras may differ; a missing one is null."""
    groups: dict[Hashable, list[Part]] = defaultdict(list)
    for part in parts:
        roles = tuple(sorted((role, mapped.column, mapped.units) for role, mapped in part.roles.items()))
        kinds = tuple(part.kind(role) for role in sorted(part.roles))
        groups[part.format, part.csv, part.columns, part.profile, roles, kinds, part.key].append(part)
    return [
        replace(
            group[0],
            files=tuple(file for part in group for file in part.files),
            extras={column: name for part in group for column, name in part.extras.items()},
        )
        for group in groups.values()
    ]
