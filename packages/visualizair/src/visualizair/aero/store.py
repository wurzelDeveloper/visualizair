"""The sets on this computer: one folder each, with Parquet tables and the files they were made from.

    <data folder>/aero/<source>/<country or name>/<date>/
        set.json                            what the set is: AeroSetInfo, documents, options
        airspaces.parquet                   one row per airspace
        volumes.parquet                     one row per volume, with its shape as WKB
        navaids.parquet, points.parquet
        procedures.parquet                  one row per procedure
        procedure_legs.parquet              one row per leg, with its path as WKB
        procedure_turns.parquet             one row per estimated turn, with its arc as WKB
        procedure_holds.parquet             one row per holding pattern, with its racetrack as WKB
        issues.parquet                      what could not be used, and why
        documents/<n>-<name>.gz             the files as they came

A set is written beside its place and then renamed, so there is never half of one.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel

from .. import patient
from ..disk import is_device
from ..sql import ident, literal, path_list
from .model import CLASSES, KINDS, POINT_KINDS, PROCEDURE_KINDS, AeroError, AeroMissing, Document

if TYPE_CHECKING:
    import duckdb

    from .checks import Checked

#: 2: procedures, and more columns of the points. Sets of older formats stay as they are: what they do not have is empty.
FORMAT = 2
#: Counts up when the tables for the page change, because browsers keep them for as long as the version is the same.
PAGE_FORMAT = 4
#: Tables that sets of older formats do not have, with the format that brought them.
_SINCE = {"procedures": 2, "procedure_legs": 2, "procedure_turns": 2, "procedure_holds": 2}
#: Tables that a set may lack without being damaged. It then has nothing of the kind.
_OPTIONAL = {"procedure_turns", "procedure_holds"}
#: What every Parquet file begins and ends with.
_PARQUET = b"PAR1"
_SET = "set.json"
#: One part of an id: the source, the country or name, the date. It is also the name of a folder.
_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
_COPY_BYTES = 1 << 20

_UTC_TIME = pa.timestamp("ms", "UTC")
#: One line of a timetable: ``model.Period``.
PERIOD = pa.struct(
    [
        *((name, pa.string()) for name in ("condition", "day", "day_til", "from_date", "to_date")),
        *((name, pa.string()) for name in ("start", "end", "start_event", "end_event")),
        *((name, pa.int32()) for name in ("start_offset", "end_offset")),
        *((name, pa.string()) for name in ("start_which", "end_which", "zone")),
        *((name, pa.bool_()) for name in ("summer_time", "excluded")),
        ("note", pa.string()),
    ]
)


def _limit(side: str) -> list[tuple[str, pa.DataType]]:
    return [
        (f"{side}_value", pa.float64()),
        *((f"{side}_{name}", pa.string()) for name in ("unit", "ref", "note")),
        (f"{side}_m", pa.float64()),
        *((f"{side}_{name}", pa.string()) for name in ("basis", "text")),
    ]


#: Columns of the tables. ``set`` comes first in each, so that the views need nothing but the files.
SCHEMAS = {
    "airspaces": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid", "name", "designator", "country", "kind")),
            *((name, pa.string()) for name in ("kind_group", "activity")),
            ("military", pa.bool_()),
            *((name, pa.string()) for name in ("source_type", "activation")),
            ("times", pa.list_(PERIOD)),
            *((name, pa.string()) for name in ("remarks", "incomplete")),
            ("parts_of", pa.list_(pa.string())),
            ("covered_by", pa.string()),
            *((name, _UTC_TIME) for name in ("valid_from", "valid_to")),
            *((name, pa.string()) for name in ("match_key", "document")),
        ]
    ),
    "volumes": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid")),
            ("volume", pa.int32()),
            ("icao_class", pa.string()),
            *_limit("lower"),
            *_limit("upper"),
            *((name, pa.float64()) for name in ("west", "south", "east", "north")),
            *((name, pa.float64()) for name in ("label_longitude", "label_latitude")),
            ("geometry", pa.binary()),
        ]
    ),
    "navaids": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid", "name", "ident", "kind")),
            ("frequency_khz", pa.float64()),
            ("channel", pa.string()),
            *((name, pa.float64()) for name in ("longitude", "latitude")),
            *((name, pa.string()) for name in ("country", "source_type", "document")),
        ]
    ),
    "points": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid", "name", "kind")),
            ("compulsory", pa.bool_()),
            *((name, pa.float64()) for name in ("longitude", "latitude")),
            *((name, pa.string()) for name in ("country", "source_type", "document", "ident")),
            ("airports", pa.list_(pa.string())),
            ("remarks", pa.string()),
        ]
    ),
    "procedures": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid", "name", "designator", "kind", "airport")),
            ("runways", pa.list_(pa.string())),
            ("rnav", pa.bool_()),
            *((name, pa.string()) for name in ("country", "source_type", "description", "remarks")),
            ("incomplete", pa.string()),
            ("has_path", pa.bool_()),  # false: it is published in words only
            ("length_m", pa.float64()),  # of the paths of all its parts together
            *((name, pa.float64()) for name in ("west", "south", "east", "north")),
            *((name, _UTC_TIME) for name in ("valid_from", "valid_to")),
            ("document", pa.string()),
        ]
    ),
    "procedure_legs": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid")),
            ("part", pa.int32()),
            *((name, pa.string()) for name in ("part_name", "part_role")),
            ("part_runways", pa.list_(pa.string())),
            ("leg", pa.int32()),  # in its part, from 0
            *((name, pa.string()) for name in ("type", "start_fix", "end_fix")),
            *((name, pa.float64()) for name in ("longitude", "latitude")),  # of the fix at the end
            *_limit("lower"),
            *_limit("upper"),
            ("height_rule", pa.string()),
            ("speed_kt", pa.float64()),
            ("speed_rule", pa.string()),
            ("course", pa.float64()),
            ("length_m", pa.float64()),  # as published, else that of its path
            ("turn", pa.string()),
            ("fly_over", pa.bool_()),
            ("remarks", pa.string()),
            *((name, pa.float64()) for name in ("start_height_m", "end_height_m")),  # see ``profile``
            ("calculated_m", pa.float64()),  # of its path, what is not from the file; null: not known
            # Of its path, what nobody flies who turns as in ``procedure_turns``. null: not known, so nothing.
            *((name, pa.float64()) for name in ("corner_start_m", "corner_end_m")),
            ("geometry", pa.binary()),
        ]
    ),
    # Not published but estimated, see ``turns``.
    "procedure_turns": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid")),
            *((name, pa.int32()) for name in ("part", "leg", "next_part", "next_leg")),
            ("fix", pa.string()),
            ("angle", pa.float64()),  # degrees
            ("side", pa.string()),  # "left" or "right"
            *((name, pa.float64()) for name in ("speed_kt", "radius_m")),
            ("lead_m", pa.float64()),  # from where it begins to the fix, and from there to where it ends
            ("geometry", pa.binary()),
        ]
    ),
    # Calculated from what is published of a hold, see ``holds``.
    "procedure_holds": pa.schema(
        [
            *((name, pa.string()) for name in ("set", "uid")),
            *((name, pa.int32()) for name in ("part", "leg")),
            ("fix", pa.string()),
            ("side", pa.string()),  # of the turns, "left" or "right"
            ("speed_kt", pa.float64()),
            (
                "speed_from",
                pa.string(),
            ),  # published for the "hold" or its "leg", or the highest one of "icao"
            *((name, pa.float64()) for name in ("radius_m", "straight_m")),
            ("inbound_course", pa.float64()),  # degrees from true north, at the fix
            ("geometry", pa.binary()),  # from the fix once around
        ]
    ),
    "issues": pa.schema(
        [(name, pa.string()) for name in ("severity", "code", "native_id", "name", "detail", "document")]
    ),
}
#: View in ``Dataset.sql`` -> table.
VIEWS = {
    "airspaces": "airspaces",
    "airspace_volumes": "volumes",
    "navaids": "navaids",
    "aero_points": "points",  # ``points`` are the positions of the flights
    "procedures": "procedures",
    "procedure_legs": "procedure_legs",
    "procedure_turns": "procedure_turns",
    "procedure_holds": "procedure_holds",
}


@dataclass(frozen=True)
class AeroSet:
    """The data of one source, country and date, as it lies on this computer."""

    #: "openaip/DE/2026-12-28"
    id: str
    folder: Path
    #: The content of ``set.json``.
    facts: dict[str, Any] = field(repr=False)

    def __str__(self) -> str:
        counts = self.facts["info"]["counts"]
        return (
            f"{self.id}: {self.facts['info']['title']}, {counts['airspaces']:,} airspaces, "
            f"{counts['navaids']:,} navaids, {counts['points']:,} points, {counts['procedures']:,} procedures"
        )

    @property
    def title(self) -> str:
        return self.facts["info"]["title"]

    def answer(self) -> dict[str, Any]:
        """``AeroSetInfo`` in web/sdk/src/aero/types.ts."""
        return {"id": self.id, "terms": None, **self.facts["info"]}

    def table(self, name: str, columns: Sequence[str] | None = None) -> pa.Table:
        """One of ``SCHEMAS``. What a set of an older format does not have is empty."""
        schema = SCHEMAS[name]
        if columns:
            schema = pa.schema([schema.field(column) for column in columns])
        if not _has(self.facts, self.folder, name):
            return schema.empty_table()
        try:
            file = self.folder / f"{name}.parquet"
            known = [column for column in schema.names if column in pq.read_schema(file).names]
            table = pq.read_table(file, columns=known, partitioning=None)
        except FileNotFoundError:  # removed in the meantime
            raise AeroMissing(f"The aeronautical data {self.id} is not there any more.") from None
        except (pa.ArrowException, OSError):
            raise AeroError(
                f"A file of the aeronautical data {self.id} is damaged. Remove it and load it again."
            ) from None
        for place, column in enumerate(schema):
            if column.name not in known:
                table = table.add_column(place, column, pa.nulls(len(table), column.type))
        return table

    def issues(self) -> list[dict[str, str]]:
        """``AeroIssue`` in web/sdk/src/aero/types.ts."""
        rows = self.table("issues").to_pylist()
        return [
            {
                "severity": row["severity"],
                "code": row["code"],
                "name": row["name"] or row["native_id"] or "",
                "detail": row["detail"],
                "file": row["document"],
            }
            for row in rows
        ]


def _has(facts: dict[str, Any], folder: Path, table: str) -> bool:
    if table in _OPTIONAL and not (folder / f"{table}.parquet").exists():
        return False
    return facts["format"] >= _SINCE.get(table, 1)


def aero_folder() -> Path:
    from ..plugins.folders import data_folder  # not above: plugins need this package

    return data_folder() / "aero"


def downloads_folder() -> Path:
    """Files as they were downloaded, so that only what has changed is sent again."""
    from ..plugins.folders import cache_folder

    return cache_folder() / "aero"


# ---------------------------------------------------------------- finding


class _Counts(BaseModel, strict=True):
    airspaces: int
    navaids: int
    points: int
    procedures: int = 0
    rejected: int
    warnings: int


class _Kind(BaseModel):
    kind: str
    group: str
    airspaces: int


class _Class(BaseModel):
    icaoClass: str | None
    airspaces: int


class _Procedures(BaseModel):
    kind: str
    procedures: int
    drawn: int


class _Points(BaseModel):
    kind: str
    points: int


class _Info(BaseModel):
    source: str
    title: str
    country: str | None
    retrieved: str
    effectiveFrom: str | None
    effectiveTo: str | None
    publisher: str | None
    licence: str | None
    attribution: str | None
    noncommercial: bool | None
    added: bool
    version: str
    counts: _Counts
    kinds: list[_Kind]
    classes: list[_Class]
    procedures: list[_Procedures] = []
    pointKinds: list[_Points] = []
    box: tuple[float, float, float, float] | None


class _Document(BaseModel):
    name: str
    file: str
    sha256: str


class _SetFormat(BaseModel, strict=True):
    format: int


class _SetFile(BaseModel):
    """What everybody who uses ``set.json`` relies on. One that does not have it must not stop the others."""

    info: _Info
    documents: list[_Document]


def stored() -> list[AeroSet]:
    """All sets that can be used, by source and country, the newest first."""
    return [found for found in _look() if isinstance(found, AeroSet)]


def damaged() -> list[dict[str, str]]:
    """The others: id and reason. ``remove`` works for them, too."""
    return [found for found in _look() if isinstance(found, dict)]


def _look() -> list[AeroSet | dict[str, str]]:
    found: list[AeroSet | dict[str, str]] = []
    for file in _files():
        id = "/".join(file.parent.parts[-3:])
        try:
            found.append(AeroSet(id, file.parent, _facts(file)))
        except FileNotFoundError:  # removed in the meantime
            continue
        except _Unusable as reason:
            found.append({"id": id, "reason": str(reason)})
    return found


class _Unusable(Exception):
    """Why, for people."""


def _facts(file: Path) -> dict[str, Any]:
    """The content of a ``set.json``, checked, if the tables beside it are there."""
    try:
        facts = json.loads(file.read_bytes())
        if _SetFormat.model_validate(facts).format > FORMAT:
            raise _Unusable("It was made by a newer version of visualizAIR.")
        _SetFile.model_validate(facts)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError):
        raise _Unusable(f"{file.name} is damaged.") from None
    for table in SCHEMAS:
        if _has(facts, file.parent, table) and not _is_whole(file.with_name(f"{table}.parquet")):
            raise _Unusable(f"{table}.parquet is missing or damaged.")
    info = facts["info"]
    info["counts"].setdefault("procedures", 0)
    info.setdefault("procedures", [])
    if "pointKinds" not in info:  # format 1
        points = file.with_name("points.parquet")
        info["pointKinds"] = _kinds_of_points(points, points.stat().st_mtime_ns)
    info["version"] += f"-{PAGE_FORMAT}"
    return facts


@lru_cache(maxsize=1000)
def _kinds_of_points(file: Path, _changed: int) -> list[dict[str, Any]]:
    try:
        kinds = pq.read_table(file, columns=["kind"], partitioning=None)["kind"].to_pylist()
    except (pa.ArrowException, OSError):
        raise _Unusable(f"{file.name} is damaged.") from None
    return _count_points(kinds)


def _count_points(kinds: Iterable[str]) -> list[dict[str, Any]]:
    counts = Counter(kinds)
    return [{"kind": kind, "points": counts[kind]} for kind in POINT_KINDS if kind in counts]


def _is_whole(file: Path) -> bool:
    """Whether a Parquet file has both ends, which finds what was cut off or never written, without reading it."""
    try:
        with file.open("rb") as opened:
            begin = opened.read(len(_PARQUET))
            opened.seek(-len(_PARQUET), os.SEEK_END)
            return begin == opened.read() == _PARQUET
    except OSError:
        return False


def _files() -> list[Path]:
    """The ``set.json`` of all sets, the newest of each source and country first."""
    sets = [aero_folder()]
    for _ in range(3):  # source, country, date
        sets = [inner for folder in sets for inner in _folders(folder)]
    files = [file for folder in sets if (file := folder / _SET).is_file()]
    files.sort(key=lambda file: file.parent.name, reverse=True)
    files.sort(key=lambda file: file.parent.parts[-3:-1])
    return files


def _folders(folder: Path) -> list[Path]:
    """Those in it that can belong to a set. The others are never looked into: an import that is running deletes its own."""
    try:
        return [inner for inner in folder.iterdir() if _PART.fullmatch(inner.name) and inner.is_dir()]
    except OSError:  # there is none yet, or it was removed in the meantime
        return []


def newest() -> list[AeroSet]:
    """The newest set of each source and country."""
    newest: dict[Path, AeroSet] = {}
    for found in stored():
        newest.setdefault(found.folder.parent, found)
    return list(newest.values())


def open_set(id: str) -> AeroSet:
    folder = _folder_of(id)
    # As text: Windows and macOS would also find office/de, which is not the name that the lists show.
    found = next((one for one in stored() if str(one.folder) == str(folder)), None)
    if found is None:
        reason = next((one["reason"] for one in damaged() if one["id"] == id), "It may have been removed.")
        raise AeroMissing(f"There is no aeronautical data {id} that can be used. {reason}")
    return found


def newest_like(id: str) -> AeroSet | None:
    """The newest set of the same source and country."""
    parts = id.split("/")
    return next((one for one in stored() if one.id.split("/")[:2] == parts[:2]), None)


def _folder_of(id: str) -> Path:
    """Checked, because ids come from addresses: nothing outside of the folder can be named."""
    parts = id.split("/")
    if len(parts) != 3 or not all(_PART.fullmatch(part) for part in parts):
        raise AeroMissing(f"{id!r} is not the id of aeronautical data, such as openaip/DE/2026-12-28.")
    return aero_folder().joinpath(*parts)


def fingerprint() -> str:
    """Changes when a set is added, replaced or removed. Looks at names and dates of files only."""
    parts = []
    for file in _files():
        try:
            facts = file.stat()
        except OSError:
            continue
        parts.append(f"{'/'.join(file.parent.parts[-3:])} {facts.st_mtime_ns} {facts.st_size}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- changing


def remove(id: str) -> None:
    folder = _folder_of(id)
    if str(folder / _SET) not in map(str, _files()):
        raise AeroMissing(f"There is no aeronautical data {id}.")
    aside = _aside("old")
    _put_aside(folder, aside, id)  # at once, so that nobody finds half of it
    patient.remove_folder(aside)
    _remove_empty_parents(folder)


def _remove_empty_parents(folder: Path) -> None:
    for parent in folder.parents[:2]:
        try:
            parent.rmdir()
        except OSError:  # not empty
            break


def _put_aside(folder: Path, aside: Path, id: str) -> None:
    try:
        patient.rename(folder, aside)
    except PermissionError as error:
        if sys.platform != "win32":
            raise
        raise AeroError(
            f"Another program is reading the aeronautical data {id}, so it cannot be changed. Try again later."
        ) from error


def clean(older_than_s: float, process: int | None = None) -> None:
    """What an import or download that was killed has left. The age keeps those that are running."""
    left = [*aero_folder().glob(".*"), *downloads_folder().glob("*/*.part")]
    for path in left:
        try:
            if process is not None:
                gone = f"-{process}-" in path.name
            else:
                gone = time.time() - path.stat().st_mtime > older_than_s
            if gone and path.is_dir():
                patient.remove_folder(path)
            elif gone:
                path.unlink()
        except OSError:
            continue


def new_folder() -> Path:
    """Where a set is written before it gets its place."""
    folder = _aside("new")
    folder.mkdir(parents=True)
    return folder


def unfinished_name() -> str:
    """With the number of the process, so that ``clean`` finds what it leaves behind when it is killed."""
    return f"{os.getpid()}-{uuid4().hex}"


def _aside(what: str) -> Path:
    return aero_folder() / f".{what}-{unfinished_name()}"


def write(
    folder: Path,
    source: str,
    name: str,
    date: dt.date,
    checked: Checked,
    info: dict[str, Any],
    facts: dict[str, Any],
    replaced: str | None = None,
) -> AeroSet:
    """Fills the new folder and moves it to its place. A set of the same source, name and date is replaced, and so is the
    one with the id ``replaced``. Whatever happens, either the old ones are there in the end or the new one."""
    source = as_stored(aero_folder(), part(source))
    id = f"{source}/{as_stored(aero_folder() / source, part(name))}/{date.isoformat()}"
    folder.mkdir()
    version = hashlib.sha256()
    for table, schema in SCHEMAS.items():
        rows = getattr(checked, table)
        for row in rows:
            row["set"] = id
        file = folder / f"{table}.parquet"
        pq.write_table(_table(rows, schema), file, compression="zstd")
        version.update(file.read_bytes())
    info = {**info, **_summary(checked), "version": version.hexdigest()[:16]}
    documents = [_keep(document, folder / "documents", n) for n, document in enumerate(checked.documents)]
    content = {"format": FORMAT, "info": info, "documents": documents, **facts}
    (folder / _SET).write_text(
        json.dumps(content, indent=1, ensure_ascii=False), encoding="utf-8", errors="replace"
    )

    target = _folder_of(id)
    target.parent.mkdir(parents=True, exist_ok=True)
    old = {target: _aside("old")}
    if replaced:
        old.setdefault(_folder_of(replaced), _aside("old"))
    try:
        for place, aside in old.items():
            if place.exists():
                _put_aside(place, aside, "/".join(place.parts[-3:]))
        patient.rename(folder, target)
    except BaseException:  # a cancel can come at any moment, and must not cost the old sets
        if folder.exists():
            for place, aside in old.items():
                if aside.exists() and not place.exists():
                    patient.rename(aside, place)
        raise
    # From here on the new one counts: also after a cancel, the old ones are not found any more.
    for place, aside in old.items():
        patient.remove_folder(aside)
        _remove_empty_parents(place)
    return open_set(id)


def _table(rows: list[dict[str, Any]], schema: pa.Schema) -> pa.Table:
    try:
        return pa.Table.from_pylist(rows, schema)
    except UnicodeEncodeError:
        return pa.Table.from_pylist(_encodable(rows), schema)


def _encodable(value: Any) -> Any:
    """With "?" for the halves of characters (lone surrogates) that JSON can hold, but no file."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode()
    if isinstance(value, dict):
        return {name: _encodable(one) for name, one in value.items()}
    return [_encodable(one) for one in value] if isinstance(value, list) else value


