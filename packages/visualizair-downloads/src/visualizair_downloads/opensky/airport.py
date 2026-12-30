"""The flights of an airport on one day, from OpenSky: first the list, then the track of each flight.

Tracks are what costs credits, and a normal account gets some 130 older ones a day. So every answer is kept, and a download
that has used up the credits goes on when there are new ones.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import visualizair as vz
from pydantic import BaseModel, Field, field_validator
from visualizair import patient

from .about import DAILY_CREDITS, NAME, RestSource
from .history import _schema, _write

#: OpenSky has tracks of 30 days, and a flight that lands on the oldest day has begun before it.
OLDEST_DAY = 29
TRACKS_S = 30 * 86_400
#: What a question about a finished day costs. Younger ones are cheaper.
PRICE = 30
#: The list and the track of a flight do not always agree on its first and last second. What is further outside belongs to
#: another flight, or to the time on the apron.
MARGIN_S = 900
#: In a track, points are at most 15 minutes apart. A longer hole is a time without contact, and gets no line.
LINE_GAP_S = 16 * 60
#: No hole divides a flight that OpenSky says is one.
MAX_GAP_S = 2 * 86_400
#: The answers, for a download that goes on. An import of the folder passes over names with a dot.
_ANSWERS = ".answers"
_TRACKS = "opensky-tracks.parquet"
#: So many call signs are named in a note.
_NAMED = 10
COLUMNS = {
    "time": "int64",
    "icao24": "string",
    "latitude": "double",
    "longitude": "double",
    "baro_altitude": "double",
    "true_track": "double",
    "on_ground": "bool",
    "callsign": "string",
    "first_seen": "int64",
    "last_seen": "int64",
    "origin": "string",
    "destination": "string",
}
_QUESTIONS = {"arrivals": "arrival", "departures": "departure"}

#: Time, latitude, longitude, altitude, direction, on the ground.
Point = list[Any]


def _two_days_ago() -> dt.date:
    """The youngest day whose list is ready at any time of today."""
    return _now().date() - dt.timedelta(days=2)


class Options(BaseModel):
    airport: str = Field("", title="Airport (ICAO code)", description="Such as EDDH for Hamburg")
    # Not a fixed day, because OpenSky forgets every one after a month.
    date: dt.date = Field(
        default_factory=_two_days_ago,
        title="Day (UTC)",
        description=f"From {OLDEST_DAY} days ago until yesterday, which is ready only in the course of today",
        json_schema_extra=lambda schema: schema.update(default=str(_two_days_ago())),
    )
    direction: Literal["both", "arrivals", "departures"] = Field("both", title="Flights")
    flights: int = Field(
        100,
        ge=1,
        le=1000,
        title="At most so many flights",
        description=f"The first ones of the day. Each costs up to {PRICE} credits",
    )

    @field_validator("airport", mode="before")
    @classmethod
    def _icao_code(cls, value: object) -> object:
        code = value.strip().upper() if isinstance(value, str) else value
        if code != "" and not (isinstance(code, str) and re.fullmatch("[A-Z0-9]{4}", code, re.ASCII)):
            raise ValueError("needs the ICAO code with four letters, such as EDDH for Hamburg")
        return code


@dataclass(frozen=True)
class Flight:
    icao24: str
    first_seen: int
    last_seen: int
    callsign: str | None
    origin: str | None
    destination: str | None
    #: When it was at the airport.
    there: int

    @property
    def file(self) -> str:
        return f"{self.icao24}-{self.first_seen}.json"


class OpenskyAirport(RestSource):
    id = "opensky-airport"
    title = "OpenSky, flights at an airport"
    note = (
        "Arrivals and departures of one day of the last month, with origin and destination. The tracks are simplified: few"
        " points, no speed. It needs an API client, which everybody with an account at OpenSky can make."
    )
    area = "none"
    Options = Options

    def estimate(self, options: Options, area: None) -> vz.Estimate:
        if not options.airport:
            raise vz.DownloadError("Enter the ICAO code of an airport, such as EDDH for Hamburg.", "airport")
        today = _now().date()
        if options.date >= today:
            raise vz.DownloadError(
                f"{NAME} makes the list of flights after the day (UTC). Choose yesterday or an earlier day.",
                "date",
            )
        if (today - options.date).days > OLDEST_DAY:
            raise vz.DownloadError(
                f"{NAME} has tracks of the last month only. Choose a day from {today - dt.timedelta(days=OLDEST_DAY)} on.",
                "date",
            )
        lists = len(_directions(options))
        cost = options.flights * PRICE
        texts = [
            f"At most {cost:,} credits for the tracks of {_flights(options.flights)} and {lists * PRICE} for the list of"
            f" flights. A normal account has {DAILY_CREDITS:,} per day for each of the two."
        ]
        if cost > DAILY_CREDITS:
            texts.append(
                "If the credits run out, the download stops, and the same download goes on when there are new ones."
            )
        if (today - options.date).days == 1:
            texts.append(
                "The flights of yesterday are ready only in the course of today, so some can be missing."
            )
        direction = "" if options.direction == "both" else f"-{options.direction}"
        return vz.Estimate(" ".join(texts), name=f"opensky-{options.airport}-{options.date}{direction}")

    def fetch(self, ctx: vz.DownloadContext, options: Options) -> vz.Download:
        return _Fetching(ctx, options).all()


class _Fetching:
    def __init__(self, ctx: vz.DownloadContext, options: Options):
        from .rest import Rest

        self._ctx, self._options = ctx, options
        self._answers = ctx.folder / _ANSWERS
        self._done = 0.0
        self._opensky = Rest(ctx, self._say)

    def _say(self, text: str) -> None:
        self._ctx.progress(self._done, text)

    def all(self) -> vz.Download:
        listed = self._flights()
        chosen = listed[: self._options.flights]
        tracks, without, failed = self._tracks(chosen)
        self._done = 1.0
        self._say("Putting the tracks together")
        rows, outside, empty = rows_of(tracks)
        without += empty
        if not rows:
            for flight in without:  # perhaps OpenSky has them later
                patient.unlink(self._answers / flight.file)
            raise vz.DownloadError(
                f"{NAME} lists {_flights(len(listed))} of {self._options.airport} on {self._options.date}, but has no track of"
                f" {'it' if len(chosen) == 1 else 'them'}. Try another day, or try again later."
            )
        import pyarrow as pa

        schema, path = _schema(COLUMNS), self._ctx.folder / _TRACKS
        _write(path, schema, iter(pa.Table.from_pylist(rows, schema).to_batches()))
        return vz.Download(
            [path],
            {
                "profile": "opensky-tracks",
                "source_name": "OpenSky Network",
                "line_gap_s": LINE_GAP_S,
                "max_gap_s": MAX_GAP_S,
            },
            self._notes(listed, chosen, without, failed, outside),
        )

    # --- The list ---------------------------------------------------------------------------------------------------

    def _flights(self) -> list[Flight]:
        """In the order in which they were at the airport."""
        options, found = self._options, dict[tuple[str, int], Flight]()
        for direction in _directions(options):
            for flight in self._list(direction):
                key = flight.icao24, flight.first_seen
                # Somebody who leaves and comes back is in both lists.
                if key not in found or flight.there < found[key].there:
                    found[key] = flight
        if not found:
            patient.remove_folder(self._answers)  # the next try asks again
            raise vz.DownloadError(
                f"{NAME} has no {_what(options)} of {options.airport} on {options.date}. Check the ICAO code and the day."
                + (
                    " The flights of yesterday may not be ready yet."
                    if (_now().date() - options.date).days == 1
                    else " Not every airport has receivers near it."
                )
            )
        return sorted(found.values(), key=lambda flight: (flight.there, flight.icao24, flight.first_seen))

    def _list(self, direction: str) -> list[Flight]:
        file = self._answers / f"{direction}.json"
        if (known := _read(file)) is not None:
            return [Flight(**flight) for flight in known]
        options = self._options
        begin = int(dt.datetime.combine(options.date, dt.time(), dt.UTC).timestamp())
        self._say(f"Asking {NAME} for the {direction} of {options.airport}")
        flights = self._opensky.get(
            f"/flights/{_QUESTIONS[direction]}",
            # Not until midnight, which is already the next day. OpenSky counts days.
            {"airport": options.airport, "begin": begin, "end": begin + 86_400 - 1},
            lambda answer: flights_in(answer, direction),
            nothing=[],
        )
        self._keep(file, [asdict(flight) for flight in flights])
        return flights

    # --- The tracks -------------------------------------------------------------------------------------------------

    def _tracks(
        self, flights: Sequence[Flight]
    ) -> tuple[list[tuple[Flight, list[Point]]], list[Flight], list[Flight]]:
        """Those that there are, the flights without one, and those for which there was no usable answer."""
        from .rest import QuotaUsedUp

        tracks, without, failed = [], [], []
        # The oldest first, because OpenSky forgets them while a download waits for credits.
        for number, flight in enumerate(sorted(flights, key=lambda flight: flight.first_seen)):
            self._done = number / len(flights)
            try:
                points = self._track(number, len(flights), flight)
            except QuotaUsedUp as error:
                raise QuotaUsedUp(
                    f"Downloaded: {number:,} of {_flights(len(flights))}. {error} Then start the same download again."
                ) from None
            if points is None:
                failed.append(flight)
            elif points:
                tracks.append((flight, points))
            else:
                without.append(flight)
        return tracks, without, failed

    def _track(self, number: int, flights: int, flight: Flight) -> list[Point] | None:
        file = self._answers / flight.file
        if (known := _read(file)) is not None:
            return known
        # Any moment of the flight will do, and the middle is certainly one.
        middle = (flight.first_seen + flight.last_seen) // 2
        if middle < _now().timestamp() - TRACKS_S:
            return []
        left = "" if self._opensky.credits is None else f", {self._opensky.credits:,} credits left"
        self._say(
            f"Track of {flight.callsign or flight.icao24} ({number + 1:,} of {flights:,} flights{left})"
        )
        points = self._opensky.try_get(
            "/tracks/all",
            {"icao24": flight.icao24, "time": middle},
            lambda answer: points_in(answer, flight.icao24),
            nothing=[],
        )
        if points is not None:
            self._keep(file, points)
        return points

    def _keep(self, file: Path, content: Any) -> None:
        self._answers.mkdir(exist_ok=True)
        new = file.with_name(f"{file.name}.new")
        new.write_text(json.dumps(content, allow_nan=False), encoding="utf-8")
        patient.replace(new, file)

    # --- Texts ------------------------------------------------------------------------------------------------------

    def _notes(
        self,
        listed: Sequence[Flight],
        chosen: Sequence[Flight],
        without: Sequence[Flight],
        failed: Sequence[Flight],
        outside: int,
    ) -> list[str]:
        options = self._options
        notes = [
            "These are simplified tracks: there is a point where direction or altitude change, and at the latest after 15 minutes."
            " Speed and vertical rate are missing, and turns are coarse. Do not study holding patterns or separation with them.",
            f"Origin and destination are estimates of {NAME}.",
        ]
        if left_out := len(listed) - len(chosen):
            last = dt.datetime.fromtimestamp(chosen[-1].there, dt.UTC)
            notes.append(
                f"{NAME} lists {_flights(len(listed))} of {options.airport} on this day. The first {len(chosen):,} were chosen, by"
                f" the time at the airport until {last:%H:%M} UTC. The {left_out:,} after them are missing, because"
                f" {_flights(options.flights)} was the limit."
            )
        if without:
            notes.append(f"{NAME} has no track of {_named(without)}.")
        if failed:
            notes.append(f"{NAME} gave no usable answer for {_named(failed)}, so they are missing.")
        if outside:
            notes.append(
                f"{outside:,} points of the tracks were left out, because they are not at the time of the flight in the list."
            )
        if (_now().date() - options.date).days == 1:
            notes.append(
                "The recording was downloaded on the day after the flights, when some may still have been missing"
                f" at {NAME}."
            )
        return notes


def _directions(options: Options) -> list[str]:
    return list(_QUESTIONS) if options.direction == "both" else [options.direction]


def _what(options: Options) -> str:
    return "flights" if options.direction == "both" else options.direction


def _flights(number: int) -> str:
    return "1 flight" if number == 1 else f"{number:,} flights"


def _named(flights: Sequence[Flight]) -> str:
    names = [flight.callsign or flight.icao24 for flight in flights]
    more = f" and {len(names) - _NAMED:,} more" if len(names) > _NAMED else ""
    return f"{_flights(len(names))}: {', '.join(names[:_NAMED])}{more}"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _read(file: Path) -> list[Any] | None:
    """An answer that was kept. None: it is not there, or damaged."""
    try:
        found = json.loads(file.read_bytes())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, list) else None


# --- Answers of OpenSky -------------------------------------------------------------------------------------------------


def flights_in(answer: Any, direction: str) -> list[Flight]:
    """What cannot be a flight is passed over."""
    from . import rest

    if answer is None:
        return []
    if not isinstance(answer, list):
        raise TypeError("no list")
    flights = []
    for given in answer:
        if not isinstance(given, dict):
            continue
        address = rest.address(given.get("icao24"))
        first, last = (rest.number(given.get(name), 1) for name in ("firstSeen", "lastSeen"))
        if address is None or first is None or last is None or first > last:
            continue
        flights.append(
            Flight(
                address,
                int(first),
                int(last),
                rest.callsign(given.get("callsign")),
                _airport(given.get("estDepartureAirport")),
                _airport(given.get("estArrivalAirport")),
                int(last if direction == "arrivals" else first),
            )
        )
    return flights


def _airport(value: Any) -> str | None:
    from . import rest

    return rest.text(value, "[A-Za-z0-9-]{2,10}")  # not always an ICAO code: small fields have others


def points_in(answer: Any, icao24: str) -> list[Point]:
    """The points of a track. Latitude comes first here, other than in the positions of an area."""
    from . import rest

    if answer is None:
        return []
    if rest.address(answer.get("icao24")) != icao24:
        raise ValueError("another aircraft")
    path = answer.get("path") or []
    if not isinstance(path, list):
        raise TypeError("no list")
    points = []
    for given in path:
        if not isinstance(given, list) or len(given) < 3:
            continue
        given = given + [None] * 3
        time = rest.number(given[0], 1)
        latitude, longitude = rest.number(given[1], -90, 90), rest.number(given[2], -180, 180)
        if time is None or latitude is None or longitude is None:
            continue
        ground = given[5] if isinstance(given[5], bool) else None
        points.append(
            [int(time), latitude, longitude, rest.number(given[3]), rest.number(given[4], 0, 360), ground]
        )
    return sorted(points, key=lambda point: point[0])


def rows_of(
    tracks: Sequence[tuple[Flight, list[Point]]],
) -> tuple[list[dict[str, Any]], int, list[Flight]]:
    """Every point with its flight, the number of those that belong to none, and the flights that are left without any.

    OpenSky makes list and tracks apart, so the track of a flight can go on into the next one. In the list, too, flights of
    an aircraft can overlap; then the later one counts. The first and last point become the limits of the flight, so that the
    import neither divides nor joins anything.
    """
    of_aircraft: dict[str, list[tuple[Flight, list[Point]]]] = defaultdict(list)
    for flight, points in tracks:
        of_aircraft[flight.icao24].append((flight, points))
    rows, outside, empty = [], 0, []
    for own in of_aircraft.values():
        own.sort(key=lambda pair: (pair[0].first_seen, pair[0].last_seen))
        before = 0
        for number, (flight, points) in enumerate(own):
            end = flight.last_seen + MARGIN_S
            if number + 1 < len(own):
                end = min(end, own[number + 1][0].first_seen - 1)
            begin = max(flight.first_seen - MARGIN_S, before + 1)
            inside = [point for point in points if begin <= point[0] <= end]
            outside += len(points) - len(inside)
            if not inside:
                empty.append(flight)
                continue
            before = inside[-1][0]
            for time, latitude, longitude, altitude, direction, ground in inside:
                rows.append(
                    {
                        **{
                            "time": time,
                            "icao24": flight.icao24,
                            "latitude": latitude,
                            "longitude": longitude,
                        },
                        **{"baro_altitude": altitude, "true_track": direction, "on_ground": ground},
                        **{"callsign": flight.callsign, "first_seen": inside[0][0], "last_seen": before},
                        **{"origin": flight.origin, "destination": flight.destination},
                    }
                )
    return rows, outside, empty
