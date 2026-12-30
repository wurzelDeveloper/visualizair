"""What the user can choose for a download from OpenSky's history, and what of it is refused before anybody is asked."""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import visualizair as vz
from pydantic import BaseModel, Field, field_validator, model_validator

from .about import NAME

FIRST_DAY = dt.date(2016, 1, 1)
#: Of one download.
MOST_DAYS = 31
#: The same for a list of aircraft or the flights of an airport, unless the area is small. Nobody knows yet how much of the
#: table OpenSky reads for them.
MOST_HOURS_LISTED = 168
#: Square degrees times hours that one download may have, with ``MARGIN``. OpenSky suspends accounts that take its tables out
#: in bulk. Germany for two days fits, or Europe for two hours, but no such country for a week.
MOST = 6500
#: Around the area, in degrees. An aircraft that leaves it for a moment would otherwise get a straight line to where it comes
#: back. A longer absence breaks the line anyway.
MARGIN = 0.15
MOST_AIRCRAFT = 50
MOST_CODES = 20
#: Stands for no airport, but the engine's list has it, at the North Pole.
NOWHERE = "XXXX"
#: The table has metres.
FOOT_M = 0.3048

#: Few people need such a field, so the page folds it away.
_ADVANCED = {"advanced": True}


class Options(BaseModel):
    date: dt.date = Field(
        dt.date(2026, 10, 1), title="Day (UTC)", description="From 2016-01-01 on, best at least two days ago"
    )
    start: str = Field("09:00", title="From (UTC)", description="Time of day such as 14:30")
    hours: int = Field(
        1, ge=1, le=MOST_DAYS * 24, title="Hours", description="Counted from this time on, also over midnight"
    )
    days: int = Field(
        0,
        ge=0,
        le=MOST_DAYS,
        title="Or whole days",
        description="0: the hours above. Otherwise so many days from 00:00 UTC on, and the time and hours above do not count",
    )
    airport: str = Field(
        "", title="Airport (ICAO code)", description="Such as EDDH. Empty: the area below counts"
    )
    traffic: Literal["around", "flights"] = Field(
        "around",
        title="Traffic of the airport",
        description="around: everything within the radius. flights: only flights to or from it, wherever they are",
    )
    radius: int = Field(
        25,
        ge=5,
        le=100,
        title="Radius around the airport [NM]",
        description="Half the side of a square. It counts for traffic around an airport",
    )
    every: Literal[1, 2, 5, 10, 30] = Field(
        1,
        title="One position every ... seconds",
        description="A larger number makes the recording smaller and the queries shorter",
        json_schema_extra=_ADVANCED,
    )
    min_altitude: int = Field(
        0,
        ge=0,
        le=100_000,
        title="Not below [ft]",
        description="Barometric altitude. 0: no limit. With a limit, positions without an altitude are left out",
        json_schema_extra=_ADVANCED,
    )
    max_altitude: int = Field(
        0,
        ge=0,
        le=100_000,
        title="Not above [ft]",
        description="Barometric altitude. 0: no limit. Positions on the ground or without an altitude stay",
        json_schema_extra=_ADVANCED,
    )
    # The page gives a field over its whole width to texts that can be so long.
    squawk: str = Field(
        "",
        max_length=200,
        title="Transponder codes",
        description=f"Up to {MOST_CODES}, such as 7000 for VFR flights in Germany. Empty: all",
        json_schema_extra=_ADVANCED,
    )
    aircraft: str = Field(
        "",
        max_length=600,
        title="Aircraft (ICAO 24-bit addresses)",
        description=f"Up to {MOST_AIRCRAFT}, such as 3c6444, 4b1815. Empty: all",
        json_schema_extra=_ADVANCED,
    )

    @field_validator("start", mode="before")
    @classmethod
    def _time_of_day(cls, value: object) -> object:
        if not isinstance(value, str) or not re.fullmatch(
            r"([01]?\d|2[0-3]):[0-5]\d", value.strip(), re.ASCII
        ):
            raise ValueError("needs a time of day such as 14:30")
        return value.strip().zfill(5)

    # What follows goes into a query, so nothing else gets through.

    @field_validator("airport", mode="before")
    @classmethod
    def _icao_code(cls, value: object) -> object:
        code = value.strip().upper() if isinstance(value, str) else value
        if code != "" and not (isinstance(code, str) and re.fullmatch("[A-Z0-9]{4}", code, re.ASCII)):
            raise ValueError("needs the ICAO code with four letters, such as EDDH for Hamburg")
        return code

    @field_validator("squawk", mode="before")
    @classmethod
    def _codes(cls, value: object) -> object:
        if isinstance(value, int) and not isinstance(value, bool):  # squawk=7000 in Python
            value = f"{value:04d}"
        return _listed(value, "[0-7]{4}", MOST_CODES, "codes of four digits from 0 to 7, such as 7000")

    @field_validator("aircraft", mode="before")
    @classmethod
    def _addresses(cls, value: object) -> object:
        return _listed(value, "[0-9a-f]{6}", MOST_AIRCRAFT, "addresses of six digits 0 to f, such as 3c6444")

    @model_validator(mode="after")
    def _whole_days(self) -> Options:
        """The recording says later what was asked for, and there must not be a time that did not count."""
        if self.days:
            self.start, self.hours = "00:00", 24 * self.days
        return self

    @property
    def codes(self) -> list[str]:
        return self.squawk.split(", ") if self.squawk else []

    @property
    def addresses(self) -> list[str]:
        return self.aircraft.split(", ") if self.aircraft else []

    @property
    def is_flights(self) -> bool:
        """Only the flights to and from the airport."""
        return self.traffic == "flights" and bool(self.airport)

    @property
    def is_around(self) -> bool:
        return self.traffic == "around" and bool(self.airport)

    def period(self) -> tuple[int, int]:
        """Without the end."""
        clock = dt.time() if self.days else dt.time.fromisoformat(self.start)
        begin = dt.datetime.combine(self.date, clock, dt.UTC)
        try:
            end = begin + (dt.timedelta(days=self.days) if self.days else dt.timedelta(hours=self.hours))
        except OverflowError:
            raise vz.DownloadError("There are no recordings of this day.", "date") from None
        return int(begin.timestamp()), int(end.timestamp())