def part(name: str) -> str:
    """A text as part of an id: letters without accents, digits, ``_``, ``.`` and ``-``."""
    import unicodedata

    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    plain = re.sub(r"[^A-Za-z0-9_]+", "-", plain).strip("-_")[:80]
    if is_device(plain):
        plain += "_"
    return plain or "data-" + hashlib.sha256(name.encode("utf-8", "replace")).hexdigest()[:8]


def as_stored(folder: Path, name: str) -> str:
    """How the folder writes this name, if it has it. For Windows and macOS "study" and "Study" are the same, but the lists
    and ``open_set`` know only one of them."""
    if not (folder / name).exists():
        return name
    names = os.listdir(folder)
    return name if name in names else next((one for one in names if one.lower() == name.lower()), name)


def suffix_of(name: PurePath) -> str:
    """The suffix of a name from elsewhere, without what a file on Windows cannot have: "areas.xml?v=2"."""
    return re.sub(r"[^A-Za-z0-9.]", "", name.suffix)[:10].rstrip(".")


def _summary(checked: Checked) -> dict[str, Any]:
    severities = Counter(issue["severity"] for issue in checked.issues)
    kinds = Counter((row["kind"], row["kind_group"]) for row in checked.airspaces)
    of_airspace: dict[str, set[str | None]] = {}
    for row in checked.volumes:
        of_airspace.setdefault(row["uid"], set()).add(row["icao_class"])
    classes = Counter(icao_class for found in of_airspace.values() for icao_class in found)
    order = list(KINDS)
    procedures = Counter(row["kind"] for row in checked.procedures)
    drawn = Counter(row["kind"] for row in checked.procedures if row["has_path"])
    return {
        "counts": {
            "airspaces": len(checked.airspaces),
            "navaids": len(checked.navaids),
            "points": len(checked.points),
            "procedures": len(checked.procedures),
            "rejected": severities["rejected"],
            "warnings": severities["warning"],
        },
        "kinds": [
            {"kind": kind, "group": group, "airspaces": count}
            for (kind, group), count in sorted(
                kinds.items(), key=lambda item: (order.index(item[0][0]), item[0])
            )
        ],
        "classes": [
            {"icaoClass": icao_class, "airspaces": classes[icao_class]}
            for icao_class in (*CLASSES, None)
            if icao_class in classes
        ],
        "procedures": [
            {"kind": kind, "procedures": procedures[kind], "drawn": drawn[kind]}
            for kind in PROCEDURE_KINDS
            if kind in procedures
        ],
        "pointKinds": _count_points(row["kind"] for row in checked.points),
        "box": _box(checked),
    }


