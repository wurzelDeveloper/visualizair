"""All flights of the example day, and the file that a receiver network would have written about them."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from random import Random

import pyarrow as pa
import pyarrow.parquet as pq

from .aircraft import Registry
from .airliners import Airliners
from .flights import Flight
from .places import Airport, load_airports
from .private import PrivateFlights
from .reception import COLUMNS, Receivers

#: A Friday in summer.
DATE = dt.datetime(2026, 6, 26, tzinfo=dt.UTC)
SEED = "visualizair example day"

_KINDS = {
    "timestamp": pa.timestamp("us", tz="UTC"),
    "flight_start": pa.timestamp("us", tz="UTC"),
    "flight_end": pa.timestamp("us", tz="UTC"),
    "latitude": pa.float64(),
    "longitude": pa.float64(),
    "altitude": pa.float32(),
    "geoaltitude": pa.float32(),
    "groundspeed": pa.float32(),
    "vertical_rate": pa.float32(),
    "track": pa.float32(),
    "on_ground": pa.bool_(),
}


def make_flights(airports: dict[str, Airport], seed: str = SEED) -> list[Flight]:
    registry = Registry(Random(f"{seed}/names"))
    makers = (Airliners(airports, registry, seed), PrivateFlights(airports, registry, seed))
    return [flight for maker in makers for flight in maker.flights()]


def write_day(file: Path, seed: str = SEED) -> tuple[list[Flight], Receivers]:
    """Write the recording. Returns the flights and the receivers, which know the truth about it."""
    airports = load_airports()
    flights = make_flights(airports, seed)
    receivers = Receivers(seed)
    for flight in flights:
        receivers.hear(flight, _ground(flight, airports))
    midnight = int(DATE.timestamp()) * 1_000_000
    columns = {}
    for name in COLUMNS:
        values = receivers.rows.pop(name)
        if name in ("timestamp", "flight_start", "flight_end"):
            values = [value + midnight for value in values]
        columns[name] = pa.array(values, _KINDS.get(name, pa.string()))
    pq.write_table(pa.table(columns), file)
    return flights, receivers


def _ground(flight: Flight, airports: dict[str, Airport]) -> float:
    """The elevation below a flight, roughly: that of its airport."""
    places = [event.airport for event in flight.events] or [flight.origin, flight.destination]
    return next((airports[place].elevation for place in places if place in airports), 0.0)
