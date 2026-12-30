"""What a trajectory reader is.

A reader turns files into the common point model (``visualizair.model``) and reports facts about them. It does not
clean, de-duplicate, split or drop anything beyond the area filter; the engine does that once for all sources.
"""

from __future__ import annotations

import datetime as dt
import os
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import duckdb
import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..limits import processors


class Area(BaseModel):
    """A box in degrees. ``west > east`` means the box crosses the 180th meridian."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)

    @model_validator(mode="after")
    def _order(self) -> Area:
        if self.south >= self.north:
            raise ValueError("south must be smaller than north")
        return self


class ImportOptions(BaseModel):
    """Everything a user can set for an import. Stored in the manifest."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # What to read
    reader: str | None = Field(None, description="Reader id; default: detected")
    profile: str | None = Field(
        None, description="Table profile: a bundled name or a path; default: detected"
    )
    columns: dict[str, str] = Field(
        default_factory=dict, description="Role -> column in the file; overrides the profile"
    )
    units: dict[str, str] = Field(
        default_factory=dict, description="Role -> unit; overrides profile and measurement"
    )
    key: str | None = Field(None, description="Column that identifies a track when there is no ICAO address")
    area: Area | None = None
    start: dt.datetime | None = Field(None, description="First moment to keep (UTC)")
    end: dt.datetime | None = Field(None, description="First moment not to keep (UTC)")
    source_name: str | None = Field(None, description="Where the data comes from, e.g. 'OpenSky Network'")
    licence: str | None = Field(
        None, description="Licence or terms of the data, if the reader cannot know them"
    )

    # Cleaning
    max_position_age_s: float = Field(15, gt=0)
    max_speed_ms: float = Field(
        500, gt=0, description="Faster jumps between two positions are marked implausible"
    )
    max_altitude_m: float = Field(
        18_300, gt=0, description="Higher altitudes are marked implausible unless the aircraft climbed there"
    )

    # Splitting
    gap_s: float = Field(600, gt=0)
    slow_factor: float = Field(
        0.25,
        ge=0,
        le=1,
        description="A gap splits only if the speed across it is below this share of the typical speed around it; "
        "1 = every gap splits",
    )
    max_gap_s: float = Field(6 * 3600, gt=0, description="A longer gap always splits")
    stop_s: float = Field(
        120,
        ge=0,
        description="A landing splits if the aircraft then stays on the ground, or out of reception near it, for at least "
        "this long before it departs again; 0 = never. It needs altitudes before and after the landing, and without an "
        "on-ground flag the aircraft has to stand still or out of reception that long, because taxiing alone is no proof",
    )
    line_gap_s: float = Field(120, gt=0, description="A longer hole inside a flight is not drawn as a line")
    include_vehicles: bool = False
    include_never_airborne: bool = True

    # Levels
    turn_deg: float = Field(10, gt=0, description="The 30 s level gets a point where a track turns by more")

    # Resources
    threads: int | None = Field(None, ge=1, description="At most the number of processors; default: chosen")
    memory_limit: str | None = Field(
        None, description="Such as 2GB; default: 4GB, or half of what the computer has if that is less"
    )

    @field_validator("profile", mode="before")
    @classmethod
    def _path_as_text(cls, value: Any) -> Any:
        return os.fspath(value) if isinstance(value, os.PathLike) else value

    @field_validator("start", "end", mode="before")
    @classmethod
    def _iso_time(cls, value: Any) -> Any:
        """Numbers are refused: 20250710 would be read as seconds since 1970, and the filter would do nothing."""
        if value is None or isinstance(value, dt.date):  # a datetime is a date too
            return value
        try:
            return dt.datetime.fromisoformat(value.strip())
        except (AttributeError, ValueError):  # not a text, or another one
            raise ValueError("needs a time such as 2025-07-10 or 2025-07-10T06:00") from None

    @field_validator("threads")
    @classmethod
    def _threads_fit_the_computer(cls, value: int | None) -> int | None:
        # Every thread is really started, and some readers start as many processes: 100,000 would freeze a computer.
        available = processors()
        if value is not None and value > available:
            raise ValueError(f"this computer has {available} processors, so use at most {available}")
        return value

    @model_validator(mode="after")
    def _utc(self) -> ImportOptions:
        for name in ("start", "end"):
            value = getattr(self, name)
            if value is not None and value.tzinfo is None:
                object.__setattr__(self, name, value.replace(tzinfo=dt.UTC))
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start must be before end")
        return self


