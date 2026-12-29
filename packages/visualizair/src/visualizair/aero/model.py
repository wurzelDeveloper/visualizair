"""What aeronautical data is: the records, and what sources and readers have to offer.

Two questions are kept apart. An ``AeroSource`` knows *where* data comes from; it is the only part that uses the network.
An ``AeroReader`` knows *how* a file is read; it turns files into records and never looks at the network or at licences.

Readers pass on what the file says. Everything that is the same for all of them happens once, in the core: checking each
record, metres and texts for heights, repairing shapes and cutting them at 180 degrees, finding covered parts, storing.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from ..sources.base import ReaderError

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry

#: The largest country of openAIP has 30 MB. Python needs about ten times as much memory for the parsed file.
MAX_JSON_BYTES = 200 << 20

# ---------------------------------------------------------------- words

#: Every kind of airspace with the group it belongs to. The groups are what filters, colours and legends go by.
KINDS: dict[str, str] = {
    "fir": "region",
    "uir": "region",
    "cta": "controlled",
    "uta": "controlled",
    "tma": "controlled",
    "ctr": "controlled",
    "airway": "controlled",
    "class_area": "controlled",  # an area that only has a class and no other name for what it is
    "sector": "atc",
    "delegation": "atc",
    "free_route": "atc",
    "atz": "aerodrome",
    "info_zone": "aerodrome",  # traffic information zone or area, with or without a radio
    "fis_sector": "information",
    "vfr_sector": "information",
    "tmz": "equipment",
    "rmz": "equipment",
    "prohibited": "special_use",
    "restricted": "special_use",
    "danger": "special_use",
    "tra": "special_use",
    "tsa": "special_use",
    "alert": "special_use",
    "warning": "special_use",
    "adiz": "special_use",
    "mil_training": "special_use",
    "mil_route": "special_use",
    "protected": "special_use",  # overflight restricted for people, animals or nature
    "activity": "activity",  # what goes on there is in ``Airspace.activity``
    "drone_zone": "activity",  # only for unmanned aircraft: the flight restriction zones of British airports
    "planning": "planning",  # only for flight plans, such as buffer zones
    "other": "other",
}
#: Kinds of the group "controlled" whose classes are all F or G. See ``group_of``.
UNCONTROLLED = "uncontrolled"
GROUPS = (*dict.fromkeys(KINDS.values()), UNCONTROLLED)
CLASSES = ("A", "B", "C", "D", "E", "F", "G")
ACTIVITIES = (
    *("gliding", "parachute", "aerobatics", "hang_gliding", "ultralight", "aeroclub", "uav", "balloon"),
    *("shooting", "laser", "gas", "military", "other"),
)
NAVAID_KINDS = (
    *("vor", "vor_dme", "vortac", "dme", "tacan", "ndb", "ndb_dme"),
    *("ils", "loc", "mls", "marker", "df", "other"),
)
POINT_KINDS = ("ifr", "vfr", "other")
#: "other" is any line that is not one of these, such as a line of a study.
PROCEDURE_KINDS = ("sid", "star", "approach", "vfr_route", "other")
#: What a part of a procedure is for. "common": for all runways and directions.
PART_ROLES = ("common", "runway", "enroute", "approach", "final", "missed")
#: How a height or speed that is published for a leg is meant.
RULES = ("at", "at_or_above", "at_or_below", "between")
#: Types of ``Leg`` that are a hold: until a height, once around, until told otherwise.
HOLDS = ("HA", "HF", "HM")

Unit = Literal["FT", "M", "FL"]
#: SFC: above ground. MSL: above mean sea level. STD: pressure altitude. W84: above the WGS84 ellipsoid.
Reference = Literal["SFC", "MSL", "STD", "W84"]
#: How far a height can be compared with the pressure altitude of an aircraft, see ``heights.basis``.
Basis = Literal[
    "surface", "above_ground", "msl", "pressure", "ellipsoid", "assumed_msl", "unlimited", "missing"
]
Severity = Literal["rejected", "warning", "info"]

Progress = Callable[[float, str], None]


class AeroError(ReaderError):
    """Something the user has to know or do, in words for the user."""


class AeroMissing(AeroError):
    """This set, or this airspace in it, does not exist (any more)."""


# ---------------------------------------------------------------- records


@dataclass(slots=True)
class Limit:
    """A height as published. The core adds metres, ``Basis`` and a text.

    ``Limit()`` is a limit that is not published. That is never the same as unlimited: ``Limit(unlimited=True)``. If the
    source writes a number for unlimited, keep it: ``Limit(999, "FL", "STD", unlimited=True)``. The ground is
    ``Limit(0, "FT", "SFC")``.

    A unit or reference that is not one of ``Unit`` and ``Reference`` is passed on as it stands in the file
    ("OTHER:AGL_AMSL"): the core keeps it in the text and reports it.
    """

    value: float | None = None
    unit: str | None = None
    #: None: the source does not say. The core then takes MSL for feet and metres, and says that it did.
    ref: str | None = None
    #: What belongs to the limit in words: "at least 1000 ft AGL", "as per AUP".
    note: str | None = None
    unlimited: bool = False


@dataclass(slots=True)
class Volume:
    """One shape with one pair of limits and one class."""

    #: Shapely polygon or multipolygon, longitude and latitude in degrees (WGS84). Holes are allowed. Do not repair, orient
    #: or cut it at 180 degrees: the core does. None if there is no shape; say why with an ``Issue``.
    geometry: BaseGeometry | None
    lower: Limit = field(default_factory=Limit)
    upper: Limit = field(default_factory=Limit)
    #: "A" to "G", None if the source gives none. Another text makes an issue.
    icao_class: str | None = None


#: Days of a ``Period``. The last ones are those of AIXM.
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
SPECIAL_DAYS = {
    "ANY": "every day",
    "WORK_DAY": "working days",
    "BEF_WORK_DAY": "days before a working day",
    "AFT_WORK_DAY": "days after a working day",
    "HOL": "public holidays",
    "BEF_HOL": "days before a public holiday",
    "AFT_HOL": "days after a public holiday",
    "BUSY_FRI": "busy Fridays",
}


@dataclass(slots=True)
class Period:
    """One line of a timetable, such as "Mon to Sat, 04:45 to 23:00 UTC, 27 Mar to 29 Oct"."""

    #: One of ``DAYS`` or ``SPECIAL_DAYS``. ``day_til``: last day of a range. None: every day.
    day: str | None = None
    day_til: str | None = None
    #: "MM-DD" for every year, "YYYY-MM-DD" for one, or "SDLST" and "EDLST" for start and end of summer time.
    from_date: str | None = None
    to_date: str | None = None
    #: "HH:MM". 00:00 to 00:00 and 00:00 to 24:00 both are the whole day.
    start: str | None = None
    end: str | None = None
    #: Instead of a time, or with it whichever is ``start_which``: "SR" sunrise, "SS" sunset.
    start_event: str | None = None
    end_event: str | None = None
    #: Minutes after the event, negative: before it.
    start_offset: int | None = None
    end_offset: int | None = None
    #: "EARLIEST" or "LATEST" of time and event.
    start_which: str | None = None
    end_which: str | None = None
    #: "UTC", "UTC+1", or "local" for the clock of the place. None: the source does not say.
    zone: str | None = "UTC"
    #: The times are given in winter time and are one hour earlier in UTC during summer time.
    summer_time: bool = False
    #: True: these times are taken out of the others.
    excluded: bool = False
    #: What the fields above cannot hold, in words. It goes into the text.
    note: str | None = None


#: When an airspace is active, apart from its times.
CONDITIONS = {
    "h24": "always",
    "notam": "by NOTAM",
    "on_request": "on request",
    "available": "can be activated",  # AIXM AVBL_FOR_ACTIVATION
    "inactive": "not active",
}


@dataclass(slots=True)
class Activation:
    """One statement on when an airspace is active. It is active if one of several applies."""

    #: One of ``CONDITIONS``, None if only the times say it.
    condition: str | None = None
    periods: list[Period] = field(default_factory=list)
    #: Free text of the source.
    note: str | None = None


@dataclass(slots=True)
class Airspace:
    native_id: str
    name: str
    #: One of ``KINDS``. An unknown one becomes "other" with an issue.
    kind: str
    #: The code of the source, as it stands there: "D_OTHER", or "4 CTR" if it is only a number.
    source_type: str
    volumes: list[Volume]
    #: The file that this comes from. May be left out only if there is a single file.
    document: Document | None = None
    designator: str | None = None
    #: ISO 3166, two letters. None: that of the file.
    country: str | Sequence[str] | None = None
    #: One of ``ACTIVITIES``.
    activity: str | None = None
    military: bool = False
    activation: list[Activation] = field(default_factory=list)
    remarks: str | None = None
    #: Native ids of larger airspaces that this one is a part of. Not for what is subtracted from them.
    parts_of: list[str] = field(default_factory=list)
    #: A part of its shape is not in the files: which one, in words. Shown with the airspace.
    incomplete: str | None = None
    valid_from: dt.datetime | None = None
    valid_to: dt.datetime | None = None


@dataclass(slots=True)
class Navaid:
    native_id: str
    name: str
    ident: str | None
    #: One of ``NAVAID_KINDS``.
    kind: str
    source_type: str
    longitude: float
    latitude: float
    document: Document | None = None
    frequency_khz: float | None = None
    channel: str | None = None
    country: str | None = None


@dataclass(slots=True)
class Point:
    """A reporting point or a waypoint."""

    native_id: str
    name: str
    #: One of ``POINT_KINDS``.
    kind: str
    source_type: str
    longitude: float
    latitude: float
    document: Document | None = None
    compulsory: bool | None = None
    country: str | None = None
    #: The short name if ``name`` is a longer one: "NOVEMBER 1" has "N1".
    ident: str | None = None
    #: ICAO codes of the airports that it belongs to.
    airports: Sequence[str] = ()
    remarks: str | None = None


@dataclass(slots=True)
class Hold:
    """A holding pattern as published, for a leg of one of the types ``HOLDS``. Its path is the inbound track to the fix, if
    the source has it. The core draws the racetrack, see ``holds``, for which all of this may be missing."""

    #: Of the turns, "left" or "right". None: that of the leg.
    side: str | None = None
    #: How long the straight sides are, in time or in metres. Not needed if the leg has a path. None: ``length_m`` of the leg.
    minutes: float | None = None
    length_m: float | None = None
    #: The highest speed. None: that of the leg, if its rule makes it a limit.
    speed_kt: float | None = None
    #: The course to the fix in degrees from true north. None: that of the leg. Leave out one from magnetic north, and say
    #: it in ``Leg.remarks``.
    course: float | None = None
    #: The lowest height for waiting there, which counts if nothing is known about the heights of the way.
    lower: Limit = field(default_factory=Limit)


@dataclass(slots=True)
class Leg:
    """One piece of a procedure, from one fix to the next or to a height."""

    #: Shapely line, longitude and latitude in degrees (WGS84), in the direction of flight; a third coordinate is the
    #: height in metres above mean sea level. None: there is none, as for the first fix of a procedure, or it is not
    #: published. Do not cut it at 180 degrees: the core does.
    path: BaseGeometry | None = None
    #: The two letters of ARINC 424, such as "TF" or "CA".
    type: str | None = None
    #: Names of the fixes, as on the chart.
    start: str | None = None
    end: str | None = None
    #: Longitude and latitude of the fix at the end, if there is one. For a leg without a path: of its fix.
    position: tuple[float, float] | None = None
    #: The heights at the end of the leg.
    lower: Limit = field(default_factory=Limit)
    upper: Limit = field(default_factory=Limit)
    #: One of ``RULES``: the heights are binding. None: the publisher has only calculated them, usually from the gradient
    #: that the procedure is designed for.
    height_rule: str | None = None
    speed_kt: float | None = None
    #: One of ``RULES``, without "between".
    speed_rule: str | None = None
    #: Degrees from true north.
    course: float | None = None
    length_m: float | None = None
    #: "left" or "right"
    turn: str | None = None
    #: True: the fix has to be flown over before the turn. False: the turn may begin before it, and is estimated, see
    #: ``turns``. None: the source does not say.
    fly_over: bool | None = None
    remarks: str | None = None
    #: Metres of the path that the reader has calculated because the source leaves them out, such as a turn.
    calculated_m: float = 0.0
    #: Only for ``HOLDS``.
    hold: Hold | None = None


@dataclass(slots=True)
class ProcedurePart:
    """Legs that follow each other: the way from one runway, the common part, the way in from one direction."""

    legs: list[Leg]
    #: "RW25C", "SULUS"
    name: str | None = None
    #: One of ``PART_ROLES``.
    role: str = "common"
    #: Runways that this part is for: ["25C"].
    runways: Sequence[str] = ()


@dataclass(slots=True)
class Procedure:
    """A published way to fly: a departure, an arrival, an approach, a VFR route. Also any other line on the map."""

    native_id: str
    #: As pilots call it: "AMLUH 4B", "ILS CAT I RWY 23".
    name: str
    #: One of ``PROCEDURE_KINDS``.
    kind: str
    source_type: str
    #: May be empty: some procedures are published in words only.
    parts: list[ProcedurePart]
    document: Document | None = None
    designator: str | None = None
    #: ICAO code.
    airport: str | None = None
    #: All runways that it is for: ["25C", "25L"]. Empty: not known, or for all.
    runways: Sequence[str] = ()
    country: str | None = None
    #: Area navigation is needed. None: not known.
    rnav: bool | None = None
    #: The way in words, as published.
    description: str | None = None
    remarks: str | None = None
    #: What of its way is not in the files, in words. Shown with the procedure.
    incomplete: str | None = None
    valid_from: dt.datetime | None = None
    valid_to: dt.datetime | None = None


@dataclass(slots=True)
class Issue:
    """What could not be used, had to be changed, or should be known. ``rejected``: the record is missing."""

    severity: Severity
    #: Short name of the reason in small letters with _, such as "unknown_unit". The page groups by it.
    code: str
    detail: str = ""
    name: str = ""
    native_id: str | None = None
    document: Document | None = None


Record = Airspace | Navaid | Point | Procedure | Issue


# ---------------------------------------------------------------- files


@dataclass(frozen=True, slots=True)
class Licence:
    name: str
    attribution: str = ""
    url: str = ""
    #: None: not known. It is then treated like True.
    noncommercial: bool | None = None


@dataclass
class Document:
    """One file on this computer, and what is known about it.

    A reader may fill in ``publisher``, ``country``, ``terms`` and the dates if the file states them.
    """

    path: Path
    #: Name for people: "de_asp.geojson", or "uk.zip/airspace.xml".
    name: str
    url: str | None = None
    retrieved: dt.datetime | None = None
    licence: Licence | None = None
    publisher: str | None = None
    country: str | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None
    #: Terms of use, as the publisher has written them into the file.
    terms: str | None = None
    #: Free for the reader, so that ``read`` need not parse again what ``detect`` has parsed.
    cache: dict[str, Any] = field(default_factory=dict, repr=False)

    def head(self, size: int = 65536) -> bytes:
        """The first bytes."""
        if "head" not in self.cache:
            with self.path.open("rb") as file:
                self.cache["head"] = file.read(65536)
        if size > 65536:
            with self.path.open("rb") as file:
                return file.read(size)
        return self.cache["head"][:size]

    def json(self) -> Any:
        """The whole file as JSON, parsed once for all readers. None if it is not JSON or damaged, see ``problem``."""
        if "json" not in self.cache:
            self.cache["json"] = None
            if self.head().lstrip(b"\xef\xbb\xbf \t\r\n")[:1] in (b"{", b"["):
                size = self.path.stat().st_size
                if size > MAX_JSON_BYTES:
                    raise AeroError(
                        f"{self.name} has {size >> 20:,} MB. JSON files can have up to {MAX_JSON_BYTES >> 20} MB, because "
                        "they need many times as much memory. Divide it into several files."
                    )
                try:
                    self.cache["json"] = json.loads(self.path.read_bytes())
                except UnicodeDecodeError:
                    self.cache["problem"] = (
                        "is not in UTF-8, as JSON has to be. Export or save it with that encoding"
                    )
                except json.JSONDecodeError as error:
                    left = (
                        len(error.doc) - error.pos
                    )  # a number or word that is cut off is reported where it begins
                    at_end = error.msg.startswith("Unterminated") or (left < 20 and error.msg != "Extra data")
                    self.cache["problem"] = (
                        "ends in the middle, so a part of it is missing. Download or copy it again"
                        if at_end
                        else f"is damaged: {error.msg} in line {error.lineno}"
                    )
                except (ValueError, RecursionError) as error:
                    self.cache["problem"] = f"cannot be read: {error}"
        return self.cache["json"]

    def problem(self) -> str | None:
        """Why nobody can read this file, as the end of a sentence that begins with its name. None if nothing is known."""
        begin = self.head(1000).lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if not begin:
            return "is empty"
        if begin.startswith((b"<!doctype html", b"<html")):
            return "is a web page, not data. Perhaps the address leads to a page with the download, or asks to sign in"
        return self.cache.get("problem")


@dataclass
class Probe:
    """What readers get to recognise files. It is the same object for all of them, so nothing is parsed twice."""

    documents: list[Document]
    #: What the user has already set, by name of the option.
    given: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class SetFields:
    """What is known about a set as a whole. The user can change all of it before an import."""

    title: str = ""
    country: str | None = None
    publisher: str | None = None
    licence: str | None = None
    attribution: str | None = None
    effective_from: dt.date | None = None


@dataclass
class Match:
    """These files are for this reader."""

    #: 0 to 1. A reader that knows the format says 0.9 or more, one that can try says 0.3.
    confidence: float
    #: "AIXM 5.1.1", "openAIP airspaces"
    title: str
    #: Proposed values of the options, from the data.
    options: dict[str, Any] = field(default_factory=dict)
    #: Names of options that somebody has to confirm, because the file does not say.
    confirm: list[str] = field(default_factory=list)
    #: Values among which the page lets choose, for options that take any text, such as the names of properties.
    choices: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: What is in the files, with numbers: [("airspaces", 1682), ("routes, not read yet", 399)].
    contents: list[tuple[str, int]] = field(default_factory=list)
    fields: SetFields = field(default_factory=SetFields)
    #: The files that ``read`` should get. None: all. The others are named to the user.
    documents: list[Document] | None = None


# ---------------------------------------------------------------- what plugins can add


class NoOptions(BaseModel):
    """For readers that need none."""


@runtime_checkable
class AeroReader(Protocol):
    """Turns files into records.

    Mistakes in one record must not stop the others: catch them and yield an ``Issue``. The core checks every record again.
    """

    id: str
    title: str
    #: Pydantic model with a default for every field. The page makes a form from it.
    Options: type[BaseModel]

    def detect(self, probe: Probe) -> Match | None:
        """None if these files are for somebody else. ``AeroError`` if they are for this reader, but it must refuse them."""
        ...

    def read(self, documents: Sequence[Document], options: Any) -> Iterable[Record]: ...


class FetchContext(Protocol):
    """What a source gets to download with."""

    def get(self, url: str, *, optional: bool = False) -> Document | None:
        """Downloads a file, or takes the one of last time if it has not changed on the server.

        Only https, and only from ``hosts`` of the source. The document has the licence and title of the source; change them
        if this file has others. ``optional``: None if there is no such file, instead of an error.
        """
        ...


@runtime_checkable
class AeroSource(Protocol):
    """Somebody who offers files for download, country by country."""

    id: str
    title: str
    licence: Licence
    url: str
    #: What to know before downloading.
    note: str
    #: Names of the servers that files may come from: ("s3.openaip.net",).
    hosts: tuple[str, ...]

    def countries(self) -> Sequence[str]:
        """ISO codes of the countries on offer, two letters. Must not use the network."""
        ...

    def fetch(self, ctx: FetchContext, country: str) -> list[Document]:
        """The files of one country. A reader recognises them like files of the user."""
        ...


# ---------------------------------------------------------------- helpers


def group_of(kind: str, classes: Iterable[str | None]) -> str:
    """The group of an airspace, from its kind and the classes of all its volumes.

    A class area, CTA or TMA with only F or G is not controlled. An ATZ or a danger area in class G stays what it is.
    """
    group = KINDS[kind]
    given = {icao_class for icao_class in classes if icao_class}
    return UNCONTROLLED if group == "controlled" and given and given <= {"F", "G"} else group


def as_reader(reader: Any) -> AeroReader:
    """The object of a class, checked. ``AeroError`` says what is missing."""
    made = _made(reader, "reader", ("id", "title", "Options", "detect", "read"), ("detect", "read"))
    if not (isinstance(made.Options, type) and issubclass(made.Options, BaseModel)):
        raise AeroError(f"Options of the reader {made.id} must be a Pydantic model")
    needed = [name for name, option in made.Options.model_fields.items() if option.is_required()]
    if needed:
        raise AeroError(f"Options of the reader {made.id} need a default: {', '.join(needed)}")
    return made


def as_source(source: Any) -> AeroSource:
    """The object of a class, checked. ``AeroError`` says what is missing."""
    names = ("id", "title", "licence", "url", "note", "hosts", "countries", "fetch")
    made = _made(source, "source", names, ("countries", "fetch"))
    if not isinstance(made.licence, Licence):
        raise AeroError(f"licence of the source {made.id} must be a vz.aero.Licence")
    if isinstance(made.hosts, str) or not all(isinstance(host, str) for host in made.hosts):
        raise AeroError(
            f'hosts of the source {made.id} must be a list of server names, such as ("data.example.org",)'
        )
    return made


def _made(given: Any, what: str, names: Sequence[str], methods: Sequence[str]) -> Any:
    label = getattr(given, "__name__", repr(given))
    try:
        made = given() if isinstance(given, type) else given
    except TypeError as error:
        raise AeroError(f"{label} must be a class that can be made without arguments: {error}") from error
    if missing := [name for name in names if not hasattr(made, name)]:
        raise AeroError(f"{label} is not a {what} for aeronautical data: it has no {', '.join(missing)}")
    if wrong := [name for name in methods if not callable(getattr(made, name))]:
        raise AeroError(f"{label}: {', '.join(wrong)} must be a function")
    if not isinstance(made.id, str) or not made.id.replace("-", "").replace("_", "").isalnum():
        raise AeroError(f"{made.id!r} cannot be the id of a {what}: use small letters, digits, - and _")
    return made
