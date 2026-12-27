"""One readsb trace file: an aircraft's points as JSON, turned into columns of the common point model.

The format is described in readsb's README-json.md ("trace jsons"). Each point is an array; its elements are named by
the constants below. Files before 2022 have 9 elements, later ones 14, some builds add more.
"""

from __future__ import annotations

import json
import re
import zlib
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import pyarrow as pa

from visualizair.model import FT, FT_MIN, KT, POINT_SCHEMA
from visualizair.sources.base import Area

try:
    from orjson import loads as _parse_json  # optional: about twice as fast as the standard library
except ImportError:

    def _reject_constant(name: str) -> None:
        raise ValueError(f"{name} is not JSON")

    def _parse_json(raw: bytes) -> Any:
        return json.loads(raw, parse_constant=_reject_constant)


TIME, LAT, LON, ALTITUDE, SPEED, TRACK, FLAGS, VERTICAL_RATE, DETAILS, SOURCE, GEOM_ALTITUDE = range(11)
STALE, NEW_LEG, GEOM_RATE, GEOM_ALTITUDE_ONLY = 1, 2, 4, 8

#: Further columns that this format offers and the common model does not have.
EXTRA_FIELDS = [
    pa.field("position_source", pa.string()),  # adsb_icao, mlat, tisb_icao, ...
    pa.field("stale", pa.bool_()),  # no reception for some time before this point
    pa.field("vertical_rate_geometric", pa.bool_()),  # there was no barometric rate
    pa.field("heading", pa.float32()),  # true heading on the ground, where readsb gives no track
]
SCHEMA = pa.schema([*POINT_SCHEMA, *EXTRA_FIELDS])

ADDRESS = re.compile(r"~?[0-9a-f]{6}")
# The busiest known file has 2 MB of JSON; a transmitter that sends every second of the day would reach 13 MB.
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
# After such a hole in reception the last callsign is not carried on: it may be another flight.
CALLSIGN_HOLE_US = 600 * 1_000_000
# Callsigns come with every fourth point. Beyond two such steps, points before the first callsign stay empty.
BACKFILL_POINTS = 8
_YEAR_2000, _YEAR_2100 = 946_684_800, 4_102_444_800


class BadTrace(ValueError):
    """This one file cannot be used. The message is shown to the user."""


@dataclass(frozen=True)
class Selection:
    """Which points to keep. Times are microseconds since 1970; ``end`` is the first moment not to keep."""

    area: Area | None = None
    start: int | None = None
    end: int | None = None


@dataclass
class TracePart:
    """The kept rows of one file, and what happened in it after its last kept row."""

    first_time: int
    last_time: int
    columns: dict[str, pa.Array] = field(default_factory=dict)  # empty: no row was kept
    source_break: list[bool] = field(default_factory=list)
    removed_before: list[bool] = field(default_factory=list)
    break_after: bool = False
    removed_after: bool = False
    categories: Counter[str] = field(default_factory=Counter)


def load(raw: bytes) -> dict:
    """Decode a trace file, gzip or plain, whatever its name says."""
    if len(raw) > MAX_FILE_BYTES:
        raise BadTrace("too large for a trace file")
    if raw[:2] == b"\x1f\x8b":
        raw = _gunzip(raw)
    try:
        document = _parse_json(raw)
    except (ValueError, RecursionError) as error:
        raise BadTrace(f"not valid JSON ({error})") from None
    if not isinstance(document, dict) or not isinstance(document.get("trace"), list):
        raise BadTrace("has no list of points")
    address = document.get("icao")
    if not isinstance(address, str) or not ADDRESS.fullmatch(address.lower()):
        raise BadTrace("has no valid aircraft address")
    if not isinstance(document.get("timestamp"), int | float):
        raise BadTrace("has no start time")
    return document


def _gunzip(raw: bytes) -> bytes:
    unpacker = zlib.decompressobj(wbits=31)
    try:
        data = unpacker.decompress(raw, MAX_JSON_BYTES)
    except zlib.error as error:
        raise BadTrace(f"damaged gzip data ({error})") from None
    if unpacker.unconsumed_tail:
        raise BadTrace("unpacks to more data than any trace file has")
    if not unpacker.eof:
        raise BadTrace("the gzip data ends too early")
    return data