def _box(checked: Checked) -> list[float] | None:
    """The view that shows everything. Data on both sides of 180 degrees gives a box with west > east."""
    spans = [span for row in checked.volumes for span in _spans(row)] + [
        (row["longitude"], row["latitude"], row["longitude"], row["latitude"])
        for row in (*checked.navaids, *checked.points)
    ]
    lines = (*checked.procedure_legs, *checked.procedure_holds)
    if paths := [row["geometry"] for row in lines if row["geometry"]]:
        import shapely

        spans += map(tuple, shapely.bounds(shapely.get_parts(shapely.from_wkb(paths))).tolist())
    if not spans:
        return None
    south, north = min(span[1] for span in spans), max(span[3] for span in spans)
    # The widest gap between the longitudes that occur is what the box leaves out.
    spans.sort()
    gap, west, east = -1.0, spans[0][0], spans[0][2]
    reach = spans[0][2]
    for span in spans[1:]:
        if span[0] - reach > gap:
            gap, west, east = span[0] - reach, span[0], reach
        reach = max(reach, span[2])
    around = spans[0][0] + 360 - reach
    if around >= gap:
        west, east = spans[0][0], reach
    return [round(value, 6) for value in (west, south, east, north)]


def _spans(volume: dict[str, Any]) -> list[tuple[float, float, float, float]]:
    """One box, or one of each part if the shape was cut at 180 degrees: its own box goes around the earth."""
    if (volume["west"], volume["east"]) != (-180, 180):
        return [(volume["west"], volume["south"], volume["east"], volume["north"])]
    import shapely

    return [part.bounds for part in shapely.get_parts(shapely.from_wkb(volume["geometry"]))]