@dataclass(frozen=True)
class InputColumn:
    """How one role is filled, and why we believe its unit."""

    role: str  # a column of POINT_SCHEMA without its unit suffix: "altitude", "groundspeed", ...
    name: str  # column in the file
    unit: str | None = None  # None: no unit needed, or unknown (then there is a Question)
    evidence: str = ""  # e.g. "profile; 100 % of values are multiples of 25 ft"


@dataclass(frozen=True)
class Question:
    """Something only the user can answer. ``option`` names the ImportOptions field, ``key`` the entry in it."""

    option: str
    key: str | None
    text: str
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Licence:
    name: str
    attribution: str = ""
    url: str = ""
    redistributable: bool | None = None  # None: unknown, treated as "no"


@dataclass(frozen=True)
class Origin:
    """Where data comes from. None: nobody has said so."""

    name: str | None = None
    licence: Licence | None = None


@dataclass(repr=False)
class Inspection:
    """What a reader found out without reading everything. Must be cheap and must not write."""

    reader: str
    variant: str  # e.g. "opensky-traffic", "trace-full tar"
    files: list[Path]
    columns: list[InputColumn] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)  # further columns that will be kept
    # Columns without a role, and roles that no column has, with their units: what the user can still put together with
    # ``columns`` and ``units`` in the options.
    free_columns: list[str] = field(default_factory=list)
    free_roles: dict[str, tuple[str, ...]] = field(default_factory=dict)
    questions: list[Question] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # for the user to know
    source_name: str | None = None
    licence: Licence | None = None
    # The sources one by one, if the files say themselves which they are, as exports of visualizAIR do. The two fields above
    # then only sum them up, and what the user has said about source and licence is already in all three.
    origins: list[Origin] = field(default_factory=list)
    # The area to which the data was cut before, if the files say so.
    area: Area | None = None
    row_estimate: int | None = None
    details: dict = field(default_factory=dict)  # reader-private; passed back to read()

    @property
    def ready(self) -> bool:
        return not self.questions

    def __repr__(self) -> str:
        """The findings as text, because this is what a notebook shows."""
        facts = {"Reader": f"{self.reader} ({self.variant})", "Files": f"{len(self.files):,}"}
        if self.row_estimate is not None:
            facts["Rows"] = f"about {self.row_estimate:,}"
        facts["Source"] = self.source_name or "unknown; state it with source_name"
        facts["Licence"] = self.licence.name if self.licence else "unknown; state it with licence"
        lines = [f"{name:<7}  {value}" for name, value in facts.items()]
        if self.columns:
            lines += ["", "Columns"]
        for column in self.columns:
            unit = f" [{column.unit}]" if column.unit else ""
            evidence = f"  ({column.evidence})" if column.evidence else ""
            lines.append(f"  {column.role} = {column.name}{unit}{evidence}")
        if self.extras:
            lines += ["", f"Further columns that are kept: {', '.join(self.extras)}"]
        for note in self.notes:
            lines += ["", f"Note: {note}"]
        for question in self.questions:
            lines += ["", f"Question: {question.text}"]
        return "\n".join(lines)


@dataclass
class ReadContext:
    con: duckdb.DuckDBPyConnection  # the import's own connection, time zone UTC
    tmp: Path  # scratch directory on the target disk
    threads: int
    count: Callable[[str, int], None]  # report rows lost or changed: count("bad_json_member", 1)
    progress: Callable[[float, str], None]  # 0..1 and a short text
    note: Callable[[str], None] = lambda text: None  # for the user to know, e.g. names of damaged files


@dataclass
class TrackData:
    """``points`` has the columns of POINT_SCHEMA (missing optional ones are filled with null) plus ``extras``.

    A relation must come from ``ctx.con``. Rows may be in any order.

    The engine applies the area and the time range again, so a reader may leave out only what is cheap to leave out.
    It must then report the number of rows, and rows cut out of the middle of a track with ``removed_before``.
    """

    points: duckdb.DuckDBPyRelation | pa.RecordBatchReader | pa.Table
    extras: list[str] = field(default_factory=list)
    # Called after points were consumed, because archives know these only at the end.
    aircraft: Callable[[], pa.Table | None] = lambda: None
    flights: Callable[[], pa.Table | None] = lambda: None
    # The rows come from a finished recording, as in our own exports: what looks like a repeated position is real, and rows
    # with the same flight key are one flight, however long the pause between them.
    settled: bool = False