def convert(document: dict, selection: Selection, counts: Counter[str]) -> TracePart | None:
    """Turn one file into columns; None if it has no points."""
    points = document["trace"]
    if not points:
        return None
    try:
        return _convert(points, document["timestamp"], selection, counts)
    except (ValueError, TypeError, LookupError, ArithmeticError, AttributeError) as error:
        raise BadTrace(f"a point does not have the expected form ({error})") from None


def _convert(points: list[list], base: float, selection: Selection, counts: Counter[str]) -> TracePart:
    width = min(map(len, points))
    if width <= DETAILS:
        raise BadTrace(f"points have {width} values, at least 9 are expected")
    points.sort(key=lambda p: p[TIME])
    if not _YEAR_2000 <= base + points[0][TIME] <= base + points[-1][TIME] < _YEAR_2100:
        raise BadTrace("times are outside the years 2000 to 2100")
    # The base is midnight in daily archives but the time of the first point in live files. Resolution is 10 ms.
    times = [round((base + p[TIME]) * 1000) * 1000 for p in points]

    kept = _select(points, times, selection, counts)
    # Legs are read before anything is lost: a flag on a removed point belongs to the next kept one.
    legs = [i for i, p in enumerate(points) if p[FLAGS] & NEW_LEG]
    part = TracePart(times[0], times[-1])
    if not kept:
        part.break_after, part.removed_after = bool(legs), True
        return part

    part.source_break = [False] * len(kept)
    for leg in legs:
        row = bisect_left(kept, leg)
        if row < len(kept):
            part.source_break[row] = True
        else:
            part.break_after = True
    part.removed_before = [kept[0] > 0, *(after - before > 1 for before, after in pairwise(kept))]
    part.removed_after = kept[-1] < len(points) - 1

    details = [(i, p[DETAILS]) for i, p in enumerate(points) if p[DETAILS]]
    part.categories = Counter(category for _, d in details if (category := text(d.get("category"))))
    holes = [i for i, (before, after) in enumerate(pairwise(times), 1) if after - before > CALLSIGN_HOLE_US]
    starts = sorted({0, *legs, *holes})
    callsigns = _spread(((i, _callsign(d.get("flight"))) for i, d in details), starts, len(points))
    squawks = _spread(((i, text(d.get("squawk"))) for i, d in details), starts, len(points))

    part.columns = _columns([points[i] for i in kept], width)
    part.columns["timestamp"] = pa.array([times[i] for i in kept], POINT_SCHEMA.field("timestamp").type)
    part.columns["callsign"] = pa.array([callsigns[i] for i in kept], pa.string())
    part.columns["squawk"] = pa.array([squawks[i] for i in kept], pa.string())
    counts["repeated_time_kept"] += sum(a == b for a, b in pairwise(times[i] for i in kept))
    return part


def _select(points: list[list], times: list[int], selection: Selection, counts: Counter[str]) -> list[int]:
    """Indices of the points to keep. Every point left out is counted under one reason."""
    kept = [i for i, p in enumerate(points) if p[LAT] is not None and p[LON] is not None]
    counts["missing_position"] += len(points) - len(kept)
    if selection.area:
        before = len(kept)
        kept = _inside(points, kept, selection.area)
        counts["outside_area"] += before - len(kept)
    if selection.start is not None or selection.end is not None:
        start = times[0] if selection.start is None else selection.start
        end = times[-1] + 1 if selection.end is None else selection.end
        before = len(kept)
        kept = [i for i in kept if start <= times[i] < end]
        counts["outside_time"] += before - len(kept)
    return kept


def _inside(points: list[list], indices: list[int], area: Area) -> list[int]:
    west, south, east, north = area.west, area.south, area.east, area.north
    rows = [i for i in indices if south <= points[i][LAT] <= north]
    if west <= east:
        return [i for i in rows if west <= points[i][LON] <= east]
    return [i for i in rows if points[i][LON] >= west or points[i][LON] <= east]


