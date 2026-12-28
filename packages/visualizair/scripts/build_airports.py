"""Build the bundled lists of airports and runways from OurAirports.

    .venv/bin/python scripts/build_airports.py airports.csv runways.csv

The files come from https://davidmegginson.github.io/ourairports-data/airports.csv and .../runways.csv (public domain). The
results replace airports.parquet and runways.parquet in src/visualizair/data and belong into the repository. Write the date
of the download into AIRPORTS.md beside them.
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb

from visualizair.airports import FILE, RUNWAYS
from visualizair.model import FT
from visualizair.sql import MACROS, literal

#: Kind in the source -> kind in the dataset. Closed airports are left out.
KINDS = {
    "large_airport": "large",
    "medium_airport": "medium",
    "small_airport": "small",
    "heliport": "heliport",
    "seaplane_base": "seaplane",
    "balloonport": "balloonport",
}
#: Beginnings of what the source calls a surface, in more than 600 ways -> one word for each. PEM is partly concrete and
#: partly asphalt, BIT bitumen, COP a composite. What is not here stays as it is, in small letters.
SURFACES = {
    "asphalt": ("asp", "bit", "pem", "tar", "mac"),
    "concrete": ("con", "cem", "beton"),
    "grass": ("gr", "turf", "sod"),
    "gravel": ("gvl", "grv", "gravel"),
    "earth": ("dirt", "earth", "soil", "clay", "lat", "sand", "san"),
    "water": ("wat",),
}


def build(source: Path, target: Path) -> int:
    """Writes the airports and returns their number."""
    con = _read(source)
    total, distinct = con.sql("SELECT count(*), count(DISTINCT airport) FROM airports").fetchall()[0]
    if total != distinct:
        raise SystemExit(f"{total - distinct} codes of airports are not unique")
    _write(con, "SELECT * EXCLUDE (ident) FROM airports ORDER BY airport", target)
    return total


def _read(source: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE source AS FROM read_csv({literal(str(source))}, all_varchar = true)")
    known = ", ".join(literal(kind) for kind in (*KINDS, "closed"))
    unknown = con.sql(
        f"SELECT DISTINCT type FROM source WHERE type IS NULL OR type NOT IN ({known})"
    ).fetchall()
    if unknown:
        raise SystemExit(f"Unknown kinds of airports: {unknown}. Decide what they are in KINDS.")
    kinds = " ".join(f"WHEN {literal(theirs)} THEN {literal(ours)}" for theirs, ours in KINDS.items())
    # A few codes are given twice, mostly because a former airport had one that ICAO has assigned again. The airport that
    # has it now keeps it, the others get a number behind it: a code must mean one place.
    con.execute(f"""
        CREATE TABLE airports AS
        SELECT code || CASE WHEN place > 1 THEN '-' || place ELSE '' END AS airport, * EXCLUDE (code, place)
        FROM (
            SELECT coalesce(icao_code, ident) AS code,
                row_number() OVER (PARTITION BY code ORDER BY icao_code IS NULL, ident <> code, ident) AS place,
                name, CASE type {kinds} END AS kind, municipality, iso_country AS country, iata_code AS iata,
                latitude_deg::DOUBLE AS latitude, longitude_deg::DOUBLE AS longitude,
                (elevation_ft::DOUBLE * {FT})::FLOAT AS elevation_m, ident
            FROM source WHERE type <> 'closed')""")
    return con


def build_runways(airports: Path, runways: Path, target: Path) -> tuple[int, int]:
    """Writes both directions of every usable runway. Returns their number and that of the runways that were left out.

    Left out are closed ones, those without coordinates of both ends, and those whose coordinates cannot be right: no
    length, far from their airport, or in another direction than their number says.
    """
    con = _read(airports)
    for macro in MACROS:
        con.execute(macro)
    con.execute(f"CREATE TABLE strips AS FROM read_csv({literal(str(runways))}, all_varchar = true)")
    surfaces = " ".join(
        f"WHEN {' OR '.join(f'starts_with(lower(surface), {literal(begin)})' for begin in begins)} THEN {literal(name)}"
        for name, begins in SURFACES.items()
    )
    sides = " UNION ALL ".join(
        f"""SELECT airport_ident, surface, length_ft, width_ft,
            {near}_ident AS runway, {far}_ident AS opposite, {near}_elevation_ft AS elevation_ft,
            {near}_latitude_deg::DOUBLE AS lat, {near}_longitude_deg::DOUBLE AS lon,
            {far}_latitude_deg::DOUBLE AS end_latitude, {far}_longitude_deg::DOUBLE AS end_longitude,
            coalesce({near}_displaced_threshold_ft::DOUBLE * {FT}, 0) AS displaced
        FROM strips WHERE closed = '0'"""
        for near, far in (("le", "he"), ("he", "le"))
    )
    # The coordinates are those of the ends of the runway. The threshold for landing can lie further in.
    con.execute(f"""
        CREATE TABLE sides AS
        SELECT airport, runway, opposite, airports.latitude AS airport_latitude, airports.longitude AS airport_longitude,
            lat, lon, end_latitude, end_longitude, course_deg(lat, lon, end_latitude, end_longitude) AS heading,
            distance_m(lat, lon, end_latitude, end_longitude) AS measured,
            CASE WHEN displaced BETWEEN 0 AND 0.6 * measured THEN displaced / measured ELSE 0 END AS share,
            nullif(length_ft::DOUBLE, 0) * {FT} AS length, nullif(width_ft::DOUBLE, 0) * {FT} AS width_m,
            CASE {surfaces} ELSE nullif(lower(surface), 'unk') END AS surface,
            coalesce(elevation_ft::DOUBLE * {FT}, airports.elevation_m) AS elevation_m,
            -- 7 and 07 are the same.
            try_cast(regexp_extract(runway, '^\\d+') AS INTEGER) AS number
        FROM ({sides}) JOIN airports ON ident = airport_ident
        WHERE measured > 0""")
    con.execute("""
        CREATE TABLE runways AS
        SELECT airport, runway, opposite, lat + share * (end_latitude - lat) AS latitude,
            lon + share * (end_longitude - lon) AS longitude, end_latitude, end_longitude, heading::FLOAT AS heading,
            coalesce(length, measured)::FLOAT AS length_m, width_m::FLOAT AS width_m, surface,
            elevation_m::FLOAT AS elevation_m
        FROM (
            SELECT * REPLACE (regexp_replace(runway, '^(\\d)(\\D|$)', '0\\1\\2') AS runway,
                regexp_replace(opposite, '^(\\d)(\\D|$)', '0\\1\\2') AS opposite)
            FROM sides
        )
        WHERE measured > 100 AND runway IS NOT NULL AND opposite IS NOT NULL AND abs(lon - end_longitude) < 1
            AND distance_m(lat, lon, airport_latitude, airport_longitude) < 15000
            -- The number is the magnetic course, which in some places is far from the true one, but not opposite to it.
            AND (number IS NULL OR abs((heading - number * 10 + 540) % 360 - 180) < 60)
        -- A runway that is there twice says nothing about which of the two is right.
        QUALIFY count(*) OVER (PARTITION BY airport, runway) = 1
        """)
    # Only in pairs.
    con.execute(
        "DELETE FROM runways r WHERE NOT EXISTS (FROM runways o WHERE o.airport = r.airport AND o.runway = r.opposite)"
    )
    total = con.sql("SELECT count(*) FROM runways").fetchall()[0][0]
    (usable,) = con.sql("SELECT count(*) FROM sides").fetchall()[0]
    _write(con, "SELECT * FROM runways ORDER BY airport, runway", target)
    return total, (usable - total) // 2


def _write(con: duckdb.DuckDBPyConnection, query: str, target: Path) -> None:
    con.execute("SET threads = 1")  # the same input gives the same file
    con.execute(
        f"COPY ({query}) TO {literal(str(target))} (FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 19)"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    airports_file, runways_file = map(Path, sys.argv[1:])
    print(f"{build(airports_file, FILE):,} airports, {FILE.stat().st_size / 1e6:.2f} MB in {FILE}")
    total, left_out = build_runways(airports_file, runways_file, RUNWAYS)
    print(f"{total:,} directions of runways, {RUNWAYS.stat().st_size / 1e6:.2f} MB in {RUNWAYS}")
    print(f"{left_out:,} runways left out, because their coordinates cannot be right or they are there twice")