def _listed(value: object, pattern: str, most: int, what: str) -> str:
    """Separated by commas or spaces. Always written in the same way, so that a download finds what it has begun."""
    if not isinstance(value, str):
        raise ValueError(f"needs {what}, separated by commas")
    found = list(dict.fromkeys(filter(None, re.split(r"[\s,;]+", value.lower()))))
    if wrong := [one for one in found if not re.fullmatch(pattern, one, re.ASCII)]:
        raise ValueError(f"needs {what}, separated by commas, and {wrong[0][:20]!r} is none")
    if len(found) > most:
        raise ValueError(f"can have at most {most}, and these are {len(found)}")
    return ", ".join(found)


# --- Where ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    south: float
    north: float
    west: float
    #: Of longitude, eastwards from ``west``.
    width: float

    @classmethod
    def of(cls, area: vz.Area) -> Box:
        """The area with ``MARGIN`` around it. The import cuts it exactly."""
        south, north = max(area.south - MARGIN, -90.0), min(area.north + MARGIN, 90.0)
        beside = MARGIN / _shrunk(max(abs(south), abs(north)))
        width = (area.east - area.west) % 360 or (0.0 if area.east == area.west else 360.0)
        return cls(south, north, area.west - beside, min(width + 2 * beside, 360.0))

    @classmethod
    def around(cls, place: tuple[float, float], miles: float) -> Box:
        """``miles`` to each side of a place. A nautical mile is a minute of latitude."""
        latitude, longitude = place
        high = miles / 60
        beside = high / _shrunk(latitude)
        return cls(
            max(latitude - high, -90.0),
            min(latitude + high, 90.0),
            longitude - beside,
            min(2 * beside, 360.0),
        )

    @property
    def size(self) -> float:
        """Square degrees."""
        return (self.north - self.south) * self.width

    def meets(self, other: Box) -> bool:
        apart = (other.west - self.west) % 360
        beside = apart <= self.width or 360 - apart <= other.width
        return beside and self.south <= other.north and other.south <= self.north


def _shrunk(latitude: float) -> float:
    """What is left of a degree of longitude. Beyond 85 degrees that is little."""
    return math.cos(math.radians(min(abs(latitude), 85.0)))


@lru_cache(maxsize=64)
def place_of(airport: str) -> tuple[float, float] | None:
    """Latitude and longitude from the engine's own list."""
    if airport == NOWHERE:
        return None
    import pyarrow.parquet as pq
    from visualizair.airports import FILE

    found = pq.read_table(FILE, columns=["latitude", "longitude"], filters=[("airport", "=", airport)])
    return next(((row["latitude"], row["longitude"]) for row in found.to_pylist()), None)


