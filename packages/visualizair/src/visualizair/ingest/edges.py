"""Where the data ends: the borders of the area, the altitude limit and the hours without reception.

A track that stops there was cut by the data and did not land or vanish.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

import duckdb

from ..sources.base import Area, ImportOptions
from ..sql import METRES_PER_DEGREE, literal
from .stage import OUTSIDE_AREA

#: A track stops "at the border" if it leads towards it and is this close, or would be there in ``REACH_S`` seconds.
BORDER_MARGIN_M = 1500.0
REACH_S = 15.0
ALTITUDE_MARGIN_M = 150.0
TIME_MARGIN_S = 120

#: The outermost position of a data set is only a border if at least so many tracks stop near it, ...
MIN_STOPS = 5
#: ... many times more than in the strip of the same width just inside, ...
MIN_CONTRAST = 3
#: ... and spread along it (metres), not all at one airport that happens to lie there.
MIN_SPREAD_M = 10_000.0

#: A stretch without any row in a group is an outage, not a quiet night, if so many tracks stop or start with it. In a
#: year around one airport, three tracks did so by chance several times; every known outage had at least four.
MIN_OUTAGE_TRACKS = 4

SIDES = ("west", "south", "east", "north")


@dataclass
class Edges:
    """What was found out about the borders of one input group."""

    start: str  # first and last moment with a plausible position
    end: str
    box: dict[str, float]  # outermost plausible positions
    altitude_max_m: float | None
    borders: list[str] = field(default_factory=list)  # sides of the box at which tracks are cut
    altitude_limit: bool = False  # tracks are cut at altitude_max_m
    outages: list[tuple[str, str]] = field(default_factory=list)  # hours without data at which tracks are cut
    stops: dict[str, int] = field(default_factory=dict)  # evidence: tracks that stop at each side

    def as_dict(self) -> dict:
        return asdict(self)


def note_extent(con: duckdb.DuckDBPyConnection) -> None:
    """Remember the outermost positions and the rows per hour of the current batch."""
    con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS extents (
            input_group UTINYINT, start TIMESTAMPTZ, "end" TIMESTAMPTZ,
            west DOUBLE, south DOUBLE, east DOUBLE, north DOUBLE, top FLOAT)""")
    con.execute("CREATE TEMP TABLE IF NOT EXISTS hours (hour TIMESTAMPTZ, input_group UTINYINT, rows BIGINT)")
    con.execute("""
        INSERT INTO extents
        SELECT input_group, min(timestamp), max(timestamp), min(longitude), min(latitude), max(longitude), max(latitude), max(altitude_m) FILTER (altitude_plausible)
        FROM points WHERE plausible GROUP BY input_group""")
    con.execute("""
        INSERT INTO hours
        SELECT time_bucket(INTERVAL 1 hour, timestamp), input_group, count(*) FROM points GROUP BY ALL""")


def find_edges(
    con: duckdb.DuckDBPyConnection, staged: str, options: ImportOptions, groups: int
) -> dict[int, Edges]:
    """Borders per input group. ``staged`` is the SQL of the staged input, used to find times without any row."""
    con.execute(f"""
        CREATE TEMP TABLE stops AS
        SELECT track_key, first_input_group AS input_group, start AS moment, first_latitude AS latitude,
            first_longitude AS longitude, first_altitude_m AS altitude_m, first_groundspeed_ms AS groundspeed_ms,
            {_course_out("first")} AS course_out,
            coalesce(-first_vertical_rate_ms, altitude_max_m - altitude_min_m) AS climb_out
        FROM flight_facts WHERE first_on_ground IS NOT TRUE
        UNION ALL
        SELECT track_key, last_input_group, "end", last_latitude, last_longitude, last_altitude_m, last_groundspeed_ms,
            {_course_out("last")}, coalesce(last_vertical_rate_ms, altitude_max_m - altitude_min_m)
        FROM flight_facts WHERE last_on_ground IS NOT TRUE""")
    _find_silences(con, staged, options)
    edges = {}
    for group in range(groups):
        extent = con.execute(
            """SELECT min(start), max("end"), min(west), min(south), max(east), max(north), max(top) FROM extents
               WHERE input_group = $group HAVING count(*) > 0""",
            {"group": group},
        ).fetchall()
        if not extent:
            continue
        start, end, *box, top = extent[0]
        found = Edges(start.isoformat(), end.isoformat(), dict(zip(SIDES, box, strict=True)), top)
        _find_borders(con, group, found)
        _find_ceiling(con, group, found)
        _find_outages(con, group, found)
        edges[group] = found
    con.execute("DROP TABLE stops")
    return edges


