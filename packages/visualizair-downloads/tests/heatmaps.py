"""Archives of adsb.lol with invented half hours. The bytes are made here from the description of the format."""

from __future__ import annotations

import datetime as dt
import gzip
import io
import random
import struct
import tarfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

MARKER = 0x0E7F7C9D
HALF_HOUR_S = 1800


def seconds(day: str, time: str = "00:00") -> int:
    return int(dt.datetime.fromisoformat(f"{day}T{time}+00:00").timestamp())


def position(address: int, lat: float, lon: float, altitude=30_000, knots: float | None = 420, kind: int = 0):
    """``altitude`` in feet, "ground" or None."""
    height = (
        {"ground": -123, None: -124}.get(altitude) if isinstance(altitude, str | None) else altitude // 25
    )
    speed = -1 if knots is None else round(knots * 10)
    return struct.pack("<Iiihh", address | kind << 27, round(lat * 1e6), round(lon * 1e6), height, speed)


def callsign(address: int, text: str, squawk: int = 1000, kind: int = 0) -> bytes:
    return struct.pack("<Ii8s", address | kind << 27, (1 << 30) + squawk, text.encode().ljust(8))


def half_hour(start: int, records: Iterable[tuple[float, bytes]], step: int = 10) -> bytes:
    """``records`` are pairs of a second since 1970 and the bytes of ``position`` or ``callsign``."""
    slices = defaultdict(list)
    for moment, record in records:
        slices[int(moment - start) // step].append(record)
    count = HALF_HOUR_S // step
    index, body = [], []
    for number in range(count):
        index.append(struct.pack("<Iiihh", count + len(body), 0, 0, 0, 0))
        moment = (start + number * step) * 1000
        body.append(struct.pack("<IIIhh", MARKER, moment >> 32, moment & 0xFFFFFFFF, step * 1000, 0))
        body += slices[number]
    return gzip.compress(b"".join(index + body), 1, mtime=0)


def eastwards(day: str, begin: str, minutes: int, aircraft: int = 3, step: int = 10):
    """The records of invented aircraft that fly eastwards from 5 degrees east, 1 degree apart, from 50 north on."""
    first = seconds(day, begin)
    for i in range(minutes * 60 // step):
        moment = first + i * step
        for number in range(aircraft):
            address = 0xD00000 + number
            if i % 6 == 0:
                yield moment, callsign(address, f"TEST{number}")
            yield moment, position(address, 50 + number, 5 + 0.0303 * i * step / 10, 30_000 + 1000 * number)


def half_hours(day: str, begin: str, minutes: int, **more) -> dict[int, bytes]:
    """The files of a flight of ``eastwards``, by their number in the day."""
    midnight, step = seconds(day), more.get("step", 10)
    records = defaultdict(list)
    for moment, record in eastwards(day, begin, minutes, **more):
        records[(moment - midnight) // HALF_HOUR_S].append((moment, record))
    return {number: half_hour(midnight + number * HALF_HOUR_S, own, step) for number, own in records.items()}


def archive(
    halves: Mapping[int, bytes],
    order: Sequence[str] = ("heatmap", "traces", "acas"),
    traces: Sequence[int] = (700,) * 300,
    acas: Sequence[int] = (3000, 200),
) -> bytes:
    """A day. ``order`` is that of the folders, ``traces`` and ``acas`` are the sizes of files with nothing of use in them.
    The half hours stand in no order, as in reality."""
    chance = random.Random(1)
    numbers = list(halves)
    chance.shuffle(numbers)
    files = {
        "heatmap": [(f"{number:02}.bin.ttf", halves[number]) for number in numbers],
        "traces": [(f"{i % 256:02x}/trace_full_{i:06x}.json", chance.randbytes(n)) for i, n in enumerate(traces)],
        "acas": [(f"{i}.csv.gz", chance.randbytes(n)) for i, n in enumerate(acas)],
    }  # fmt: skip
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tar:

        def add(name: str, data: bytes | None) -> None:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
            else:
                info.size = len(data)
            tar.addfile(info, io.BytesIO(data or b""))

        add("./", None)
        add("./README.txt", b"Invented.")
        for folder in order:
            add(f"./{folder}/", None)
            for name, data in files[folder]:
                add(f"./{folder}/{name}", data)
        add("./LICENSE-ODbL.txt", b"Invented.")
    return buffer.getvalue()