def _keep(document: Document, folder: Path, number: int) -> dict[str, Any]:
    """Packs the file into the set and returns what is known about it."""
    folder.mkdir(exist_ok=True)
    kept = f"{number}-{part(Path(document.name).stem)}{suffix_of(Path(document.name))}.gz"
    digest, size = hashlib.sha256(), 0
    # Without the time and name of the file, so that the same content gives the same bytes.
    with (
        document.path.open("rb") as source,
        (folder / kept).open("wb") as raw,
        gzip.GzipFile("", "wb", compresslevel=6, fileobj=raw, mtime=0) as target,
    ):
        while piece := source.read(_COPY_BYTES):
            digest.update(piece)
            size += len(piece)
            target.write(piece)
    licence = document.licence
    return {
        "name": document.name,
        "file": f"documents/{kept}",
        "bytes": size,
        "sha256": digest.hexdigest(),
        "url": document.url,
        "retrieved": document.retrieved.isoformat() if document.retrieved else None,
        "publisher": document.publisher,
        "country": document.country,
        "effectiveFrom": document.effective_from.isoformat() if document.effective_from else None,
        "effectiveTo": document.effective_to.isoformat() if document.effective_to else None,
        "licence": licence.name if licence else None,
        "attribution": licence.attribution if licence else None,
        "noncommercial": licence.noncommercial if licence else None,
    }


