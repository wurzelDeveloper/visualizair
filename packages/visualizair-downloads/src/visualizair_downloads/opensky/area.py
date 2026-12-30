"""An area in the last hour, from the live positions of OpenSky.

One question brings where every aircraft was at one moment. They are asked from the oldest to the newest, because what is
older than an hour is gone, and each answer is a file. A download that broke goes on with the moments that are still there.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import visualizair as vz
from pydantic import BaseModel, Field
from visualizair import patient

from .about import DAILY_CREDITS, NAME, RestSource
from .history import COLUMNS, _rows_in, _schema, _write

if TYPE_CHECKING:
    import pyarrow as pa

#: So far back OpenSky goes, a little less because time passes on the way.
OLDEST_S = 3600 - 10
#: Around the area, in degrees, if it costs nothing. An aircraft that leaves it for a moment would otherwise get a straight
#: line to where it comes back.
MARGIN = 0.15
#: Square degrees up to which a question costs 1, 2 or 3 credits. Beyond that it is 4.
PRICES = (25, 100, 400)
#: The server may round the moment. If it names quite another one, it does not listen to what is asked.
_OTHER_MOMENT_S = 60
#: The single answers, for a download that goes on. An import of the folder passes over names with a dot.
_ANSWERS = ".answers"
_PLAN = "plan.json"
_STATES = "opensky-states.parquet"


class Options(BaseModel):
    minutes: int = Field(
        30,
        ge=5,
        le=55,
        title="Last minutes",
        description="Counted back from the start of the download. OpenSky gives out no more than the last hour",
    )
    step: Literal[5, 10, 20, 30, 60] = Field(
        10,
        title="One position every ... seconds",
        description="A smaller number costs more credits and takes longer",
    )


class Box(NamedTuple):
    """Never across 180 degrees, unlike an area."""

    west: float
    south: float
    east: float
    north: float


class OpenskyArea(RestSource):
    id = "opensky-area"
    title = "OpenSky, an area in the last hour"
    note = (
        "All aircraft in an area, with speed and both altitudes, up to 55 minutes back from now. It needs an API client, which"
        " everybody with an account at OpenSky can make."
    )
    area = "required"
    Options = Options

    def estimate(self, options: Options, area: vz.Area) -> vz.Estimate:
        boxes = boxes_of(area)
        moments = options.minutes * 60 // options.step
        questions, credits = moments * len(boxes), moments * sum(map(price, boxes))
        text = (
            f"{questions:,} requests, which cost about {credits:,} of the {DAILY_CREDITS:,} credits that a normal account has"
            f" for positions per day. They take at least {_duration(questions)}."
        )
        if len(boxes) > 1:
            text += " The area crosses 180 degrees, so every moment needs two requests."
        if credits > DAILY_CREDITS:
            text += (
                " These are more credits than one day has, so the recording will end too early. Take a smaller area, fewer"
                " minutes or a longer step."
            )
        # Without the time of day. The working folder has the name of the recording, so the same command, some minutes later and
        # in the next hour, would not find what it has begun, and would spend the credits again.
        return vz.Estimate(text, name=f"opensky-area-{_now():%Y-%m-%d}")

    def fetch(self, ctx: vz.DownloadContext, options: Options) -> vz.Download:
        return _Fetching(ctx, options).all()


class _Fetching:
    def __init__(self, ctx: vz.DownloadContext, options: Options):
        from .rest import Rest

        assert ctx.area is not None  # "required"
        self._ctx, self._options = ctx, options
        self._boxes = boxes_of(ctx.area)
        self._answers = ctx.folder / _ANSWERS
        self._done = 0.0
        self._strange = 0
        self._opensky = Rest(ctx, self._say)

    def _say(self, text: str) -> None:
        self._ctx.progress(self._done, text)

    def all(self) -> vz.Download:
        from .rest import QuotaUsedUp

        notes: list[str] = []
        end = self._period(notes.append)
        step = self._options.step
        moments = range(end - self._options.minutes * 60 + step, end + 1, step)
        gone: list[int] = []
        failed: list[int] = []
        for number, moment in enumerate(moments):
            self._done = number / len(moments)
            if _rows_in(self._file(moment)) is not None:
                continue
            if moment < _now().timestamp() - OLDEST_S:
                gone.append(moment)
                continue
            left = "" if self._opensky.credits is None else f", {self._opensky.credits:,} credits left"
            self._say(f"{NAME} at {_clock(moment)} UTC ({number + 1:,} of {len(moments):,} moments{left})")
            try:
                rows = self._rows_at(moment)
            except QuotaUsedUp as error:
                if not self._files(moments):
                    raise
                notes.append(
                    f"The recording ends before {_clock(moment)} UTC instead of at {_clock(end)} UTC. {error}"
                )
                break
            if rows is None:
                failed.append(moment)
            else:
                self._keep(moment, end, rows)
        return vz.Download(
            [self._together(moments)],
            {"profile": "opensky-state-vectors", "source_name": "OpenSky Network"},
            [*notes, *self._notes(gone, failed)],
        )

    # --- What there is already --------------------------------------------------------------------------------------

    def _file(self, moment: int) -> Path:
        return self._answers / f"{moment}.parquet"

    def _files(self, moments: Sequence[int]) -> list[Path]:
        return [file for moment in moments if (file := self._file(moment)).exists()]

    def _period(self, say: Any) -> int:
        """When the recording ends. An earlier try has decided it, if there is still something of its time to get."""
        now = int(_now().timestamp())
        length, step = self._options.minutes * 60, self._options.step
        end = _planned(self._ctx.folder / _PLAN)
        if end is not None and end % step == 0 and end <= now + 60:
            moments = range(end - length + step, end + 1, step)
            files = self._files(moments)
            if end > now - OLDEST_S or len(files) == len(moments):
                return end
            if files:
                first, last = int(files[0].stem), int(files[-1].stem)
                say(
                    f"An earlier try had brought positions from {_clock(first)} to {_clock(last)} UTC. {NAME} gives out only the"
                    " last hour, so it could not be continued any more. It was deleted, and this recording is a new one."
                )
        self._forget()
        return now - now % step

    def _keep(self, moment: int, end: int, rows: list[dict[str, Any]]) -> None:
        import pyarrow as pa

        self._answers.mkdir(exist_ok=True)
        plan = self._ctx.folder / _PLAN
        if not plan.exists():  # only now, because before there is nothing to continue
            new = plan.with_name(f"{_PLAN}.new")
            new.write_text(json.dumps({"end": end}), encoding="utf-8")
            patient.replace(new, plan)
        schema = _schema(COLUMNS)
        _write(self._file(moment), schema, iter(pa.Table.from_pylist(rows, schema).to_batches()))

    def _forget(self) -> None:
        patient.unlink(self._ctx.folder / _PLAN)
        patient.unlink(self._ctx.folder / _STATES)
        if self._answers.exists():
            patient.remove_folder(self._answers)

    # --- Positions --------------------------------------------------------------------------------------------------

    def _rows_at(self, moment: int) -> list[dict[str, Any]] | None:
        """All aircraft at a moment. None: there was no usable answer."""

        def read(answer: Any) -> tuple[list[dict[str, Any]], int]:
            return rows_in(answer, moment)

        rows: list[dict[str, Any]] = []
        for box in self._boxes:
            sides = {"lamin": box.south, "lomin": box.west, "lamax": box.north, "lomax": box.east}
            asked = {"time": moment} | {name: f"{degrees:.6f}" for name, degrees in sides.items()}
            found = self._opensky.try_get("/states/all", asked, read)
            if found is None:
                return None
            rows += found[0]
            self._strange += found[1]
        return rows

    def _together(self, moments: Sequence[int]) -> Path:
        """One file, in which every position is there once: OpenSky repeats the last one for up to 15 seconds."""
        import pyarrow.parquet as pq

        path = self._ctx.folder / _STATES

        def fresh() -> Iterator[pa.RecordBatch]:
            newest: dict[str, float] = {}
            for file in self._files(moments):
                table = pq.read_table(file)
                kept = []
                columns = (table.column(name).to_pylist() for name in ("icao24", "lastposupdate"))
                for row, (address, received) in enumerate(zip(*columns, strict=True)):
                    if received > newest.get(address, 0.0):
                        newest[address] = received
                        kept.append(row)
                if kept:
                    yield from table.take(kept).to_batches()

        self._done = 1.0
        self._say("Putting the positions together")
        if not _write(path, _schema(COLUMNS), fresh()):
            self._forget()  # the next try asks again
            raise vz.DownloadError(
                f"{NAME} has no aircraft in this area between {_clock(moments[0])} and {_clock(moments[-1])} UTC. Check the area"
                " (west, south, east, north). Not every region has receivers."
            )
        return path

    def _notes(self, gone: Sequence[int], failed: Sequence[int]) -> list[str]:
        step = self._options.step
        notes = [f"{NAME} was asked for the positions every {step} seconds."]
        if gone:
            notes.append(
                f"Nothing could be downloaded for {_spans(gone, step)}. {NAME} gives out only the last hour, and this time was"
                " older when its turn came."
            )
        if failed:
            notes.append(f"{NAME} gave no usable answer for {_spans(failed, step)}.")
        if self._strange:
            notes.append(
                f"{self._strange:,} aircraft in the answers of {NAME} had an address, a position or a time that cannot be right."
                " They were left out."
            )
        return notes


def rows_in(answer: Any, moment: int) -> tuple[list[dict[str, Any]], int]:
    """The aircraft with a position, as rows of OpenSky's table, and how many made no sense.

    The numbers of the columns are documented. How many there are is not certain: the last one is often missing.
    """
    from . import rest

    time = rest.number(answer["time"])
    if time is None or abs(time - moment) > _OTHER_MOMENT_S:
        raise ValueError("another moment")
    states = answer.get("states") or []
    if not isinstance(states, list):
        raise TypeError("no list")
    rows, strange = [], 0
    for state in states:
        if not isinstance(state, list) or len(state) < 12:
            strange += 1
            continue
        state = state + [None] * 6
        if state[3] is None or state[5] is None or state[6] is None:
            continue  # it is known, but not where it is
        address = rest.address(state[0])
        received = rest.number(state[3], 1, time + _OTHER_MOMENT_S)
        longitude, latitude = rest.number(state[5], -180, 180), rest.number(state[6], -90, 90)
        if address is None or received is None or longitude is None or latitude is None:
            strange += 1
            continue
        rows.append(
            {
                "time": int(time),
                "icao24": address,
                "lat": latitude,
                "lon": longitude,
                "velocity": rest.number(state[9], 0),
                "heading": rest.number(state[10], 0, 360),
                "vertrate": rest.number(state[11]),
                "callsign": rest.callsign(state[1]),
                "onground": state[8] if isinstance(state[8], bool) else None,
                "squawk": rest.text(state[14], "[0-7]{4}"),
                "baroaltitude": rest.number(state[7]),
                "geoaltitude": rest.number(state[13]),
                "lastposupdate": received,
                "lastcontact": rest.number(state[4], 1),
            }
        )
    return rows, strange


# --- The area -----------------------------------------------------------------------------------------------------------


def boxes_of(area: vz.Area) -> list[Box]:
    """One, or two if the area crosses 180 degrees: OpenSky does not understand a box that does."""
    exact = _cut(area.west, area.south, area.east, area.north)
    if not exact:
        raise vz.DownloadError("The area has no width: its west and its east are the same.", "area")
    wider = _widened(area)
    return wider if sum(map(price, wider)) == sum(map(price, exact)) else exact


def _cut(west: float, south: float, east: float, north: float) -> list[Box]:
    spans = [(west, east)] if west <= east else [(west, 180.0), (-180.0, east)]
    return [Box(first, south, last, north) for first, last in spans if first < last]


def _widened(area: vz.Area) -> list[Box]:
    south, north = max(area.south - MARGIN, -90.0), min(area.north + MARGIN, 90.0)
    # A degree of longitude is shorter in the north. Beyond 85 degrees there is little left of it.
    beside = MARGIN / math.cos(math.radians(min(max(abs(south), abs(north)), 85.0)))
    width = area.east - area.west + (360 if area.west > area.east else 0)
    if width + 2 * beside >= 360:
        return _cut(-180.0, south, 180.0, north)
    west, east = area.west - beside, area.east + beside
    return _cut(west + 360 if west < -180 else west, south, east - 360 if east > 180 else east, north)


def price(box: Box) -> int:
    """Credits for one question. https://openskynetwork.github.io/opensky-api/rest.html"""
    size = round((box.east - box.west) * (box.north - box.south), 6)
    return 1 + sum(size > limit for limit in PRICES)


# --- Time ---------------------------------------------------------------------------------------------------------------


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _planned(plan: Path) -> int | None:
    """The end of the period of an earlier try."""
    try:
        end = json.loads(plan.read_bytes())["end"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return end if type(end) is int else None


def _clock(moment: int) -> str:
    return f"{dt.datetime.fromtimestamp(moment, dt.UTC):%H:%M:%S}"


def _spans(moments: Sequence[int], step: int) -> str:
    spans: list[tuple[int, int]] = []
    for moment in moments:
        if spans and spans[-1][1] + step == moment:
            spans[-1] = spans[-1][0], moment
        else:
            spans.append((moment, moment))
    named = [_clock(a) if a == b else f"{_clock(a)} to {_clock(b)}" for a, b in spans]
    return f"{', '.join(named)} UTC"


def _duration(seconds: int) -> str:
    minutes = math.ceil(seconds / 60)
    return "a minute" if minutes == 1 else f"{minutes} minutes"