def _find_borders(con: duckdb.DuckDBPyConnection, group: int, edges: Edges) -> None:
    for side in SIDES:
        along = "longitude" if side in ("south", "north") else "latitude"
        scale = (
            f"{METRES_PER_DEGREE} * cos(radians(latitude))"
            if along == "longitude"
            else f"{METRES_PER_DEGREE}"
        )
        at_border, inside, spread = con.execute(
            f"""SELECT count(*) FILTER (WHERE distance <= margin),
                    count(*) FILTER (WHERE distance > margin AND distance <= 2 * margin),
                    coalesce(quantile_cont(place, 0.9) FILTER (WHERE distance <= margin)
                             - quantile_cont(place, 0.1) FILTER (WHERE distance <= margin), 0)
                FROM (SELECT {_distance_to(side, edges.box[side])} AS distance, {_margin()} AS margin,
                             {along} * {scale} AS place
                      FROM stops WHERE input_group = $group AND {_heads_for(side, "course_out")})""",
            {"group": group},
        ).fetchall()[0]
        edges.stops[side] = at_border
        if _is_edge(at_border, inside) and spread >= MIN_SPREAD_M:
            edges.borders.append(side)


def _find_ceiling(con: duckdb.DuckDBPyConnection, group: int, edges: Edges) -> None:
    """Level flights at the greatest height do not count: a limit cuts tracks that climb out or come down from above."""
    if edges.altitude_max_m is None:
        return
    at_limit, below = con.execute(
        f"""SELECT count(*) FILTER (WHERE depth <= {ALTITUDE_MARGIN_M}),
                count(*) FILTER (WHERE depth > {ALTITUDE_MARGIN_M} AND depth <= {2 * ALTITUDE_MARGIN_M})
            FROM (SELECT $top - altitude_m AS depth FROM stops
                  WHERE input_group = $group AND climb_out > 0)""",
        {"group": group, "top": edges.altitude_max_m},
    ).fetchall()[0]
    edges.stops["altitude"] = at_limit
    edges.altitude_limit = _is_edge(at_limit, below)


def _is_edge(at_edge: int, inside: int) -> bool:
    return at_edge >= MIN_STOPS and at_edge >= MIN_CONTRAST * inside


def _find_silences(con: duckdb.DuckDBPyConnection, staged: str, options: ImportOptions) -> None:
    """Times longer than ``gap_s`` in which a group has no row at all, removed ones included, plus both ends."""
    con.execute(f"""
        CREATE TEMP TABLE silences AS
        WITH minutes AS (
            SELECT DISTINCT input_group, epoch_us(timestamp) // 60000000 AS minute FROM {staged}
            WHERE timestamp IS NOT NULL AND (removed_by IS NULL OR removed_by >= {OUTSIDE_AREA})
        ), steps AS (
            SELECT *, lead(minute) OVER (PARTITION BY input_group ORDER BY minute) AS next FROM minutes
        )
        SELECT input_group, make_timestamptz((minute + 1) * 60000000) AS "from", make_timestamptz(next * 60000000) AS "to"
        FROM steps WHERE (next - minute - 1) * 60 > {options.gap_s!r}""")


