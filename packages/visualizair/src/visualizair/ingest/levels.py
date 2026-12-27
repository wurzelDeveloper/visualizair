"""Fourth step, per batch: choose the rows of the coarser levels and put everything together.

Creates ``points``: every kept row with its flight number, the finest level it belongs to and its weight in seconds.
"""

from __future__ import annotations

import duckdb

from ..sources.base import ImportOptions
from ..sql import drop_tables
from .clean import impossible, speed_limit

#: Time steps of the coarser levels, which are named after them.
FINE_STEP_S, COARSE_STEP_S = 5, 30
#: A course between two rows is only meaningful if the aircraft moved further than position noise.
MIN_MOVE_M = 50.0
#: Without an on-ground flag, faster rows count as flying.
FLYING_MS = 25.0


def build_points(con: duckdb.DuckDBPyConnection, options: ImportOptions) -> None:
    """Join the results of all steps back to the complete rows.

    ``level`` is 2 for rows in all levels, 1 for rows in raw and 5s, 0 for raw only. ``dt_s``, ``dt_5s`` and ``dt_30s``
    are the seconds a row stands for at each level: up to the next row of that level, without the part of a hole that
    is longer than ``line_gap_s``. Implausible rows stand for no time, and ``decides`` is false for them: they do not
    describe their flight, unless it has no other rows.
    """
    _lines(con, options)
    _fine_level(con)
    _coarse_level(con, options)
    con.execute("""
        CREATE TEMP TABLE points AS
        WITH implausible AS (
            SELECT row, flight, sequence < 0 AS decides FROM seats JOIN numbers USING (track_key, sequence)
        )
        SELECT kept.* EXCLUDE (row, breaks, crops, source_flight),
            coalesce(lines.flight, implausible.flight) AS flight,
            implausible.row IS NULL AS plausible, wrong_altitudes.row IS NULL AS altitude_plausible,
            coalesce(implausible.decides, true) AS decides,
            CASE WHEN coarse.row IS NOT NULL THEN 2 WHEN fine.row IS NOT NULL THEN 1 ELSE 0 END::UTINYINT AS level,
            coalesce(lines.gap_before, true) AS gap_before,
            coalesce(lines.dt_s, 0)::FLOAT AS dt_s, fine.dt_s::FLOAT AS dt_5s, coarse.dt_s::FLOAT AS dt_30s,
            coalesce(lines.is_first, false) AS is_first, coalesce(lines.is_last, false) AS is_last,
            lines.rule, lines.flight_key, lines.source_row, lines.distance, lines.crosses_180,
            coalesce(NOT kept.on_ground, lines.flying) AS airborne
        FROM kept
        LEFT JOIN lines USING (row) LEFT JOIN fine USING (row) LEFT JOIN coarse USING (row)
        LEFT JOIN implausible USING (row) LEFT JOIN wrong_altitudes USING (row)""")
    drop_tables(
        con, ("kept", "marked", "wrong_altitudes", "flown", "seats", "numbers", "lines", "fine", "coarse")
    )


