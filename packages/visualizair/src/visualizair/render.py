"""What a viewer needs from a dataset: tracks as compact chunks, the flight table, and the flights in an area.

    from visualizair import render

    for chunk in render.chunks(ds):
        batch = render.track_chunk(ds, chunk.day, "5s", chunk.hour)
    render.to_ipc(batch)

Every table is one Arrow record batch whose buffers a graphics card or a browser can use without conversion. There are no
64-bit integers in them, because JavaScript has no plain number for these.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from math import degrees, floor, inf, isfinite, log, radians, tan
from typing import Protocol

import pyarrow as pa

from .dataset import VIEWS, Dataset, Level, Moment, _check_level, day_folder, moment
from .plugins.recurring import Recurring
from .sql import columns_of, ident, literal, parquet

#: Stands for an unknown altitude in metres, and for an unknown speed or vertical rate.
MISSING_ALTITUDE = -99999
MISSING_RATE = -32768
#: Lowest two bits of ``meta``: no line leads to this point from the one before, or from it to the next one.
FIRST, LAST = 2, 1
#: Up to this length of the whole dataset a chunk is an hour, otherwise a day.
HOURLY_UP_TO = dt.timedelta(days=7)
#: More corners than this are refused, because the time of an area search grows with them.
MAX_CORNERS = 1000
#: Into how many horizontal bands an area is cut, to have less to compare.
BANDS = 128


@dataclass(frozen=True)
class Chunk:
    """The unit in which a viewer loads tracks: all flights that start in one hour, or on one UTC day."""

    day: dt.date
    hour: int | None  # None: the whole day
    start: float  # first and last time of any of its flights, seconds since 1970
    end: float
    first_flight: int  # half-open range of flight indices, see ``flight_table``
    end_flight: int
    points: dict[Level, int]  # upper bounds, because implausible rows are counted

    @property
    def key(self) -> str:
        return chunk_key(self.day, self.hour)

    @property
    def epoch(self) -> int:
        return chunk_epoch(self.day, self.hour)


def chunk_key(day: dt.date, hour: int | None) -> str:
    return f"{day.isoformat()}/{'all' if hour is None else f'{hour:02}'}"


def chunk_epoch(day: dt.date, hour: int | None) -> int:
    """Times in a chunk are relative to this. No flight in it starts earlier."""
    return int(dt.datetime.combine(day, dt.time(hour or 0), dt.UTC).timestamp())


def chunks(dataset: Dataset) -> list[Chunk]:
    """All chunks with at least one flight, in the order of time."""
    first, last = map(dt.datetime.fromisoformat, dataset.manifest["time_range"])
    unit = "hour" if last - first <= HOURLY_UP_TO else "day"
    counts = ", ".join(f"sum(n_points_{level})::BIGINT" for level in VIEWS)
    rows = dataset.sql(f"""
        SELECT date_trunc('{unit}', start) AS part, epoch_us(min(start)) / 1e6, epoch_us(max("end")) / 1e6,
            count(*), {counts}
        FROM flights GROUP BY part ORDER BY part""").fetchall()
    found, index = [], 0
    for part, start, end, flights, *points in rows:
        hour = part.hour if unit == "hour" else None
        counted = dict(zip(VIEWS, points, strict=True))
        found.append(Chunk(part.date(), hour, start, end, index, index + flights, counted))
        index += flights
    return found


def track_chunk(dataset: Dataset, day: dt.date, level: Level, hour: int | None = None) -> pa.RecordBatch:
    """The drawable points of all flights that start on a day, or in one hour of it, by flight and time.

    =========  ==================  =====================================================================
    position   float32[2]          longitude, latitude
    altitude   float32             metres, or ``MISSING_ALTITUDE``, also if it is implausible
    time       float32             seconds since ``epoch``, which is in the metadata of the schema
    rates      int16[2]            ground speed in 0.1 m/s and vertical rate in 0.01 m/s, or ``MISSING_RATE``
    meta       uint32              flight index * 4 + ``FIRST`` + ``LAST``
    =========  ==================  =====================================================================

    ``FIRST`` and ``LAST`` also mark both sides of a hole in reception, and a point can be both. The flight index is the
    row number in ``flight_table``. An hour without flights gives an empty batch.
    """
    _check_level(level)
    epoch = chunk_epoch(day, hour)
    first = dt.datetime.fromtimestamp(epoch, dt.UTC)
    last = first + (dt.timedelta(days=1) if hour is None else dt.timedelta(hours=1))
    # Flights are numbered by start time, and without a hole within a day, so the index follows from the number.
    lowest, highest, index = dataset.sql(
        """SELECT min(flight_id) FILTER (start >= $first), max(flight_id) FILTER (start >= $first),
               count(*) FILTER (start < $first)
           FROM flights WHERE start < $last""",
        first=first,
        last=last,
    ).fetchall()[0]
    if lowest is None:
        source, wanted, lowest = VIEWS[level], "false", 0
    else:
        source = parquet([day_folder(dataset.path, day) / f"{level}.parquet"])
        wanted = f"flight_id BETWEEN {lowest} AND {highest}"
    altitude = "altitude_m"
    if level == "raw":
        wanted += " AND plausible"
        altitude = "CASE WHEN altitude_plausible THEN altitude_m END"
    points = dataset.sql(f"""
        SELECT array_value(longitude::FLOAT, latitude::FLOAT) AS position,
            (CASE WHEN isfinite({altitude}) THEN {altitude} ELSE {MISSING_ALTITUDE} END)::FLOAT AS altitude,
            ((epoch_us(timestamp) - {epoch * 1_000_000}) / 1e6)::FLOAT AS time,
            array_value({_rate("groundspeed_ms", 10)}, {_rate("vertical_rate_ms", 100)}) AS rates,
            ((flight_id - {lowest - index}) * 4
                + CASE WHEN gap_before OR lag(flight_id) OVER flight IS NULL THEN {FIRST} ELSE 0 END
                + CASE WHEN lead(gap_before, 1, true) OVER flight THEN {LAST} ELSE 0 END)::UINTEGER AS meta
        FROM (SELECT * FROM {source} WHERE {wanted})
        WINDOW flight AS (PARTITION BY flight_id ORDER BY timestamp)
        ORDER BY flight_id, timestamp""")
    metadata = {"epoch": str(epoch), "key": chunk_key(day, hour), "level": level}
    return _one_batch(points.to_arrow_table()).replace_schema_metadata(metadata)


def flight_table(dataset: Dataset) -> pa.RecordBatch:
    """One row per flight, by ``flight_id``. The row number is the flight index in the chunks.

    Times and dates are seconds since 1970, and their fields say so in their metadata: ``kind`` is "time" or "date".
    Lists are joined with commas, repeated texts are stored as dictionaries.
    """
    source = parquet([dataset.path / "flights.parquet"])
    return _portable(dataset, source, "true ORDER BY flight_id")


def flight(dataset: Dataset, flight_id: int) -> pa.RecordBatch:
    """All stored columns of one flight at the raw level, implausible rows included. Types as in ``flight_table``."""
    found = dataset.sql(
        "SELECT start::DATE FROM flights WHERE flight_id = $id::BIGINT", id=flight_id
    ).fetchall()
    if not found:
        raise KeyError(f"There is no flight {flight_id}")
    source = parquet([day_folder(dataset.path, found[0][0]) / "raw.parquet"])
    return _portable(dataset, source, f"flight_id = {int(flight_id)} ORDER BY timestamp")


def airborne(dataset: Dataset) -> pa.RecordBatch:
    """When each flight is in the air and received, by flight: what "aircraft in the air" can be counted from.

    ============  =======  ======================================================================================
    flight        int32    flight index
    start, end    float64  seconds since 1970, from the 5 s level: neither time on the ground nor holes in reception
    altitude_end  float32  metres, where the stretch ends, or null
    ============  =======  ======================================================================================
    """
    days = [chunk.day for chunk in chunks(dataset)]
    files = parquet([day_folder(dataset.path, day) / "5s.parquet" for day in dict.fromkeys(days)])
    # A point counts until the next one. A stretch opens at the first point that counts and closes at the first one that
    # does not, so the two alternate.
    table = dataset.sql(f"""
        WITH numbered AS (
            SELECT flight_id, kind = 'flight' AS flies, row_number() OVER (ORDER BY flight_id) - 1 AS index FROM flights
        ),
        steps AS (
            SELECT flight_id, timestamp, altitude_m,
                on_ground IS NOT TRUE AND NOT lead(gap_before, 1, true) OVER flight AS counts
            FROM {files}
            WINDOW flight AS (PARTITION BY flight_id ORDER BY timestamp)
        ),
        turns AS (
            SELECT * FROM steps
            QUALIFY counts <> lag(counts, 1, false) OVER (PARTITION BY flight_id ORDER BY timestamp)
        ),
        stretches AS (
            SELECT flight_id, counts, timestamp AS start, lead(timestamp) OVER turn AS "end",
                lead(altitude_m) OVER turn AS altitude_end
            FROM turns WINDOW turn AS (PARTITION BY flight_id ORDER BY timestamp)
        )
        SELECT index::INTEGER AS flight, epoch_us(stretches.start) / 1e6 AS start,
            epoch_us(stretches."end") / 1e6 AS "end", altitude_end::FLOAT AS altitude_end
        FROM stretches JOIN numbered USING (flight_id) WHERE counts AND flies ORDER BY ALL""")
    return _one_batch(table.to_arrow_table())


def gaps(dataset: Dataset) -> list[tuple[int, int]]:
    """The hours in which no source delivered anything, merged: (start, end) in seconds since 1970, end excluded."""
    hours = dataset.sql(
        "SELECT epoch(hour)::BIGINT FROM coverage GROUP BY hour HAVING sum(rows) = 0 ORDER BY hour"
    ).fetchall()
    merged: list[tuple[int, int]] = []
    for (hour,) in hours:
        if merged and merged[-1][1] == hour:
            merged[-1] = (merged[-1][0], hour + 3600)
        else:
            merged.append((hour, hour + 3600))
    return merged


def to_ipc(batch: pa.RecordBatch) -> pa.Buffer:
    """The bytes for a browser: Arrow stream format, one record batch, not compressed."""
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, batch.schema) as writer:
        writer.write_batch(batch)
    return sink.getvalue()


# --- Search by area ---------------------------------------------------------------------------------------------


def flights_in_area(
    dataset: Dataset,
    polygon: Sequence[tuple[float, float]],
    start: Moment | None = None,
    end: Moment | None = None,
    altitude_min: float | None = None,
    altitude_max: float | None = None,
    recurring: Recurring | None = None,
) -> list[int]:
    """The ids of all flights whose line, as drawn at the 5 s level, touches the area while within the limits.

    ``polygon`` holds the corners as (longitude, latitude), in either direction. Its sides are straight on a Mercator
    map, like the tracks. Longitudes may go beyond 180 to reach across the 180th meridian; a side never takes the short
    way around by itself. Limits are included, altitudes are in metres. As soon as one altitude limit is set, points
    with an unknown altitude do not count, nor do the lines from and to them. ``recurring`` are weekdays and hours that
    count, inside of ``start`` and ``end``.
    """
    corners = len(polygon) - (len(polygon) > 1 and tuple(polygon[0]) == tuple(polygon[-1]))
    if corners > MAX_CORNERS:
        raise ValueError(f"An area can have at most {MAX_CORNERS:,} corners; this one has {corners:,}")
    times = _Times(dataset, moment(start), moment(end), recurring)
    return _flights_inside(dataset, _checked_rings([polygon]), times, altitude_min, altitude_max)


class _Volume(Protocol):
    """``visualizair.aero.page.SearchVolume``"""

    polygons: Sequence[Sequence[Sequence[tuple[float, float]]]]
    lower_m: float | None
    upper_m: float | None


def flights_through(
    dataset: Dataset,
    volumes: Iterable[_Volume],
    start: Moment | None = None,
    end: Moment | None = None,
    altitude_min: float | None = None,
    altitude_max: float | None = None,
    recurring: Recurring | None = None,
) -> list[int]:
    """The ids of all flights that are inside one of the volumes, in area and height at the same time.

    ``volumes`` are those of an airspace, ``visualizair.aero.volumes_of(set, uid)``. A hole in one is outside. Everything
    else is as in ``flights_in_area``. The limits of the volumes are compared with pressure altitude as it is; None is no
    limit.
    """
    times = _Times(dataset, moment(start), moment(end), recurring)
    found: set[int] = set()
    for volume in volumes:
        # "From the ground" is no limit: on it many aircraft send altitudes below zero.
        floor = volume.lower_m if volume.lower_m is not None and volume.lower_m > 0 else None
        low = max((x for x in (altitude_min, floor) if x is not None), default=None)
        high = min((x for x in (altitude_max, volume.upper_m) if x is not None), default=None)
        rings = _checked_rings([ring for polygon in volume.polygons for ring in polygon])
        if low is None or high is None or low <= high:
            found.update(_flights_inside(dataset, rings, times, low, high, found))
    return sorted(found)


class _Times:
    """Time window and recurring hours: as limits of single points, and as spans at which lines are cut."""

    def __init__(
        self,
        dataset: Dataset,
        start: dt.datetime | None,
        end: dt.datetime | None,
        recurring: Recurring | None,
    ):
        self.start, self.end = start, end
        self.condition = "true"
        self.spans: list[tuple[int, int]] | None = None
        if recurring is not None:
            first, last = (dt.datetime.fromisoformat(text) for text in dataset.manifest["time_range"])
            first, last = max(first, start or first), min(last, end or last)
            self.condition = recurring.condition("timestamp", first.timestamp(), last.timestamp())
            self.spans = recurring.periods(first.timestamp(), last.timestamp()) if first <= last else []

    @property
    def is_empty(self) -> bool:
        return self.spans == []


def _flights_inside(
    dataset: Dataset,
    rings: list[list[tuple[float, float]]],
    times: _Times,
    altitude_min: float | None,
    altitude_max: float | None,
    known: Collection[int] = (),
) -> list[int]:
    """What is inside an odd number of ``rings`` is inside the area. ``known`` flights are left out."""
    start, end = times.start, times.end
    corners = [corner for ring in rings for corner in ring]
    conditions = [_boxes_meet("west", "south", _EAST_END, "north", _copies([corners], 360))]
    if start is not None:
        conditions.append(f'"end" >= {literal(start)}')
    if end is not None:
        conditions.append(f"start <= {literal(end)}")
    if altitude_min is not None:
        conditions.append(f"altitude_max_m >= {_double(altitude_min)}")
    if altitude_max is not None:
        conditions.append(f"altitude_min_m <= {_double(altitude_max)}")
    parameters = {}
    if known:
        conditions.append("flight_id NOT IN (SELECT unnest($known::BIGINT[]))")
        parameters["known"] = list(known)
    candidates = f"FROM flights WHERE {' AND '.join(conditions)}"
    days = []
    if not times.is_empty:
        days = dataset.sql(
            f"SELECT start::DATE AS day, bool_or(west > east) {candidates} GROUP BY day ORDER BY day",
            **parameters,
        ).fetchall()
    if not days:
        return []
    # Lines across the 180th meridian lead beyond it.
    copies = _copies(rings, 360 if any(crosses for _, crosses in days) else 180)

    limits, enter, leave, unknown = [times.condition], ["0.0"], ["1.0"], "false"
    if start is not None or end is not None:
        _add_limit("t", *_limits(_microseconds(start), _microseconds(end)), limits, enter, leave)
    spans, in_span = "", ""
    if times.spans is not None:
        # Of a line only what lies in a span is visible, so there is one line for each span that it touches. They are
        # found by the hour in which the line begins, because DuckDB finds equal values much faster than overlapping
        # times. Within a level, a line can be a few seconds longer than the longest hole.
        longest = floor((dataset.manifest["options"]["line_gap_s"] + 60) / 3600) + 1
        rows = ", ".join(f"({_double(a * 1e6)}, {_double(b * 1e6)})" for a, b in times.spans)
        spans = f"""spans(span_start, span_end) AS (VALUES {rows}),
        span_hours AS (
            SELECT *, unnest(range({_hour("span_start")} - {longest}, {_hour("span_end")} + 1)) AS hour FROM spans
        ),"""
        in_span = f"JOIN span_hours ON hour = {_hour('t0')} AND t1 >= span_start AND t0 < span_end"
        _add_limit("t", "span_start", "span_end", [], enter, leave)
    if altitude_min is not None or altitude_max is not None:
        _add_limit("h", *_limits(altitude_min, altitude_max), limits, enter, leave)
        unknown = "h0 IS NULL"

    sides, side_parameters = _sides(copies)

    def bands_of(y0: str, y1: str) -> str:
        first, last = (_band(f"{end}({y0}, {y1})", corners) for end in ("least", "greatest"))
        return f"unnest(range(greatest({first}, 0), least({last}, {BANDS}) + 1))"

    found = dataset.sql(
        f"""
        WITH {spans}
        sides(ax, ay, cx, cy) AS ({sides}),
        -- In each of the horizontal bands that it passes, so that a line is compared with the sides near it only.
        side_parts AS MATERIALIZED (SELECT *, {bands_of("ay", "cy")} AS band FROM sides),
        clearings(band, west, east) AS (VALUES {_clearings(copies)}),
        points AS (
            SELECT flight_id, timestamp, gap_before, longitude::DOUBLE AS x1, latitude::DOUBLE AS y1,
                epoch_us(timestamp)::DOUBLE AS t1, altitude_m::DOUBLE AS h1
            FROM {parquet([day_folder(dataset.path, day) / "5s.parquet" for day, _ in days])}
            WHERE flight_id IN (SELECT flight_id {candidates})
        ),
        -- Most flights have a point well inside the area, which is quick to find out.
        clear AS MATERIALIZED (
            SELECT DISTINCT flight_id FROM (
                SELECT flight_id, x1, {_band(_mercator("y1"), corners)} AS band
                FROM points WHERE {_boxes_meet("x1", "y1", "x1", "y1", copies)} AND {" AND ".join(limits)}
            ) JOIN clearings USING (band) WHERE x1 > west AND x1 < east
        ),
        steps AS (
            SELECT *, gap_before OR lag(flight_id) OVER flight IS NULL AS first,
                lag(x1) OVER flight AS before, lag(y1) OVER flight AS y0,
                lag(t1) OVER flight AS t0, lag(h1) OVER flight AS h0
            FROM points WHERE flight_id NOT IN (FROM clear)
            WINDOW flight AS (PARTITION BY flight_id ORDER BY timestamp)
        ),
        -- The line that leads to each point, or only the point if there is none.
        lines AS (
            SELECT flight_id, x1, y1, t1, h1, first OR {unknown} AS single,
                CASE WHEN single THEN x1 WHEN abs(before - x1) > 180 THEN before + 360 * sign(x1 - before)
                     ELSE before END AS x0,
                CASE WHEN single THEN y1 ELSE y0 END AS y0,
                CASE WHEN single THEN t1 ELSE t0 END AS t0,
                CASE WHEN single THEN h1 ELSE h0 END AS h0
            FROM steps
        ),
        -- A line is cut where it leaves the limits. ``enter`` and ``leave`` say where its visible part begins and ends:
        -- 0 is the first end of the line, 1 the other one. If nothing is visible, ``enter`` is larger.
        near AS (
            SELECT flight_id, single, x0, x1, {_mercator("y0")} AS y0, {_mercator("y1")} AS y1,
                greatest({", ".join(enter)}) AS enter, least({", ".join(leave)}) AS leave
            FROM lines {in_span}
            WHERE {_boxes_meet("least(x0, x1)", "least(y0, y1)", "greatest(x0, x1)", "greatest(y0, y1)", copies)}
        ),
        pieces AS MATERIALIZED (
            SELECT flight_id, single OR enter > 0 AS opens,
                x0 + enter * (x1 - x0) AS px, y0 + enter * (y1 - y0) AS py,
                x1 - (1 - leave) * (x1 - x0) AS qx, y1 - (1 - leave) * (y1 - y0) AS qy
            FROM near WHERE enter <= leave
        ),
        -- Two lines meet if their boxes do and each has its ends on different sides of the other one.
        crossing AS (
            SELECT DISTINCT flight_id FROM (
                SELECT flight_id,
                    sign((cx - ax) * (py - ay) - (cy - ay) * (px - ax)) AS p,
                    sign((cx - ax) * (qy - ay) - (cy - ay) * (qx - ax)) AS q,
                    sign((qx - px) * (ay - py) - (qy - py) * (ax - px)) AS a,
                    sign((qx - px) * (cy - py) - (qy - py) * (cx - px)) AS c
                FROM (SELECT *, {bands_of("py", "qy")} AS band FROM pieces) JOIN side_parts USING (band)
                WHERE greatest(px, qx) >= least(ax, cx) AND least(px, qx) <= greatest(ax, cx)
                    AND greatest(py, qy) >= least(ay, cy) AND least(py, qy) <= greatest(ay, cy)
            ) WHERE p * q <= 0 AND a * c <= 0
        ),
        -- Lines that cross no side are inside all the way or not at all, so the point where a connected stretch begins
        -- decides. From inside, there is an odd number of sides to the east.
        inside AS (
            SELECT DISTINCT flight_id FROM (
                SELECT DISTINCT flight_id, px, py FROM pieces WHERE opens AND flight_id NOT IN (FROM crossing)
            ) JOIN side_parts ON band = {_band("py", corners)} AND (ay > py) <> (cy > py) AND px < ax + (cx - ax) * (py - ay) / (cy - ay)
            GROUP BY flight_id, px, py HAVING count(*) % 2 = 1
        )
        FROM clear UNION FROM crossing UNION FROM inside ORDER BY flight_id""",
        **parameters,
        **side_parameters,
    )
    return [flight_id for (flight_id,) in found.fetchall()]


#: Eastern end of a flight. Its box has west > east if it crosses the 180th meridian.
_EAST_END = "CASE WHEN west > east THEN east + 360 ELSE east END"


#: An area as closed lines of (longitude, latitude). What is inside an odd number of them is inside the area.
Rings = list[list[tuple[float, float]]]


def _checked_rings(given: Iterable[Sequence[tuple[float, float]]]) -> Rings:
    """The rings, all moved by the same whole turns, so that the westernmost corner lies between -180 and 180."""
    rings = [[(float(x), float(y)) for x, y in ring] for ring in given]
    for corners in rings:
        if len(corners) > 1 and corners[0] == corners[-1]:
            corners.pop()
        if len(corners) < 3:
            raise ValueError("An area needs at least three corners")
        if not all(isfinite(x) and abs(y) <= 90 for x, y in corners):
            raise ValueError("Each corner of an area needs a longitude and a latitude in degrees")
    west = min(x for ring in rings for x, _ in ring)
    if max(x for ring in rings for x, _ in ring) - west > 360:
        raise ValueError("An area cannot be wider than the world")
    turns = 360 * ((west + 180) // 360)
    return [[(x - turns, y) for x, y in ring] for ring in rings]


def _copies(rings: Rings, reach: float) -> list[Rings]:
    """The area, also one turn further east or west as far as it is within ``reach`` degrees of longitude 0."""
    west, east = min(x for ring in rings for x, _ in ring), max(x for ring in rings for x, _ in ring)
    turns = [turn for turn in (0, -360, 360) if west + turn <= reach and east + turn >= -reach]
    return [[[(x + turn, y) for x, y in ring] for ring in rings] for turn in turns]


def _boxes_meet(west: str, south: str, east: str, north: str, copies: list[Rings]) -> str:
    """Condition for a box, given as SQL expressions, that meets the box of the area or of one of its copies."""
    latitudes = [y for ring in copies[0] for _, y in ring]
    boxes = [
        (min(x for ring in copy for x, _ in ring), max(x for ring in copy for x, _ in ring))
        for copy in copies
    ]
    meets = " OR ".join(f"({west} <= {_double(high)} AND {east} >= {_double(low)})" for low, high in boxes)
    return f"{south} <= {_double(max(latitudes))} AND {north} >= {_double(min(latitudes))} AND ({meets})"


def _lines_of(ring: list[tuple[float, float]]) -> Iterable[tuple[tuple[float, float], tuple[float, float]]]:
    """Its sides, with the one from the last corner to the first."""
    return zip(ring, ring[1:] + ring[:1], strict=True)


def _sides(copies: list[Rings]) -> tuple[str, dict[str, list[float]]]:
    """The sides as a query with its parameters. Written into the query, thousands of them would take seconds to read."""
    sides = [(*a, *b) for copy in copies for ring in copy for a, b in _lines_of(ring)]
    names = ("side_ax", "side_ay", "side_cx", "side_cy")
    lists = ", ".join(f"unnest(${name}::DOUBLE[]) AS {name}" for name in names)
    query = f"SELECT side_ax, {_mercator('side_ay')}, side_cx, {_mercator('side_cy')} FROM (SELECT {lists})"
    return query, dict(zip(names, map(list, zip(*sides, strict=True)), strict=True))


def _mercator(latitude: str) -> str:
    """The height on the map, in the same unit as degrees of longitude. The poles would be infinitely far away."""
    return f"degrees(ln(tan(radians(45 + least(greatest({latitude}, -89.9), 89.9) / 2))))"


def _clearings(copies: list[Rings]) -> str:
    """Rectangles that lie completely inside the area, as (band, west, east). They need not cover all of it.

    The area is cut into horizontal bands. Within a band, the sides that pass through it take up some stretches from
    west to east; what is left between them is either inside or outside over the full height of the band.
    """
    margin = 1e-9  # degrees, far more than any rounding
    rows = ["(-1, 0.0::DOUBLE, 0.0::DOUBLE)"]  # so that the list is never empty
    corners = [corner for ring in copies[0] for corner in ring]
    south, height = _extent(corners)
    lines = [
        ((ax, _map_height(ay)), (bx, _map_height(by)))
        for ring in copies[0]
        for (ax, ay), (bx, by) in _lines_of(ring)
    ]
    bands: list[list[tuple[float, float, float]]] = [[] for _ in range(BANDS)]
    for (ax, ay), (bx, by) in lines:
        if ay > by:
            ax, ay, bx, by = bx, by, ax, ay
        lowest = max(0, floor((ay - margin - south) / height * BANDS))
        highest = min(BANDS - 1, floor((by + margin - south) / height * BANDS))
        for band in range(lowest, highest + 1):
            bottom = south + band * height / BANDS
            middle, top = bottom + height / BANDS / 2, bottom + height / BANDS

            def x_at(y: float, ax=ax, ay=ay, bx=bx, by=by) -> float:
                return bx if y >= by else ax if y <= ay else ax + (bx - ax) * (y - ay) / (by - ay)

            ends = (ax, bx) if ay == by else (x_at(bottom - margin), x_at(top + margin))
            passes = (ay > middle) != (by > middle)
            bands[band].append((min(ends) - margin, max(ends) + margin, passes))
    for band, sides in enumerate(bands):
        reached, inside = -inf, False
        for west, east, passes in sorted(sides):
            if inside and west > reached:
                turns = [copy[0][0][0] - corners[0][0] for copy in copies]
                rows += [f"({band}, {_double(reached + turn)}, {_double(west + turn)})" for turn in turns]
            reached = max(reached, east)
            inside ^= passes
    return ", ".join(rows)


def _band(height: str, corners: list[tuple[float, float]]) -> str:
    south, total = _extent(corners)
    share = f"({height} - {_double(south)}) / {_double(total)}"
    return f"floor(least(greatest({share} * {BANDS}, -1), {BANDS}))::INTEGER"  # -1 and BANDS are outside


def _extent(corners: list[tuple[float, float]]) -> tuple[float, float]:
    """The southern end of the area on the map, and its height."""
    heights = [_map_height(y) for _, y in corners]
    return min(heights), max(max(heights) - min(heights), 1e-9)


def _map_height(latitude: float) -> float:
    """The same as ``_mercator``."""
    return degrees(log(tan(radians(45 + min(max(latitude, -89.9), 89.9) / 2))))


def _limits(low: float | None, high: float | None) -> tuple[str, str]:
    """As constants in SQL."""
    return (
        "'-infinity'::DOUBLE" if low is None else _double(low),
        "'infinity'::DOUBLE" if high is None else _double(high),
    )


def _add_limit(
    value: str, lowest: str, highest: str, limits: list[str], enter: list[str], leave: list[str]
) -> None:
    """Add the conditions for one value: ``value``1 at a point, and going steadily from ``value``0 to ``value``1."""
    v0, v1 = f"{value}0", f"{value}1"

    def meets(rising: str, falling: str, inside: int, outside: int) -> str:
        return f"""CASE WHEN {v0} IS NULL OR {v1} IS NULL THEN {outside}
            WHEN {v0} = {v1} THEN CASE WHEN {v0} BETWEEN {lowest} AND {highest} THEN {inside} ELSE {outside} END
            ELSE ((CASE WHEN {v1} > {v0} THEN {rising} ELSE {falling} END) - {v0}) / ({v1} - {v0}) END"""

    limits.append(f"{v1} BETWEEN {lowest} AND {highest}")
    enter.append(meets(lowest, highest, 0, 2))
    leave.append(meets(highest, lowest, 1, -1))


def _hour(microseconds: str) -> str:
    return f"floor({microseconds} / 3.6e9)::BIGINT"


def _microseconds(moment: dt.datetime | None) -> float | None:
    """Exact, unlike seconds with a fraction."""
    if moment is None:
        return None
    return float((moment - dt.datetime.fromtimestamp(0, dt.UTC)) // dt.timedelta(microseconds=1))


def _double(value: float) -> str:
    """A constant that is not taken for a decimal, which DuckDB would round before comparing it with a FLOAT."""
    return f"{float(value)!r}::DOUBLE"


# --- Arrow ------------------------------------------------------------------------------------------------------


def _rate(column: str, steps: int) -> str:
    """The value in whole steps. Written this way round because it takes half the time of ``greatest`` and ``least``."""
    largest = -MISSING_RATE - 1
    return f"""CASE WHEN abs({column}) <= {_double(largest / steps)} THEN ({column} * {steps})::SMALLINT
        WHEN isfinite({column}) THEN (sign({column}) * {largest})::SMALLINT ELSE ({MISSING_RATE})::SMALLINT END"""


def _portable(dataset: Dataset, source: str, condition: str) -> pa.RecordBatch:
    columns = columns_of(dataset._con, source)
    selected = ", ".join(f"{_plain(ident(name), kind)} AS {ident(name)}" for name, kind in columns.items())
    batch = _one_batch(dataset.sql(f"SELECT {selected} FROM {source} WHERE {condition}").to_arrow_table())
    arrays = [_smaller(array) if pa.types.is_string(array.type) else array for array in batch.columns]
    fields = [
        pa.field(name, array.type, metadata=_kind(kind))
        for (name, kind), array in zip(columns.items(), arrays, strict=True)
    ]
    return pa.RecordBatch.from_arrays(arrays, schema=pa.schema(fields))


def _kind(kind: str) -> dict[str, str] | None:
    """What a number means that is a moment."""
    return {"kind": "time"} if kind.startswith("TIMESTAMP") else {"kind": "date"} if kind == "DATE" else None


def _plain(column: str, kind: str) -> str:
    """An expression with a type every browser understands, for a column of any type a source may bring."""
    if kind.startswith("TIMESTAMP"):
        return f"epoch_us({column}) / 1e6"
    if kind == "DATE":
        return f"epoch({column})::DOUBLE"
    if kind.endswith("]"):
        return f"array_to_string({column}, ',')"
    if kind in ("BOOLEAN", "FLOAT", "DOUBLE", "INTEGER"):
        return column
    if kind in ("TINYINT", "SMALLINT", "UTINYINT", "USMALLINT"):
        return f"{column}::INTEGER"
    if kind in ("BIGINT", "UINTEGER", "UBIGINT", "HUGEINT", "UHUGEINT") or kind.startswith("DECIMAL"):
        return f"{column}::DOUBLE"
    return f"{column}::VARCHAR"


def _smaller(texts: pa.StringArray) -> pa.Array:
    """The texts as a dictionary, if that takes less space."""
    encoded = texts.dictionary_encode()
    return encoded if encoded.nbytes + encoded.dictionary.nbytes < texts.nbytes else texts


def _one_batch(table: pa.Table) -> pa.RecordBatch:
    batches = table.combine_chunks().to_batches()
    return batches[0] if batches else pa.RecordBatch.from_pylist([], schema=table.schema)
