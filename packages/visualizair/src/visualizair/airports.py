"""The bundled list of airports: OurAirports, public domain. Source and date are in ``data/AIRPORTS.md``."""

from __future__ import annotations

from pathlib import Path

from .sql import ident, literal

FILE = Path(__file__).parent / "data" / "airports.parquet"
#: The columns of the view ``airports`` in every ``Dataset``.
COLUMNS = {
    "airport": "VARCHAR",  # ICAO code, or the one that OurAirports uses instead; unique
    "name": "VARCHAR",
    "kind": "VARCHAR",  # large, medium, small, heliport, seaplane, balloonport
    "municipality": "VARCHAR",
    "country": "VARCHAR",  # two letters, ISO 3166
    "iata": "VARCHAR",
    "latitude": "DOUBLE",
    "longitude": "DOUBLE",
    "elevation_m": "FLOAT",
}


def view() -> str:
    """SQL for the view. It names the columns and types, so that DuckDB does not open the file before a query needs it."""
    fields = ", ".join(
        f"{literal(name)}: {{name: {literal(name)}, type: {literal(kind)}, default_value: NULL}}"
        for name, kind in COLUMNS.items()
    )
    columns = ", ".join(map(ident, COLUMNS))
    return f"CREATE VIEW airports AS SELECT {columns} FROM read_parquet({literal(str(FILE))}, schema = MAP {{{fields}}})"