@runtime_checkable
class TrajectoryReader(Protocol):
    id: str
    title: str

    def inspect(
        self, con: duckdb.DuckDBPyConnection, inputs: Sequence[Path], options: ImportOptions
    ) -> Inspection | None:
        """Return None if these files are not for this reader. Raise ReaderError if they are, but are damaged."""
        ...

    def read(self, inspection: Inspection, options: ImportOptions, ctx: ReadContext) -> TrackData: ...


class ReaderError(ValueError):
    """A problem with the user's files or options, with a message meant for the user."""


_registered: dict[str, TrajectoryReader] = {}


def register(reader):
    """Add a reader; also usable as a class decorator."""
    instance = as_reader(reader)
    _registered[instance.id] = instance
    return reader


def as_reader(reader) -> TrajectoryReader:
    instance = reader() if isinstance(reader, type) else reader
    if not isinstance(instance, TrajectoryReader):
        raise TypeError(f"{reader!r} needs id, title, inspect() and read()")
    return instance


@cache
def _installed() -> tuple[dict[str, TrajectoryReader], dict[str, str]]:
    """The readers of installed packages, and the names of those that cannot be loaded with the reason.

    A package that broke with an update must not make all other readers unusable.
    """
    found, broken = {}, {}
    for entry in entry_points(group="visualizair.trajectory_readers"):
        try:
            instance = as_reader(entry.load())
        except Exception as error:
            broken[entry.name] = f"{type(error).__name__}: {error}"
            package = entry.dist.name if entry.dist else entry.value
            warnings.warn(
                f"The reader {entry.name!r} of the package {package} cannot be used ({broken[entry.name]})",
                stacklevel=2,
            )
        else:
            found[instance.id] = instance
    return found, broken


def readers() -> dict[str, TrajectoryReader]:
    """All readers by id. A reader of a plugin never replaces an installed one, a registered one replaces both."""
    return {**_of_plugins(), **_installed()[0], **_registered}


def _of_plugins() -> dict[str, TrajectoryReader]:
    from ..plugins import readers  # not above: plugins need this module

    return readers()


def find_reader(con, inputs: Sequence[Path], options: ImportOptions) -> tuple[TrajectoryReader, Inspection]:
    """The first reader that recognises the files.

    Registered ones come first, then those of plugins, and last the general table reader.
    """
    available = readers()
    if options.reader:
        if options.reader not in available:
            if reason := _installed()[1].get(options.reader):
                raise ReaderError(
                    f"The reader {options.reader!r} is installed, but cannot be loaded: {reason}"
                )
            raise ReaderError(
                f"There is no reader {options.reader!r}. Available: {', '.join(sorted(available))}"
            )
        available = {options.reader: available[options.reader]}
    installed = _installed()[0]

    def order(reader: TrajectoryReader) -> tuple[bool, bool, bool, str]:
        return reader.id == "tables", reader.id not in _registered, reader.id in installed, reader.id

    for reader in sorted(available.values(), key=order):
        try:
            inspection = reader.inspect(con, inputs, options)
        except ReaderError:
            raise
        except Exception as error:
            if options.reader or reader.id in installed:
                raise
            # A mistake in one plugin must not make the files of all other readers unreadable.
            warnings.warn(
                f"The reader {reader.id!r} failed and is passed over ({type(error).__name__}: {error})",
                stacklevel=2,
            )
            continue
        if inspection is not None:
            check_inspection(reader, inspection)
            return reader, inspection
    raise ReaderError(f"No reader recognises {inputs[0]}. Tried: {', '.join(sorted(available))}")


def check_inspection(reader: TrajectoryReader, inspection: Any) -> None:
    """Explain mistakes in readers written by others here, where the cause is still known."""
    if not isinstance(inspection, Inspection):
        problem = (
            f"inspect() returned {inspection!r}, but must return an Inspection, or None for files of others"
        )
    elif not inspection.files or not all(isinstance(file, Path) for file in inspection.files):
        problem = "Inspection.files must be a list of at least one Path"
    elif inspection.licence is not None and not isinstance(inspection.licence, Licence):
        problem = f"Inspection.licence is {inspection.licence!r}, but must be a Licence"
    else:
        return
    raise ReaderError(f"The reader {reader.id!r} has an error: {problem}")