def _find_outages(con: duckdb.DuckDBPyConnection, group: int, edges: Edges) -> None:
    rows = con.execute(
        f"""SELECT "from", "to"
            FROM silences JOIN stops ON stops.input_group = silences.input_group AND (
                stops.moment BETWEEN "from" - INTERVAL {TIME_MARGIN_S} seconds AND "from"
                OR stops.moment BETWEEN "to" AND "to" + INTERVAL {TIME_MARGIN_S} seconds)
            WHERE silences.input_group = $group
            GROUP BY ALL
            HAVING greatest(count(DISTINCT track_key) FILTER (WHERE moment <= "from"),
                            count(DISTINCT track_key) FILTER (WHERE moment >= "to")) >= {MIN_OUTAGE_TRACKS}
            ORDER BY 1""",
        {"group": group},
    ).fetchall()
    edges.outages = [(start.isoformat(), end.isoformat()) for start, end in rows]


def _distance_to(side: str, border: float, prefix: str = "") -> str:
    """Metres from a position to one side of a box; the shorter way round for longitudes."""
    if side in ("south", "north"):
        return f"abs({prefix}latitude - {border!r}) * {METRES_PER_DEGREE}"
    degrees = f"abs({prefix}longitude - {border!r})"
    return f"least({degrees}, 360 - {degrees}) * {METRES_PER_DEGREE} * cos(radians({prefix}latitude))"


def _course_out(end: str) -> str:
    """Course by which an aircraft leaves the data: its own at the end, the opposite at the start."""
    return "last_track" if end == "last" else "first_track + 180"


def _heads_for(side: str, course: str) -> str:
    """Whether a course leads over a side of the box and not along it. An unknown course might."""
    outwards = {"north": 0, "east": 90, "south": 180, "west": 270}[side]
    return f"coalesce(cos(radians({course} - {outwards})) > 0.05, true)"


def _margin(prefix: str = "") -> str:
    return f"greatest({BORDER_MARGIN_M}, {REACH_S} * coalesce({prefix}groundspeed_ms, 0))"


def reason_sql(
    end: str, edges: dict[int, Edges], options: ImportOptions, areas: Mapping[int, Area | None]
) -> str:
    """SQL for why a flight starts (``end="first"``) or ends (``"last"``) where it does.

    ``areas``: to which the data of a group had been cut before this import.

    The on-ground flag comes first, because an aircraft on the ground did land, wherever that is.
    """
    prefix = f"{end}_"
    moment = "start" if end == "first" else '"end"'
    side_of_silence = 1 if end == "first" else 0  # a flight starts after a silence and ends before it
    by_time, by_area, by_altitude = [], [], []
    for group, found in edges.items():
        here = f"{prefix}input_group = {group}"
        moments = [found.start if end == "first" else found.end, *(o[side_of_silence] for o in found.outages)]
        near = " OR ".join(
            f"abs(epoch({moment} - TIMESTAMPTZ {literal(value)})) <= {TIME_MARGIN_S}" for value in moments
        )
        by_time.append(f"({here} AND ({near}))")
        borders = [(side, found.box[side]) for side in found.borders]
        borders += _borders_of(options.area) + _borders_of(areas.get(group))
        by_area += [
            f"({here} AND {_distance_to(side, value, prefix)} <= {_margin(prefix)}"
            f" AND {_heads_for(side, _course_out(end))})"
            for side, value in borders
        ]
        if found.altitude_limit:
            by_altitude.append(
                f"({here} AND {prefix}altitude_m >= {found.altitude_max_m - ALTITUDE_MARGIN_M!r})"
            )
    cases = [f"WHEN {prefix}on_ground THEN 'ground'"]
    for reason, conditions in (
        ("time_edge", by_time),
        ("area_edge", by_area),
        ("altitude_limit", by_altitude),
    ):
        if conditions:
            cases.append(f"WHEN {' OR '.join(conditions)} THEN '{reason}'")
    return f"CASE {' '.join(cases)} ELSE 'air' END"


def _borders_of(area: Area | None) -> list[tuple[str, float]]:
    if area is None:
        return []
    return [
        (side, getattr(area, side))
        for side in SIDES
        # A border at a pole or at the 180th meridian does not cut anything.
        if abs(getattr(area, side)) < (90 if side in ("south", "north") else 180)
    ]