def _lines(con: duckdb.DuckDBPyConnection, options: ImportOptions) -> None:
    """Within each flight: where the line is interrupted, and ``clock``, the seconds flown so far without holes.

    A line is interrupted by a long hole, by rows that were cut out, and by a jump that could not be resolved.
    """
    con.execute(f"""
        CREATE TEMP TABLE lines AS
        WITH steps AS (
            SELECT * EXCLUDE (dt_s, distance, crosses_180, groundspeed_ms),
                rule IS NOT NULL AS is_first,
                {speed_limit("groundspeed_ms", options.max_speed_ms)} AS speed_limit,
                greatest(speed_limit, lag(speed_limit) OVER (PARTITION BY track_key ORDER BY timestamp)) AS step_limit,
                rule IS NULL AND {impossible("distance", "dt_s", "step_limit")} AS jump,
                CASE WHEN rule IS NULL AND NOT jump THEN distance END AS distance,
                rule IS NULL AND coalesce(crosses_180, false) AS crosses_180,
                rule IS NULL AND (dt_s > {options.line_gap_s!r} OR cropped OR jump) AS gap_before,
                CASE WHEN rule IS NULL THEN least(dt_s, {options.line_gap_s!r}) ELSE 0 END AS step_s,
                coalesce(groundspeed_ms, CASE WHEN rule IS NULL THEN distance / dt_s END) > {FLYING_MS} AS flying
            FROM flown JOIN numbers USING (track_key, sequence)
        )
        SELECT *,
            lead(row) OVER flight_rows IS NULL AS is_last,
            coalesce(lead(gap_before) OVER flight_rows, false) AS gap_after,
            coalesce(lead(step_s) OVER flight_rows, 0) AS dt_s,
            sum(step_s) OVER flight_rows AS clock,
            lag(timestamp) OVER flight_rows AS previous
        FROM steps WINDOW flight_rows AS (PARTITION BY flight ORDER BY timestamp)""")


def _fine_level(con: duckdb.DuckDBPyConnection) -> None:
    """The first row of each time step, the ends of the flight and both sides of every interruption."""
    con.execute(f"""
        CREATE TEMP TABLE fine AS
        WITH chosen AS (
            SELECT row, flight, timestamp, clock, track, latitude, longitude,
                is_first OR is_last OR gap_before OR gap_after AS fixed
            FROM lines
            WHERE fixed OR {_step("timestamp", FINE_STEP_S)} <> {_step("previous", FINE_STEP_S)}
        ), moves AS (
            SELECT *, lead(clock) OVER flight_rows - clock AS span,
                lag(timestamp) OVER flight_rows AS previous,
                lag(latitude) OVER flight_rows AS lat0, lag(longitude) OVER flight_rows AS lon0
            FROM chosen WINDOW flight_rows AS (PARTITION BY flight ORDER BY timestamp)
        )
        SELECT row, flight, timestamp, clock, fixed, previous,
            coalesce(span, 0) AS dt_s,
            coalesce(track, CASE WHEN distance_m(lat0, lon0, latitude, longitude) > {MIN_MOVE_M}
                                 THEN course_deg(lat0, lon0, latitude, longitude) END)::FLOAT AS course
        FROM moves""")


def _coarse_level(con: duckdb.DuckDBPyConnection, options: ImportOptions) -> None:
    """Rows of the fine level: the first of each long time step, the fixed ones, and those after a turn.

    A turn is measured from the last row that was kept, so the rows of one time step are gone through in order,
    carrying the course of that row along.
    """
    con.execute(f"""
        CREATE TEMP TABLE coarse AS
        WITH candidates AS (
            SELECT row, flight, timestamp, course, {_step("timestamp", COARSE_STEP_S)} AS step,
                fixed OR step <> {_step("previous", COARSE_STEP_S)} AS wanted
            FROM fine
        ), walks AS (
            SELECT list_reduce(
                    list({{'row': row, 'course': course, 'wanted': wanted}} ORDER BY timestamp),
                    lambda state, next: CASE
                        WHEN next.wanted
                            OR abs((next.course - state.course + 540) % 360 - 180) > {options.turn_deg!r}
                        THEN {{'course': coalesce(next.course, state.course), 'rows': list_append(state.rows, next.row)}}
                        ELSE state END,
                    {{'course': NULL::FLOAT, 'rows': []::BIGINT[]}}
                ).rows AS rows
            FROM candidates GROUP BY flight, step
        ), chosen AS (
            SELECT unnest(rows) AS row FROM walks
        )
        SELECT row, coalesce(lead(clock) OVER (PARTITION BY flight ORDER BY timestamp) - clock, 0) AS dt_s
        FROM chosen JOIN fine USING (row)""")


def _step(column: str, seconds: int) -> str:
    """Number of the time step a moment falls into."""
    return f"(epoch_us({column}) // {seconds * 1_000_000})"