# ---------------------------------------------------------------- SQL


def create_views(con: duckdb.DuckDBPyConnection) -> None:
    sets = newest()
    for view, table in VIEWS.items():
        files = [
            found.folder / f"{table}.parquet" for found in sets if _has(found.facts, found.folder, table)
        ]
        con.execute(f"CREATE OR REPLACE VIEW {view} AS {_select(table, files)}")


def _select(table: str, files: Sequence[Path]) -> str:
    """The query names columns and types, so that DuckDB does not open the files before somebody asks for them."""
    types = {field.name: _sql_type(field.type) for field in SCHEMAS[table]}
    if not files:
        columns = ", ".join(f"NULL::{kind} AS {ident(name)}" for name, kind in types.items())
        return f"SELECT {columns} WHERE false"
    columns = ", ".join(map(ident, types))
    schema = ", ".join(
        f"{literal(name)}: {{name: {literal(name)}, type: {literal(kind)}, default_value: NULL}}"
        for name, kind in types.items()
    )
    return f"SELECT {columns} FROM read_parquet({path_list(files)}, schema = MAP {{{schema}}})"


def _sql_type(kind: pa.DataType) -> str:
    if pa.types.is_list(kind):
        return f"{_sql_type(kind.value_type)}[]"
    if pa.types.is_struct(kind):
        fields = ", ".join(f"{ident(field.name)} {_sql_type(field.type)}" for field in kind)
        return f"STRUCT({fields})"
    return {
        pa.string(): "VARCHAR",
        pa.bool_(): "BOOLEAN",
        pa.int32(): "INTEGER",
        pa.float64(): "DOUBLE",
        pa.binary(): "BLOB",
        _UTC_TIME: "TIMESTAMP WITH TIME ZONE",
    }[kind]
