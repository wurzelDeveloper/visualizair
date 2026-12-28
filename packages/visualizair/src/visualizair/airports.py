"""The bundled lists of airports and runways: OurAirports, public domain. Source and date are in ``data/AIRPORTS.md``."""

from __future__ import annotations

from pathlib import Path

from .sql import ident, literal

FILE = Path(__file__).parent / "data" / "airports.parquet"
RUNWAYS = FILE.with_name("runways.parquet")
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
#: The columns of the view ``runways``: one row for each of the two directions.
RUNWAY_COLUMNS = {
    "airport": "VARCHAR",  # as in ``airports``
    "runway": "VARCHAR",  # 07L; unique at its airport
    "opposite": "VARCHAR",  # 25R
    "latitude": "DOUBLE",  # of the threshold for landing, which can lie behind the beginning of the runway
    "longitude": "DOUBLE",
    "end_latitude": "DOUBLE",  # of the far end of the runway
    "end_longitude": "DOUBLE",
    "heading": "FLOAT",  # true, calculated from the ends
    "length_m": "FLOAT",
    "width_m": "FLOAT",
    "surface": "VARCHAR",  # asphalt, concrete, grass, gravel, earth, water, or as the source says
    "elevation_m": "FLOAT",  # of the threshold, or of the airport
}


def views() -> list[str]:
    """SQL for the views. It names the columns and types, so that DuckDB opens no file before a query needs it."""
    return [_view("airports", FILE, COLUMNS), _view("runways", RUNWAYS, RUNWAY_COLUMNS)]


def _view(view: str, file: Path, known: dict[str, str]) -> str:
    fields = ", ".join(
        f"{literal(name)}: {{name: {literal(name)}, type: {literal(kind)}, default_value: NULL}}"
        for name, kind in known.items()
    )
    columns = ", ".join(map(ident, known))
    return f"CREATE VIEW {view} AS SELECT {columns} FROM read_parquet({literal(str(file))}, schema = MAP {{{fields}}})"
