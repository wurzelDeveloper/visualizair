"""Build the bundled list of airports from OurAirports.

    .venv/bin/python scripts/build_airports.py airports.csv

The file comes from https://davidmegginson.github.io/ourairports-data/airports.csv (public domain). The result replaces
src/visualizair/data/airports.parquet and belongs into the repository. Write the date of the download into AIRPORTS.md
beside it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb

from visualizair.airports import FILE
from visualizair.model import FT
from visualizair.sql import literal

#: Kind in the source -> kind in the dataset. Closed airports are left out.
KINDS = {
    "large_airport": "large",
    "medium_airport": "medium",
    "small_airport": "small",
    "heliport": "heliport",
    "seaplane_base": "seaplane",
    "balloonport": "balloonport",
}


def build(source: Path, target: Path) -> int:
    """Writes the file and returns the number of airports."""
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
                (elevation_ft::DOUBLE * {FT})::FLOAT AS elevation_m
            FROM source WHERE type <> 'closed')""")
    total, distinct = con.sql("SELECT count(*), count(DISTINCT airport) FROM airports").fetchall()[0]
    if total != distinct:
        raise SystemExit(f"{total - distinct} codes of airports are not unique")
    con.execute("SET threads = 1")  # the same input gives the same file
    con.execute(
        f"COPY (FROM airports ORDER BY airport) TO {literal(str(target))} (FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 19)"
    )
    return total


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(f"{build(Path(sys.argv[1]), FILE):,} airports, {FILE.stat().st_size / 1e6:.2f} MB in {FILE}")
