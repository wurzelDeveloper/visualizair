"""Second step, per batch: remove repeated rows and positions, and mark implausible ones.

Creates the tables ``kept`` (one row per track and moment, numbered by ``row``), ``marked`` (rows with an implausible
position) and ``wrong_altitudes`` (rows whose altitude alone is implausible; their position stays on the line).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from typing import Any

import duckdb

from ..model import POINT_SCHEMA, REQUIRED
from ..sources.base import ImportOptions
from ..sql import EARTH_RADIUS_M, columns_of, drop_tables, parquet
from .stage import OUTSIDE_AREA, Extra

#: Why ``keep_rows`` leaves out a row.
REPEAT_RULES = ("duplicate", "repeated_position")
#: Slower aircraft may be parked, and then the same position again is real.
STANDING_MS = 1.0
#: Some sources give a repeated position a new time. It is recognised if the aircraft must have moved further than this.
SURE_MOVE_M = 20.0
#: Position times are only good to about a second, so a jump counts as impossible only if one second more would not
#: explain it either.
TIME_ERROR_S = 1.0
#: An aircraft is not faster than this many times the ground speed it reports. Without this, an outlier next to a slow
#: aircraft could look like a fast but possible flight on its way back.
SPEED_FACTOR = 2.0
#: Below this speed (m/s) no position counts as a jump, whatever is reported, because reported speeds can be wrong too.
SURE_SPEED_MS = 250.0
#: Faster changes of altitude are decoding errors.
MAX_CLIMB_MS = 100.0
#: Barometric and geometric altitude differ by less than this, whatever the weather.
MAX_BARO_GEO_DIFFERENCE_M = 3000.0
#: After a longer hole almost any distance is possible, so wrong rows just before it cause only one jump. The track is
#: cut there too, or the good rows after the hole would be judged together with them.
HOLE_S = 60.0
#: A jump is accepted as it is, rather than marking more rows than this to get rid of it. A stretch between two jumps
#: is therefore marked up to twice this length.
JUMP_COST_ROWS = 25
#: How many stretches back the search for a consistent track looks.
LOOK_BACK = 20


def keep_rows(
    con: duckdb.DuckDBPyConnection,
    files: Sequence[Path],
    extras: Sequence[Extra],
    settled: Sequence[int] = (),
) -> Counter[str]:
    """Create ``kept`` and return how many rows were left out per rule.

    Of several rows for one track and moment the most complete one wins, then the freshest; the rest of the order only
    makes the choice repeatable. Sources such as OpenSky repeat the last position until a new one arrives. If they give
    the time of the position, most repeats are duplicates. The others are given away by a moving aircraft that stays
    exactly where it was. ``breaks`` and ``crops`` count the flight boundaries and cut-out rows so far, over all rows: a
    change between two kept rows means that something happened in between, even if it was on a removed row.
    ``settled`` are the input groups in which this has been done before.
    """
    source = parquet(files, union_by_name=True)
    present = columns_of(con, source)
    own = [f.name for f in POINT_SCHEMA if f.name not in ("source_break", "removed_before")]
    extra_values = [
        f"{f'{e.column}::{e.type}' if e.column in present else f'NULL::{e.type}'} AS {e.column}"
        for e in extras
    ]
    can_repeat = f"input_group NOT IN ({', '.join(map(str, settled))})" if settled else "true"
    optional = [name for name in own if name not in REQUIRED] + [e.column for e in extras]
    filled = " + ".join(f"({name} IS NOT NULL)::INTEGER" for name in optional)
    con.execute(f"""
        CREATE TEMP TABLE kept AS
        WITH input AS (
            SELECT {", ".join([*own, *extra_values])}, input_group, removed_by,
                sum(coalesce(source_break, false)::INTEGER) OVER moment AS breaks,
                sum(coalesce(removed_before, false)::INTEGER
                    + coalesce(removed_by = {OUTSIDE_AREA}, false)::INTEGER) OVER moment AS crops
            FROM {source}
            WHERE track_key IS NOT NULL AND timestamp IS NOT NULL
            WINDOW moment AS (PARTITION BY track_key ORDER BY timestamp)
        ), usable AS (
            SELECT * EXCLUDE (removed_by),
                CASE
                    WHEN timestamp = lag(timestamp) OVER track THEN 'duplicate'
                    WHEN {can_repeat} AND latitude = lag(latitude) OVER track AND longitude = lag(longitude) OVER track
                        AND CASE WHEN position_age_s IS NULL
                            THEN NOT coalesce(groundspeed_ms < {STANDING_MS}, on_ground, false)
                            ELSE groundspeed_ms * epoch(timestamp - lag(timestamp) OVER track) > {SURE_MOVE_M} END
                    THEN 'repeated_position'
                END AS repeats
            FROM input WHERE removed_by IS NULL
            WINDOW track AS (
                PARTITION BY track_key
                ORDER BY timestamp, {filled} DESC, position_age_s, input_group, hash({", ".join([*own, *(e.column for e in extras)])}))
        )
        SELECT row_number() OVER () AS row, * FROM usable""")
    left_out = con.execute(
        "SELECT repeats, count(*) FROM kept WHERE repeats IS NOT NULL GROUP BY repeats"
    ).fetchall()
    con.execute("DELETE FROM kept WHERE repeats IS NOT NULL")
    con.execute("ALTER TABLE kept DROP COLUMN repeats")
    return Counter(dict.fromkeys(REPEAT_RULES, 0) | dict(left_out))


def mark_implausible(con: duckdb.DuckDBPyConnection, options: ImportOptions) -> Counter[str]:
    """Create ``marked`` and ``wrong_altitudes`` and return the number of rows per rule."""
    con.execute("CREATE TEMP TABLE marked (row BIGINT)")
    con.execute("CREATE TEMP TABLE wrong_altitudes (row BIGINT)")
    return Counter(
        implausible_jump=_mark_jumps(con, options.max_speed_ms),
        implausible_altitude=_mark_altitudes(con, options.max_altitude_m),
    )


# --- Jumps ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stretch:
    """Consecutive rows of a track without an impossible jump or a hole between them."""

    track_key: str
    number: int
    rows: int
    start: float  # seconds
    start_latitude: float
    start_longitude: float
    start_limit: float  # the speed (m/s) this aircraft can have, judged by its first row
    end: float
    end_latitude: float
    end_longitude: float
    end_limit: float


def _mark_jumps(con: duckdb.DuckDBPyConnection, max_speed_ms: float) -> int:
    """Mark the rows that do not fit the rest of their track.

    A single wrong position causes two jumps, there and back, so a jump alone does not say which side is wrong. The
    track is therefore cut at its jumps and holes, and short stretches are marked if the track is possible without
    them. The two rows beside a jump become stretches of their own: the way back from an outlier may take long enough to
    pass as a flight, and the outlier must not take the good rows after it along. Between two long stretches the jump
    stays, because nothing says which one is wrong; no line is drawn there.
    """
    con.execute(f"""
        CREATE TEMP TABLE hops AS
        WITH steps AS (
            SELECT row, track_key, timestamp, latitude, longitude,
                {speed_limit("groundspeed_ms", max_speed_ms)} AS speed_limit,
                greatest(speed_limit, lag(speed_limit) OVER track) AS step_limit,
                distance_m(lag(latitude) OVER track, lag(longitude) OVER track, latitude, longitude) AS distance,
                epoch_us(timestamp) - epoch_us(lag(timestamp) OVER track) AS dt_us
            FROM kept WINDOW track AS (PARTITION BY track_key ORDER BY timestamp)
        )
        SELECT * EXCLUDE (step_limit, distance, dt_us),
            coalesce({impossible("distance", "dt_us / 1e6", "step_limit")}, false) AS jump,
            coalesce(dt_us > {HOLE_S} * 1e6, false) AS hole
        FROM steps""")
    con.execute("""
        CREATE TEMP TABLE stretches AS
        WITH cuts AS (
            SELECT *, jump OR hole OR coalesce(lag(jump) OVER track OR lead(jump) OVER track, false) AS cut
            FROM hops WHERE track_key IN (SELECT track_key FROM hops WHERE jump)
            WINDOW track AS (PARTITION BY track_key ORDER BY timestamp)
        )
        SELECT *, sum(cut::INTEGER) OVER (PARTITION BY track_key ORDER BY timestamp) AS number FROM cuts""")
    rows = con.execute("""
        SELECT track_key, number, count(*),
            epoch(min(timestamp)), arg_min(latitude, timestamp), arg_min(longitude, timestamp),
            arg_min(speed_limit, timestamp),
            epoch(max(timestamp)), arg_max(latitude, timestamp), arg_max(longitude, timestamp),
            arg_max(speed_limit, timestamp)
        FROM stretches GROUP BY ALL ORDER BY track_key, number""").fetchall()
    wrong = []
    for _, stretches in groupby((Stretch(*row) for row in rows), key=lambda s: s.track_key):
        wrong += misfits(list(stretches))
    if wrong:
        con.execute(
            """INSERT INTO marked
               SELECT row FROM stretches
               JOIN (SELECT unnest($keys) AS track_key, unnest($numbers) AS number) USING (track_key, number)""",
            {"keys": [s.track_key for s in wrong], "numbers": [s.number for s in wrong]},
        )
    drop_tables(con, ("hops", "stretches"))
    return sum(s.rows for s in wrong)


def misfits(stretches: Sequence[Stretch]) -> list[Stretch]:
    """The stretches that are left out of the best chain."""
    chain = set(_best_chain(stretches, _reachable))
    return [s for i, s in enumerate(stretches) if i not in chain]


def _best_chain(stretches: Sequence[Any], possible: Callable[[Any, Any], bool]) -> list[int]:
    """Numbers of the stretches to keep: the most rows, less a price for every impossible step that remains."""
    score = [s.rows for s in stretches]  # of the best chain that ends with this stretch
    previous: list[int | None] = [None] * len(stretches)
    for i, stretch in enumerate(stretches):
        for j in range(i - 1, max(0, i - LOOK_BACK) - 1, -1):
            price = 0 if possible(stretches[j], stretch) else JUMP_COST_ROWS
            if score[j] + stretch.rows - price > score[i]:
                score[i], previous[i] = score[j] + stretch.rows - price, j
    chain = []
    link: int | None = max(range(len(stretches)), key=score.__getitem__)
    while link is not None:
        chain.append(link)
        link = previous[link]
    return chain[::-1]


def speed_limit(groundspeed: str, max_speed_ms: float) -> str:
    """SQL: the speed an aircraft can have at most, given what it reports."""
    by_report = f"greatest({SURE_SPEED_MS}, {SPEED_FACTOR} * {groundspeed})"
    return (
        f"CASE WHEN {groundspeed} IS NULL THEN {max_speed_ms!r} ELSE least({max_speed_ms!r}, {by_report}) END"
    )


def impossible(distance: str, seconds: str, limit: str) -> str:
    """SQL: an aircraft with this speed limit does not cover this distance in this time."""
    return f"{distance} > {limit} * ({seconds} + {TIME_ERROR_S})"


def _reachable(before: Stretch, after: Stretch) -> bool:
    distance = _distance_m(
        before.end_latitude, before.end_longitude, after.start_latitude, after.start_longitude
    )
    limit = max(before.end_limit, after.start_limit)
    return distance <= limit * (after.start - before.end + TIME_ERROR_S)


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1.0, sqrt(h)))


# --- Altitudes --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Climb:
    """Consecutive altitudes of a series without an impossible step between them."""

    track_key: str
    geometric: bool
    number: int
    rows: int
    start: float  # seconds
    start_height: float
    end: float
    end_height: float


def _mark_altitudes(con: duckdb.DuckDBPyConnection, max_altitude_m: float) -> int:
    """Mark altitudes that no climb explains: first short errors at any height, then doubtful great heights.

    Rows with a barometric altitude and those with only a geometric one are two series (``geometric``), because going
    from one kind to the other is not a climb. Rows on the ground are left alone: sources often give 0 there.
    """
    con.execute("""
        CREATE TEMP TABLE heights AS
        SELECT row, track_key, timestamp, altitude_m IS NULL AS geometric,
            coalesce(altitude_m, geoaltitude_m) AS height, altitude_m - geoaltitude_m AS difference
        FROM kept ANTI JOIN marked USING (row)
        WHERE height IS NOT NULL AND on_ground IS NOT TRUE""")
    marked = _mark_altitude_errors(con) + _mark_great_heights(con, max_altitude_m)
    drop_tables(con, ("heights",))
    return marked


def _mark_altitude_errors(con: duckdb.DuckDBPyConnection) -> int:
    """Mark short runs of altitudes that step away and back again, found like the jumps between positions."""
    con.execute(f"""
        CREATE TEMP TABLE climbs AS
        WITH steps AS (
            SELECT row, track_key, geometric, timestamp, height, {_impossible_climb("lag")} AS step
            FROM heights WINDOW series AS (PARTITION BY track_key, geometric ORDER BY timestamp)
        )
        SELECT *, sum(coalesce(step, false)::INTEGER) OVER (PARTITION BY track_key, geometric ORDER BY timestamp) AS number
        FROM steps SEMI JOIN (SELECT track_key, geometric FROM steps WHERE step) USING (track_key, geometric)""")
    rows = con.execute("""
        SELECT track_key, geometric, number, count(*),
            epoch(min(timestamp)), arg_min(height, timestamp), epoch(max(timestamp)), arg_max(height, timestamp)
        FROM climbs GROUP BY ALL ORDER BY track_key, geometric, number""").fetchall()
    wrong = []
    for _, climbs in groupby((Climb(*row) for row in rows), key=lambda c: (c.track_key, c.geometric)):
        wrong += altitude_errors(list(climbs))
    if wrong:
        con.execute(
            """INSERT INTO wrong_altitudes
               SELECT row FROM climbs
               JOIN (SELECT unnest($keys) AS track_key, unnest($kinds) AS geometric, unnest($numbers) AS number)
               USING (track_key, geometric, number)""",
            {
                "keys": [c.track_key for c in wrong],
                "kinds": [c.geometric for c in wrong],
                "numbers": [c.number for c in wrong],
            },
        )
    drop_tables(con, ("climbs",))
    return sum(c.rows for c in wrong)


def altitude_errors(climbs: Sequence[Climb]) -> list[Climb]:
    """What is left out of the best chain, if the altitude is possible without it.

    Otherwise nothing says what is wrong: a fighter that climbs faster than our limit takes many impossible steps.
    """
    chain = _best_chain(climbs, _climbable)
    wrong = [*climbs[: chain[0]], *climbs[chain[-1] + 1 :]]
    for before, after in pairwise(chain):
        if _climbable(climbs[before], climbs[after]):
            wrong += climbs[before + 1 : after]
    return wrong


def _mark_great_heights(con: duckdb.DuckDBPyConnection, max_altitude_m: float) -> int:
    """Mark heights above the limit, unless the aircraft climbed there or has always been there.

    Balloons and research aircraft do fly that high. They get there gradually, and their geometric altitude agrees. A
    decoding error starts or ends with a step no aircraft can climb, or contradicts the geometric altitude.
    """
    inserted = con.execute(f"""
        INSERT INTO wrong_altitudes
        WITH steps AS (
            SELECT *, height > {max_altitude_m!r} AS high, high IS DISTINCT FROM lag(high) OVER series AS new_run,
                {_impossible_climb("lag")} AS step_before, {_impossible_climb("lead")} AS step_after,
                lag(row) OVER series IS NULL AND lead(row) OVER series IS NULL AS alone
            FROM heights ANTI JOIN wrong_altitudes USING (row)
            WHERE track_key IN (SELECT track_key FROM heights WHERE height > {max_altitude_m!r})
            WINDOW series AS (PARTITION BY track_key, geometric ORDER BY timestamp)
        ), runs AS (
            SELECT *, coalesce(lead(new_run) OVER series, true) AS run_ends, sum(new_run::INTEGER) OVER series AS run
            FROM steps WINDOW series AS (PARTITION BY track_key, geometric ORDER BY timestamp)
        ), judged AS (
            SELECT row, high,
                bool_or(alone OR new_run AND coalesce(step_before, false) OR run_ends AND coalesce(step_after, false))
                    OVER run_rows
                OR coalesce(median(abs(difference)) OVER run_rows > {MAX_BARO_GEO_DIFFERENCE_M}, false) AS wrong
            FROM runs WINDOW run_rows AS (PARTITION BY track_key, geometric, run)
        )
        SELECT row FROM judged WHERE high AND wrong""").fetchall()
    return inserted[0][0]


def _impossible_climb(neighbour: str) -> str:
    """SQL: no aircraft climbs or descends that much since the row before (``lag``) or until the one after (``lead``)."""
    seconds = f"abs(epoch({neighbour}(timestamp) OVER series - timestamp))"
    return f"abs(height - {neighbour}(height) OVER series) > {MAX_CLIMB_MS} * ({seconds} + {TIME_ERROR_S})"


def _climbable(before: Climb, after: Climb) -> bool:
    return abs(after.start_height - before.end_height) <= MAX_CLIMB_MS * (
        after.start - before.end + TIME_ERROR_S
    )
