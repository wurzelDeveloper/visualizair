"""Third step, per batch: cut each track into flights.

Creates ``flown`` (plausible rows with step length, reason for a cut and ``sequence``, the number of the flight within
the track), ``seats`` (the sequence of the implausible rows) and ``numbers`` (one flight number per track and sequence).
Only plausible rows decide.
"""

from __future__ import annotations

from collections.abc import Sequence

import duckdb

from ..sources.base import ImportOptions
from ..sql import drop_tables
from .stops import cut_at_stops

#: Rows slower than this are taxiing or waiting and say nothing about how fast an aircraft normally flies.
MOVING_MS = 20.0


def split_flights(
    con: duckdb.DuckDBPyConnection, options: ImportOptions, first_number: int, settled: Sequence[int] = ()
) -> int:
    """Number the flights from ``first_number`` on and return the next free number.

    A track is cut, in this order, where the flight key of the source changes; where the source reports a boundary;
    after a gap longer than ``gap_s`` across which the aircraft was slow; after any gap longer than ``max_gap_s``; and
    where it stopped on the ground for ``stop_s`` or longer, but only in stretches without a flight key.
    Two rows with the same flight key stay together unless the longest gap lies between them. In the input groups
    ``settled`` they always do.
    """
    _steps(con)
    _typical_speeds(con, options.gap_s)
    slow = (
        "true"
        if options.slow_factor >= 1
        # Without a typical speed the aircraft never moved around the gap, which is as good a place to cut as any.
        else f"coalesce(distance / dt_s < {options.slow_factor!r} * typical_ms, true)"
    )
    con.execute(f"""
        CREATE TEMP TABLE flown AS
        WITH gaps AS (
            SELECT steps.*, CASE
                    WHEN dt_s IS NULL THEN 'start'
                    WHEN dt_s > {options.max_gap_s!r} THEN 'max_gap'
                    WHEN source_break THEN 'source_break'
                    WHEN dt_s > {options.gap_s!r} AND {slow} THEN 'gap'
                END AS gap_rule
            FROM steps LEFT JOIN typical USING (row)
        ), {_rules(con, settled)}
        SELECT * EXCLUDE (gap_rule),
            sum((rule IS NOT NULL)::INTEGER) OVER (PARTITION BY track_key ORDER BY timestamp) AS sequence
        FROM rules""")
    cut_at_stops(con, options, settled)
    _seat_implausible_rows(con, options.gap_s)
    con.execute(f"""
        CREATE TEMP TABLE numbers AS
        SELECT track_key, sequence, {first_number} - 1 + row_number() OVER (ORDER BY track_key, sequence) AS flight
        FROM (SELECT track_key, sequence FROM flown UNION SELECT track_key, sequence FROM seats)""")
    drop_tables(con, ("steps", "typical"))
    return first_number + con.execute("SELECT count(*) FROM numbers").fetchall()[0][0]


def _steps(con: duckdb.DuckDBPyConnection) -> None:
    """Plausible rows with time and distance since the previous one, and the flight the source assigns.

    A flight key on the row wins over the flight table. If source flights overlap in time, the later start wins.
    """
    con.execute("""
        CREATE TEMP TABLE steps AS
        WITH keyed AS (
            SELECT kept.*, CASE WHEN kept.timestamp <= f."end" THEN f.number END AS source_row,
                coalesce(kept.source_flight, CASE WHEN kept.timestamp <= f."end" THEN f.source_flight END) AS flight_key
            FROM kept ASOF LEFT JOIN source_flights f
                ON kept.track_key = f.track_key AND kept.timestamp >= f.start
        )
        SELECT row, track_key, timestamp, latitude, longitude, groundspeed_ms, track, on_ground,
            input_group, source_row, flight_key,
            (epoch_us(timestamp) - epoch_us(lag(timestamp) OVER so_far)) / 1e6 AS dt_s,
            distance_m(lag(latitude) OVER so_far, lag(longitude) OVER so_far, latitude, longitude) AS distance,
            abs(longitude - lag(longitude) OVER so_far) > 180 AS crosses_180,
            coalesce(breaks > lag(breaks) OVER so_far, false) AS source_break,
            coalesce(crops > lag(crops) OVER so_far, false) AS cropped
        FROM keyed ANTI JOIN marked USING (row)
        WINDOW so_far AS (PARTITION BY track_key ORDER BY timestamp)""")