def _columns(rows: list[list], width: int) -> dict[str, pa.Array]:
    """The columns that need nothing but the point itself."""
    ground = [p[ALTITUDE] == "ground" for p in rows]
    # Without a barometric altitude readsb puts the geometric one in its place and sets a flag.
    barometric = [
        None if p[ALTITUDE] == "ground" or p[FLAGS] & GEOM_ALTITUDE_ONLY else p[ALTITUDE] for p in rows
    ]
    if width > GEOM_ALTITUDE:
        geometric = [p[GEOM_ALTITUDE] for p in rows]
        source = [p[SOURCE] for p in rows]
    else:
        geometric = [
            p[ALTITUDE] if p[FLAGS] & GEOM_ALTITUDE_ONLY and p[ALTITUDE] != "ground" else None for p in rows
        ]
        source = [None] * len(rows)
    return {
        "latitude": pa.array([p[LAT] for p in rows], pa.float64()),
        "longitude": pa.array([p[LON] for p in rows], pa.float64()),
        "altitude_m": _scaled(barometric, FT),
        "geoaltitude_m": _scaled(geometric, FT),
        "groundspeed_ms": _scaled([p[SPEED] for p in rows], KT),
        "vertical_rate_ms": _scaled([p[VERTICAL_RATE] for p in rows], FT_MIN),
        "track": _scaled([None if g else p[TRACK] for p, g in zip(rows, ground, strict=True)]),
        "on_ground": pa.array(ground, pa.bool_()),
        "position_source": pa.array(source, pa.string()),
        "stale": pa.array([bool(p[FLAGS] & STALE) for p in rows], pa.bool_()),
        "vertical_rate_geometric": pa.array([bool(p[FLAGS] & GEOM_RATE) for p in rows], pa.bool_()),
        "heading": _scaled([p[TRACK] if g else None for p, g in zip(rows, ground, strict=True)]),
    }


def _scaled(values: list[float | None], factor: float = 1.0) -> pa.Array:
    return pa.array([None if v is None else v * factor for v in values], pa.float32())


def _spread(reports: Iterable[tuple[int, str | None]], starts: Sequence[int], n: int) -> list[str | None]:
    """Give every point the value reported last, for values that come with some points only.

    ``starts`` are the points where something new may begin (the first is 0). Nothing is carried across them; the few
    points between a start and the first report after it get that report.
    """
    column: list[str | None] = [None] * n
    known = [(i, value) for i, value in reports if value is not None]
    for start, end in pairwise([*starts, n]):
        own = known[bisect_left(known, start, key=_index) : bisect_left(known, end, key=_index)]
        if not own:
            continue
        if own[0][0] - start <= BACKFILL_POINTS:
            own[0] = (start, own[0][1])
        for (first, value), (stop, _) in pairwise([*own, (end, None)]):
            column[first:stop] = [value] * (stop - first)
    return column


def _index(report: tuple[int, str | None]) -> int:
    return report[0]


def _callsign(value: object) -> str | None:
    """Trimmed; "@" stands for a character that could not be decoded."""
    return value.strip(" @\0") or None if isinstance(value, str) else None


def text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def join(address: str, parts: list[TracePart]) -> pa.Table | None:
    """One track from the files of one address, usually one per day.

    A leg boundary or a removed point after the last kept row of one file is noted on the first row of the next, so a
    flight across midnight is not cut and a real boundary at midnight is not lost.
    """
    parts = sorted(parts, key=lambda part: part.first_time)
    tables = []
    source_break = removed = False
    for part in parts:
        if not part.columns:
            source_break |= part.break_after
            removed = True
            continue
        part.source_break[0] |= source_break
        part.removed_before[0] |= removed
        source_break, removed = part.break_after, part.removed_after
        tables.append(_table(address, part))
    if not tables:
        return None
    table = pa.concat_tables(tables)
    overlapping = any(after.first_time < before.last_time for before, after in pairwise(parts))
    return table.sort_by("timestamp") if overlapping else table


def _table(address: str, part: TracePart) -> pa.Table:
    n = len(part.source_break)
    columns = {
        **part.columns,
        "track_key": pa.repeat(pa.scalar(address), n),
        "icao24": pa.repeat(pa.scalar(address), n),
        "source_break": pa.array(part.source_break, pa.bool_()),
        "removed_before": pa.array(part.removed_before, pa.bool_()),
    }
    return pa.table(
        [columns[f.name] if f.name in columns else pa.nulls(n, f.type) for f in SCHEMA], schema=SCHEMA
    )
