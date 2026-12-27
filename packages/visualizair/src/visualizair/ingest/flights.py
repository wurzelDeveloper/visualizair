"""One row per flight: gathered per batch, completed when all batches are done."""

from __future__ import annotations

from collections.abc import Sequence

import duckdb
import pyarrow as pa

from ..model import AIRCRAFT_SCHEMA, SOURCE_FLIGHT_SCHEMA
from ..sources.base import ImportOptions
from .stage import Extra

#: ADS-B categories and type codes of things that are not aircraft. "C0" only means "no information".
VEHICLE_CATEGORIES = ("C1", "C2", "C3", "C4", "C5")
VEHICLE_TYPECODES = ("TWR", "GND", "SERV")
CLIMBED_M = 150.0


def register_source_tables(
    con: duckdb.DuckDBPyConnection, aircraft: Sequence[pa.Table], flights: Sequence[pa.Table]
) -> None:
    """Create ``aircraft`` (one row per track) and ``source_flights`` (numbered, one row per track and start)."""
    con.register("aircraft_input", pa.concat_tables([AIRCRAFT_SCHEMA.empty_table(), *aircraft]))
    con.execute("""
        CREATE TEMP TABLE aircraft AS
        SELECT track_key, max(registration) AS registration, max(typecode) AS typecode,
            max(emitter_category) AS emitter_category
        FROM aircraft_input GROUP BY track_key""")
    con.register("flights_input", pa.concat_tables([SOURCE_FLIGHT_SCHEMA.empty_table(), *flights]))
    con.execute("""
        CREATE TEMP TABLE source_flights AS
        SELECT row_number() OVER () AS number, * FROM (
            SELECT DISTINCT ON (track_key, start) * FROM flights_input
            WHERE "end" >= start ORDER BY track_key, start, "end" DESC, source_flight)""")
    con.unregister("aircraft_input")
    con.unregister("flights_input")


def collect_flights(con: duckdb.DuckDBPyConnection, extras: Sequence[Extra]) -> None:
    """Append the flights of the current batch to ``flight_facts``.

    For every extra column it notes the value and whether all rows of the flight have it (null counts as a value).
    """
    ends = ", ".join(
        f"any_value({column}) FILTER (WHERE is_{end}) AS {end}_{column}"
        for end in ("first", "last")
        for column in (
            "latitude",
            "longitude",
            "altitude_m",
            "groundspeed_ms",
            "vertical_rate_ms",
            "track",
            "on_ground",
            "input_group",
        )
    )
    extra_facts = "".join(
        f", any_value({e.column}) FILTER (decides) AS {e.column},"
        f" min(hash({e.column})) FILTER (decides) = max(hash({e.column})) FILTER (decides) AS {e.column}_constant"
        for e in extras
    )
    query = f"""
        WITH callsigns AS (
            SELECT flight, count(*) AS callsigns, arg_max(callsign, {{'n': n, 'first': -started}}) AS callsign
            FROM (SELECT flight, callsign, count(*) AS n, min(epoch_us(timestamp)) AS started
                  FROM points WHERE callsign IS NOT NULL AND decides GROUP BY ALL)
            GROUP BY flight
        ), facts AS (
            SELECT flight, any_value(track_key) AS track_key, min(icao24) AS icao24,
                min(timestamp) FILTER (decides) AS start, max(timestamp) FILTER (decides) AS "end",
                count(*) AS n_points_raw,
                count(*) FILTER (WHERE level >= 1) AS n_points_5s,
                count(*) FILTER (WHERE level = 2) AS n_points_30s,
                -- A flight across the 180th meridian gets west > east, like an area.
                CASE WHEN bool_or(crosses_180) THEN min(longitude) FILTER (WHERE plausible AND longitude >= 0)
                     ELSE min(longitude) FILTER (WHERE plausible) END AS west,
                min(latitude) FILTER (WHERE plausible) AS south,
                CASE WHEN bool_or(crosses_180) THEN max(longitude) FILTER (WHERE plausible AND longitude < 0)
                     ELSE max(longitude) FILTER (WHERE plausible) END AS east,
                max(latitude) FILTER (WHERE plausible) AS north,
                min(altitude_m) FILTER (WHERE plausible) AS altitude_min_m,
                max(altitude_m) FILTER (WHERE plausible) AS altitude_max_m,
                coalesce(sum(distance), 0) / 1000 AS distance_km,
                bool_or(airborne) FILTER (decides)
                    -- Without an on-ground flag, slow aircraft such as balloons are recognised by climbing.
                    OR (count(on_ground) = 0 AND altitude_max_m - altitude_min_m > {CLIMBED_M}) AS airborne,
                any_value(rule) AS split_by, min(flight_key) AS source_flight, min(source_row) AS source_row,
                {ends}{extra_facts}
            FROM (SELECT * REPLACE (CASE WHEN altitude_plausible THEN altitude_m END AS altitude_m) FROM points)
            GROUP BY flight
        )
        SELECT * FROM facts LEFT JOIN callsigns USING (flight)"""
    exists = con.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'flight_facts'").fetchall()[
        0
    ][0]
    con.execute(
        f"INSERT INTO flight_facts {query}" if exists else f"CREATE TEMP TABLE flight_facts AS {query}"
    )