def boxes_of(options: Options, area: vz.Area | None) -> list[Box]:
    """Where a position has to be, in all of them at once. None: anywhere."""
    boxes = [Box.of(area)] if area else []
    if options.is_around:
        place = place_of(options.airport)
        if place is None:
            raise vz.DownloadError(
                f"The list of airports has no {options.airport}. Check the ICAO code, or leave it empty and choose an area.",
                "airport",
            )
        boxes.append(Box.around(place, options.radius))
        if area and not boxes[0].meets(boxes[1]):
            raise vz.DownloadError(
                f"{options.airport} with {options.radius} NM around it is not in this area. Empty the area, or choose another"
                " airport.",
                "area",
            )
    return boxes


# --- What is refused --------------------------------------------------------------------------------------------------


def check(options: Options, area: vz.Area | None, now: Callable[[], dt.datetime]) -> list[Box]:
    """``DownloadError`` with the field that is wrong. Otherwise the boxes."""
    begin, end = options.period()
    if options.date < FIRST_DAY:
        raise vz.DownloadError("This source has recordings from 2016-01-01 on. Choose a later day.", "date")
    if end > now().timestamp():
        what = "days" if options.days else "hours"
        raise vz.DownloadError(
            f"The {what} that you have chosen end at {dt.datetime.fromtimestamp(end, dt.UTC):%H:%M on %Y-%m-%d} UTC, which is"
            " not over yet. Choose an earlier time.",
            "date",
        )
    if options.traffic == "flights" and not options.airport:
        raise vz.DownloadError(
            "Flights to and from which airport? Enter its ICAO code, such as EDDH.", "airport"
        )
    if options.max_altitude and options.min_altitude > options.max_altitude:
        raise vz.DownloadError(
            f"No altitude is above {options.min_altitude:,} and below {options.max_altitude:,} ft. Exchange the two numbers.",
            "min_altitude",
        )
    if not (area or options.airport or options.aircraft):
        raise vz.DownloadError("Needs an airport, a list of aircraft or an area.", "area")
    boxes = boxes_of(options, area)
    hours, field = (end - begin) // 3600, "days" if options.days else "hours"
    size = min((box.size for box in boxes), default=math.inf)
    if not (options.is_flights or options.aircraft):
        _check_amount(size, hours, field, by_radius=options.is_around)
    elif hours > MOST_HOURS_LISTED and size * hours > MOST:
        raise vz.DownloadError(
            f"{'Flights of an airport' if options.is_flights else 'A list of aircraft'} can have"
            f" {length_text(MOST_HOURS_LISTED)} at most in one download, because {NAME} looks through all of its traffic for"
            " them. Choose fewer days, or a small area as well.",
            field,
        )
    return boxes


def _check_amount(size: float, hours: int, field: str, by_radius: bool) -> None:
    """Refuses what comes close to a copy of the table. OpenSky wants smaller downloads, and it is not its limit but ours."""
    if size * hours <= MOST:
        return
    rule = (
        f"{NAME} does not allow bulk downloads of large regions from this database, and it suspends accounts that go on with"
        " them (rule 6 at https://openskynetwork.github.io/opensky-api/trino.html)."
    )
    more = f"If your research needs more, ask {NAME} for another way: contact@opensky-network.org"
    if size > MOST:
        raise vz.DownloadError(
            f"This area is too large even for one hour. {rule} Choose at most {MOST:,} square degrees. Germany has about 90,"
            f" and Europe with its seas 2,000 to 3,000. {more}",
            "area",
        )
    here = "with this radius" if by_radius else "with the small margin that is downloaded around it"
    raise vz.DownloadError(
        f"{length_text(hours)} of this area are too much for one download. {rule} This area fits for up to"
        f" {length_text(int(MOST // size))}, and {length_text(hours)} fit for up to {MOST // hours:,} square degrees (Germany"
        f" has about 90, this area {size:,.0f} {here}). Flights of an airport and lists of aircraft can have a week in any area. {more}",
        field,
    )


def counted(number: int, what: str) -> str:
    return f"{number:,} {what}{'' if number == 1 else 's'}"


def length_text(hours: int) -> str:
    return counted(hours // 24, "day") if hours >= 48 and hours % 24 == 0 else counted(hours, "hour")
