"""The common point model that every trajectory reader delivers. SI units, unit in the column name."""

from __future__ import annotations

import pyarrow as pa

#: One row per reported position. The first four columns are required and never null.
POINT_SCHEMA = pa.schema(
    [
        # Identity of the moving object: the ICAO address when known, otherwise a key column chosen by the user.
        pa.field("track_key", pa.string(), nullable=False),
        # When the position was received, not when a table row was written.
        pa.field("timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("latitude", pa.float64(), nullable=False),
        pa.field("longitude", pa.float64(), nullable=False),
        # Age of the position when its row was written; null if the source does not say.
        pa.field("position_age_s", pa.float32()),
        pa.field("icao24", pa.string()),  # lower case hex; "~" prefix for non-ICAO addresses
        pa.field("callsign", pa.string()),  # trimmed; never empty
        pa.field("altitude_m", pa.float32()),  # barometric, 1013.25 hPa
        pa.field("geoaltitude_m", pa.float32()),
        pa.field("groundspeed_ms", pa.float32()),
        pa.field("vertical_rate_ms", pa.float32()),
        pa.field("track", pa.float32()),  # degrees true; null when only a heading is known
        pa.field("on_ground", pa.bool_()),
        pa.field("squawk", pa.string()),
        pa.field("source_flight", pa.string()),  # flight key given by the source
        # The source reports a flight boundary between the previous row of this track_key and this one.
        pa.field("source_break", pa.bool_()),
        # The reader removed rows (area filter) between the previous row of this track_key and this one.
        pa.field("removed_before", pa.bool_()),
    ]
)
REQUIRED = ("track_key", "timestamp", "latitude", "longitude")

#: Optional table with one row per track_key.
AIRCRAFT_SCHEMA = pa.schema(
    [
        pa.field("track_key", pa.string(), nullable=False),
        pa.field("registration", pa.string()),
        pa.field("typecode", pa.string()),
        pa.field("emitter_category", pa.string()),  # ADS-B category such as "A3"; "C1".."C5" are not aircraft
    ]
)

#: Optional table with the flights the source itself knows. Times are inclusive.
SOURCE_FLIGHT_SCHEMA = pa.schema(
    [
        pa.field("track_key", pa.string(), nullable=False),
        pa.field("start", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("end", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("source_flight", pa.string(), nullable=False),
        pa.field("callsign", pa.string()),
        pa.field("origin", pa.string()),
        pa.field("destination", pa.string()),
    ]
)

FT = 0.3048
KT = 1852 / 3600
FT_MIN = FT / 60

#: Factor from a unit to SI, per kind of quantity.
UNITS: dict[str, dict[str, float]] = {
    "length": {"m": 1.0, "ft": FT, "km": 1000.0},
    "speed": {"m/s": 1.0, "kt": KT, "km/h": 1 / 3.6, "ft/min": FT_MIN},
}