def _typical_speeds(con: duckdb.DuckDBPyConnection, gap_s: float) -> None:
    """For each row after a long gap, the typical ground speed around it: the median over the rows in motion.

    Only the rows from the gap before to the gap after count. A median over the whole track would make the flights of
    a day depend on what else is imported. The speed is taken from the reported ground speed, or from the positions where
    none is reported and the step is short. The median ignores single absurd values, and leaving out slow rows keeps
    hours on the apron from pulling it to zero.
    """
    con.execute(f"""
        CREATE TEMP TABLE typical AS
        WITH stretches AS (  -- the gap before a stretch has the same number
            SELECT row, track_key, dt_s, on_ground,
                coalesce(groundspeed_ms, CASE WHEN dt_s BETWEEN 0.5 AND 60 THEN distance / dt_s END)::FLOAT AS speed,
                sum(coalesce(dt_s > {gap_s!r}, false)::INTEGER) OVER (PARTITION BY track_key ORDER BY timestamp) AS number
            FROM steps
        ), moving AS (
            SELECT track_key, number, speed FROM stretches WHERE on_ground IS NOT TRUE AND speed > {MOVING_MS}
        ), around AS (
            SELECT track_key, number, speed FROM moving
            UNION ALL
            SELECT track_key, number + 1, speed FROM moving
        )
        SELECT gaps.row, median(speed) AS typical_ms
        FROM (SELECT row, track_key, number FROM stretches WHERE dt_s > {gap_s!r}) gaps
        JOIN around USING (track_key, number) GROUP BY gaps.row""")


def _seat_implausible_rows(con: duckdb.DuckDBPyConnection, gap_s: float) -> None:
    """Give each implausible row to the flight that is nearest in time.

    Rows further than ``gap_s`` from any plausible row become flights of their own, with a negative sequence.
    """
    con.execute(f"""
        CREATE TEMP TABLE seats AS
        WITH lost AS (
            SELECT row, track_key, timestamp FROM kept SEMI JOIN marked USING (row)
        ), anchors AS (
            SELECT track_key, timestamp, sequence FROM flown SEMI JOIN lost USING (track_key)
        ), nearest AS (
            SELECT lost.*, CASE
                    WHEN epoch(lost.timestamp - before.timestamp)
                        <= least({gap_s!r}, epoch(after.timestamp - lost.timestamp)) THEN before.sequence
                    WHEN epoch(after.timestamp - lost.timestamp) <= {gap_s!r} THEN after.sequence
                END AS sequence
            FROM lost
            ASOF LEFT JOIN anchors before ON lost.track_key = before.track_key AND lost.timestamp >= before.timestamp
            ASOF LEFT JOIN anchors after ON lost.track_key = after.track_key AND lost.timestamp <= after.timestamp
        ), strays AS (
            SELECT row, track_key, timestamp,
                coalesce(epoch(timestamp - lag(timestamp) OVER track) > {gap_s!r}, true) AS is_new
            FROM nearest WHERE sequence IS NULL WINDOW track AS (PARTITION BY track_key ORDER BY timestamp)
        )
        SELECT row, track_key, sequence FROM nearest WHERE sequence IS NOT NULL
        UNION ALL
        SELECT row, track_key, -sum(is_new::INTEGER) OVER (PARTITION BY track_key ORDER BY timestamp) FROM strays""")


def _rules(con: duckdb.DuckDBPyConnection, settled: Sequence[int]) -> str:
    """CTEs that end with ``rules``: the final reason for a cut before each row, or null.

    With flight keys, rows that have none first take the key that is nearest in time within the same uninterrupted
    stretch; this keeps the seconds before and after a source flight with it. Stretches without any key are cut by the
    gap rules alone.
    """
    if not con.execute("SELECT count(flight_key) FROM steps").fetchall()[0][0]:
        return "rules AS (SELECT *, gap_rule AS rule FROM gaps)"
    always = f"input_group IN ({', '.join(map(str, settled))})" if settled else "false"
    return f"""stretches AS (
            SELECT *, sum((gap_rule IS NOT NULL)::INTEGER) OVER (PARTITION BY track_key ORDER BY timestamp) AS stretch
            FROM gaps
        ), neighbours AS (
            SELECT *,
                last_value(flight_key IGNORE NULLS) OVER before AS key_before,
                last_value(CASE WHEN flight_key IS NOT NULL THEN timestamp END IGNORE NULLS) OVER before AS time_before,
                first_value(flight_key IGNORE NULLS) OVER after AS key_after,
                first_value(CASE WHEN flight_key IS NOT NULL THEN timestamp END IGNORE NULLS) OVER after AS time_after
            FROM stretches
            WINDOW before AS (PARTITION BY track_key, stretch ORDER BY timestamp
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
                   after AS (PARTITION BY track_key, stretch ORDER BY timestamp
                             ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING)
        ), filled AS (
            SELECT * EXCLUDE (stretch, flight_key, key_before, key_after, time_before, time_after),
                CASE WHEN key_after IS NULL OR timestamp - time_before <= time_after - timestamp
                     THEN key_before ELSE key_after END AS flight_key
            FROM neighbours
        ), compared AS (
            SELECT *, lag(flight_key) OVER (PARTITION BY track_key ORDER BY timestamp) AS previous_key FROM filled
        ), rules AS (
            SELECT * EXCLUDE (previous_key), CASE
                    WHEN flight_key <> previous_key THEN 'source_flight'
                    WHEN flight_key = previous_key AND (gap_rule <> 'max_gap' OR {always}) THEN NULL
                    ELSE gap_rule
                END AS rule
            FROM compared
        )"""