def constant_extras(con: duckdb.DuckDBPyConnection, extras: Sequence[Extra]) -> list[Extra]:
    """The extra columns that have one value per flight throughout: they describe flights, not points."""
    if not extras:
        return []
    checks = ", ".join(f"bool_and({e.column}_constant)" for e in extras)
    constant = con.execute(f"SELECT {checks} FROM flight_facts").fetchall()[0]
    return [extra for extra, is_constant in zip(extras, constant, strict=True) if is_constant]


def finish_flights(
    con: duckdb.DuckDBPyConnection, options: ImportOptions, reasons: tuple[str, str], extras: Sequence[Extra]
) -> dict[str, int]:
    """Create ``flights`` with the final numbers and columns; return how many flights and rows were left out.

    ``reasons`` are the SQL expressions for how a flight starts and ends.
    """
    con.execute(f"""
        CREATE TEMP TABLE labelled AS
        SELECT f.*, a.registration, a.typecode, s.origin, s.destination, s.callsign AS source_callsign,
            CASE WHEN a.emitter_category IN {VEHICLE_CATEGORIES} OR a.typecode IN {VEHICLE_TYPECODES} THEN 'vehicle'
                 WHEN f.airborne THEN 'flight' ELSE 'ground' END AS kind
        FROM flight_facts f LEFT JOIN aircraft a USING (track_key)
        LEFT JOIN source_flights s ON f.source_row = s.number""")
    left_out = []
    if not options.include_vehicles:
        left_out.append("vehicle")
    if not options.include_never_airborne:
        left_out.append("ground")
    counts = {}
    for kind in left_out:
        n, rows = con.execute(
            "SELECT count(*), coalesce(sum(n_points_raw), 0)::BIGINT FROM labelled WHERE kind = $kind",
            {"kind": kind},
        ).fetchall()[0]
        counts |= {f"{kind}_flights": n, f"{kind}_rows": rows}
        con.execute("DELETE FROM labelled WHERE kind = $kind", {"kind": kind})
    con.execute(f"""
        CREATE TEMP TABLE flights AS
        WITH days AS (SELECT *, date_diff('day', DATE '2000-01-01', start::DATE) AS day FROM labelled)
        SELECT flight,
            day::BIGINT * 1000000 + row_number() OVER (PARTITION BY day ORDER BY start, track_key) AS flight_id,
            track_key, icao24, coalesce(callsign, source_callsign) AS callsign,
            coalesce(callsigns, 0)::INTEGER AS callsigns, registration, typecode,
            start, "end", ((epoch_us("end") - epoch_us(start)) / 1e6)::FLOAT AS duration_s,
            n_points_raw, n_points_5s, n_points_30s,
            west::FLOAT AS west, south::FLOAT AS south, east::FLOAT AS east, north::FLOAT AS north,
            altitude_min_m, altitude_max_m, distance_km::FLOAT AS distance_km,
            kind, {reasons[0]} AS start_reason, {reasons[1]} AS end_reason,
            origin, destination, source_flight, coalesce(split_by, 'start') AS split_by
            {"".join(f", {e.column}" for e in extras)}
        FROM days""")
    con.execute("DROP TABLE labelled")
    return counts
