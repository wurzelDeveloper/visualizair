"""The half-hour files of adsb.lol, read into tables that the profile ``adsblol-heatmap`` describes.

A file is gzip and holds nothing but records of 16 bytes, little-endian: address, latitude, longitude, altitude, speed.
The time is cut into slices of 10 seconds (30 in 2023), and a slice has at most one position of an aircraft.

- An index stands before the first slice. It is not needed here.
- A marker begins a slice. It has a certain number as its address, the time in the places of latitude and longitude, and
  the length of the slice in that of the altitude.
- Callsign and squawk have records of their own, which count for the aircraft from then on.
- Everything else is a position.
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pyarrow as pa
from visualizair import DownloadError
from visualizair.sources.base import Area

_RECORD = np.dtype(
    [("address", "<u4"), ("latitude", "<i4"), ("longitude", "<i4"), ("altitude", "<i2"), ("speed", "<i2")]
)
#: The same bytes in a record with a callsign.
_CALLSIGN = np.dtype([("address", "<u4"), ("squawk", "<i4"), ("callsign", "S8")])
_MARKER = 0x0E7F7C9D
#: Set in the latitude of a record with a callsign. No latitude is so large.
_IS_CALLSIGN = 1 << 30
#: What tells aircraft apart: the address, and the bit that says that it is none of ICAO.
_IDENTITY = 0x01FFFFFF
_NOT_ICAO = 1 << 24
_ALTITUDE_FT = 25
_ON_GROUND, _UNKNOWN_ALTITUDE = -123, -124
#: How a position was received, by the upper 5 bits of the address, in the words that the traces of adsb.lol have for it.
KINDS = (
    "adsb_icao",
    "adsb_icao_nt",
    "adsr_icao",
    "tisb_icao",
    "adsc",
    "mlat",
    "other",
    "mode_s",
    "adsb_other",
    "adsr_other",
    "tisb_trackfile",
    "tisb_other",
    "mode_ac",
    "unknown",
)
#: Of ``KINDS``: sent by something that has no transponder. At airports, vehicles do that.
_NO_TRANSPONDER = 1
#: "Vehicle on the ground", in the categories of ADS-B. The files have no categories.
_VEHICLE = "C2"
HALF_HOUR_S = 1800
#: As in the reader of the traces: after such a hole in reception it may be another flight, so the callsign is not carried
#: on, and only so many positions before the first callsign get it as well.
_HOLE_MS = 600_000
_BACKFILL = 8
#: More than ten times as much as the busiest half hour. Broken or evil data must not fill the memory.
_MAX_BYTES = 1 << 29
#: Metres that an aircraft makes before the import interrupts its line. Within them, the import has to see what is outside
#: of the area, or it would draw a line from where an aircraft leaves to where it comes back.
_MARGIN_M = 60_000
_METRES_PER_DEGREE = 111_195

SCHEMA = pa.schema(
    [
        ("time", pa.timestamp("ms", tz="UTC")),
        ("icao24", pa.string()),
        ("callsign", pa.string()),
        ("squawk", pa.string()),
        ("latitude", pa.float64()),
        ("longitude", pa.float64()),
        ("altitude_ft", pa.int32()),
        ("groundspeed_kt", pa.float32()),
        ("onground", pa.bool_()),
        ("position_source", pa.string()),
        ("emitter_category", pa.string()),
    ]
)


class Damaged(ValueError):
    """Not a complete file."""


@dataclass
class HalfHour:
    """What one file holds."""

    table: pa.Table
    #: Of the whole world, whatever the area is.
    aircraft: int
    #: Seconds.
    step: float


@dataclass
class _Known:
    """The last callsign and squawk of each aircraft, for the next file."""

    identity: np.ndarray = field(default_factory=lambda: np.empty(0, np.uint32))
    time: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    callsign: np.ndarray = field(default_factory=lambda: np.empty(0, "S8"))
    squawk: np.ndarray = field(default_factory=lambda: np.empty(0, np.int32))


class Reader:
    """Reads files one after the other, in the order of time, because a callsign counts beyond the end of a file.

    Whoever wants vehicles to be known as such calls ``look`` for all files before the first ``read``.
    """

    def __init__(self, area: Area | None = None):
        self._area = area
        self._known = _Known()
        self._perhaps_vehicles: set[int] = set()
        self._no_vehicles: set[int] = set()

    def look(self, raw: bytes) -> None:
        """A vehicle has no transponder and is on the ground, in all files. In the traces of adsb.lol, which know the kind of
        some aircraft, those of which this is true were vehicles or had no kind."""
        records = np.frombuffer(unpack(raw), _RECORD)
        if not len(markers := np.flatnonzero(records["address"] == _MARKER)):
            raise _unknown_format()
        records = records[markers[0] :]
        records = records[(records["address"] != _MARKER) & (records["latitude"] < _IS_CALLSIGN)]
        like_one = (records["address"] >> 27 == _NO_TRANSPONDER) & (records["altitude"] == _ON_GROUND)
        identity = records["address"] & _IDENTITY
        self._perhaps_vehicles.update(np.unique(identity[like_one]).tolist())
        self._no_vehicles.update(np.unique(identity[~like_one]).tolist())

    def read(self, raw: bytes, start: int) -> HalfHour:
        """``start`` is when the half hour begins, in seconds since 1970."""
        data = unpack(raw)
        records = np.frombuffer(data, _RECORD)
        times, step = _times(records, start)
        used = np.flatnonzero((times >= 0) & (records["address"] != _MARKER))
        times, texts, records = times[used], np.frombuffer(data, _CALLSIGN)[used], records[used]
        is_text = records["latitude"] >= _IS_CALLSIGN
        identity = records["address"] & _IDENTITY
        callsign = np.where(is_text, _clean(texts["callsign"]), b"")
        squawk = np.where(is_text, records["latitude"] - _IS_CALLSIGN, 0).astype(np.int32)
        callsign, squawk = self._spread(identity, times, callsign, _possible(squawk))

        wanted = np.flatnonzero(~is_text & self._near(records))
        vehicles = np.array(sorted(self._perhaps_vehicles - self._no_vehicles), np.uint32)
        is_vehicle = np.isin(identity[wanted], vehicles)
        table = _table(records[wanted], times[wanted], callsign[wanted], squawk[wanted], is_vehicle)
        return HalfHour(table, len(np.unique(identity[~is_text])), step)

    def _near(self, records: np.ndarray) -> np.ndarray:
        """In the area or not far from it."""
        if (area := self._area) is None:
            return np.ones(len(records), bool)
        margin = _MARGIN_M / _METRES_PER_DEGREE
        latitude, longitude = records["latitude"] / 1e6, records["longitude"] / 1e6
        south, north = area.south - margin, area.north + margin
        near = (latitude >= south) & (latitude <= north)
        beside = margin / np.cos(np.radians(min(89.0, max(abs(south), abs(north)))))
        width = (area.east - area.west) % 360 or (360 if area.east != area.west else 0)
        return near & ((longitude - area.west + beside) % 360 <= width + 2 * beside)

    def _spread(
        self, identity: np.ndarray, times: np.ndarray, callsign: np.ndarray, squawk: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        """Give each record the callsign and squawk that its aircraft had then, and remember the last ones."""
        known = self._known
        identity = np.concatenate([known.identity, identity])
        times = np.concatenate([known.time, times])
        order = np.argsort(identity, kind="stable")  # within an aircraft, the order of time stays
        identity, times = identity[order], times[order]
        begins = np.ones(len(identity), bool)
        begins[1:] = identity[1:] != identity[:-1]
        ends = np.append(begins[1:], True)[: len(begins)]
        holes = np.zeros(len(identity), bool)
        holes[1:] = times[1:] - times[:-1] > _HOLE_MS
        begins |= holes
        values = [
            _filled(np.concatenate([before, now])[order], begins)
            for before, now in ((known.callsign, callsign), (known.squawk, squawk))
        ]
        self._known = _Known(identity[ends], times[ends], values[0][ends], values[1][ends])
        back = np.empty(len(order), np.int64)
        back[order] = np.arange(len(order))
        own = back[len(known.identity) :]
        return values[0][own], values[1][own]


def unpack(raw: bytes) -> bytes:
    unpacker = zlib.decompressobj(wbits=31)
    try:
        data = unpacker.decompress(raw, _MAX_BYTES)
    except zlib.error as error:
        raise Damaged(str(error)) from None
    if unpacker.unconsumed_tail or not unpacker.eof:
        raise Damaged("it does not end where it should")
    return data[: len(data) // _RECORD.itemsize * _RECORD.itemsize]


def _times(records: np.ndarray, start: int) -> tuple[np.ndarray, float]:
    """The time of each record in ms since 1970, -1 before the first slice, and the length of the slices in s."""
    markers = np.flatnonzero(records["address"] == _MARKER)
    if not len(markers):
        raise _unknown_format()
    high = records["latitude"][markers].view(np.uint32).astype(np.int64)
    low = records["longitude"][markers].view(np.uint32).astype(np.int64)
    moments = high << 32 | low
    steps = records["altitude"][markers]
    begin, end = start * 1000, (start + HALF_HOUR_S) * 1000
    if moments.min() < begin or moments.max() >= end or np.any(np.diff(moments) < 0) or steps.min() <= 0:
        raise _unknown_format()
    slices = np.searchsorted(markers, np.arange(len(records)), side="right") - 1
    return np.where(slices < 0, -1, moments[slices]), float(np.median(steps)) / 1000


def _unknown_format() -> DownloadError:
    return DownloadError(
        "The half-hour files of adsb.lol are not built as this version expects. Update visualizair-downloads, or take the"
        " whole day (adsblol-day)."
    )


def _clean(callsigns: np.ndarray) -> np.ndarray:
    """Without the signs around it that stand for nothing. "@" is what could not be decoded."""
    found, numbers = np.unique(callsigns, return_inverse=True)
    texts = [re.sub(rb"[^ -~]", b"", text).strip(b" @") for text in found.tolist()]
    return np.array(texts, "S8")[numbers]


def _possible(squawk: np.ndarray) -> np.ndarray:
    """0, which stands for unknown, in the place of numbers that are no squawk: it has four digits from 0 to 7."""
    digits = np.stack([squawk // 10**place % 10 for place in range(4)])
    return np.where((squawk < 10_000) & (digits <= 7).all(axis=0), squawk, 0)


def _filled(values: np.ndarray, begins: np.ndarray) -> np.ndarray:
    """Each empty value gets the one before it, but not across the places where something new ``begins``. The few places
    between a beginning and the first value after it get that one."""
    if not len(values):
        return values
    numbers = np.arange(len(values))
    given = values != np.zeros(1, values.dtype)[0]
    first = np.maximum.accumulate(np.where(begins, numbers, 0))
    before = np.maximum.accumulate(np.where(given, numbers, -1))
    after = np.minimum.accumulate(np.where(given, numbers, len(values))[::-1])[::-1]
    last = np.append(np.flatnonzero(begins)[1:], len(values))[np.cumsum(begins) - 1]
    source = np.where(
        before >= first, before, np.where((after < last) & (after - first <= _BACKFILL), after, -1)
    )
    return np.where(source >= 0, values[source], np.zeros(1, values.dtype)[0])


def _table(
    records: np.ndarray, times: np.ndarray, callsign: np.ndarray, squawk: np.ndarray, is_vehicle: np.ndarray
) -> pa.Table:
    """Sorted by aircraft, which makes the file smaller."""
    order = np.argsort(records["address"] & _IDENTITY, kind="stable")
    records, times, callsign, squawk = records[order], times[order], callsign[order], squawk[order]
    altitude, speed = records["altitude"], records["speed"]
    columns = {
        "time": pa.array(times).cast(SCHEMA.field("time").type),
        "icao24": _named(records["address"] & _IDENTITY, _address),
        "callsign": _named(callsign, lambda text: text.decode("ascii") or None),
        "squawk": _named(squawk, lambda number: f"{number:04d}" if number else None),
        "latitude": pa.array(records["latitude"] / 1e6),
        "longitude": pa.array(records["longitude"] / 1e6),
        "altitude_ft": pa.array(altitude.astype(np.int32) * _ALTITUDE_FT, mask=altitude <= _ON_GROUND),
        "groundspeed_kt": pa.array(speed.astype(np.float32) / 10, mask=speed < 0),
        "onground": pa.array(altitude == _ON_GROUND),
        "position_source": _named(records["address"] >> 27, lambda kind: KINDS[min(kind, len(KINDS) - 1)]),
        "emitter_category": _named(is_vehicle[order], lambda yes: _VEHICLE if yes else None),
    }
    return pa.table([columns[name] for name in SCHEMA.names], schema=SCHEMA)


def _named(values: np.ndarray, name) -> pa.Array:
    """A text for each value. There are far fewer different ones than rows."""
    found, numbers = np.unique(values, return_inverse=True)
    texts: Sequence[str | None] = [name(value) for value in found.tolist()]
    return pa.array(texts, pa.string()).take(pa.array(numbers))


def _address(identity: int) -> str:
    return f"{'~' if identity & _NOT_ICAO else ''}{identity & 0xFFFFFF:06x}"
