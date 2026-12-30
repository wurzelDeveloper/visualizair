"""The bytes of the half-hour files, and where they are in an archive. Everything is invented."""

from __future__ import annotations

import datetime as dt
import gzip
import random
import struct

import numpy as np
import pytest
import visualizair as vz
from heatmaps import MARKER, archive, callsign, half_hour, position, seconds

from visualizair_downloads.adsblol.heatmap import KINDS, SCHEMA, Damaged, Reader, unpack
from visualizair_downloads.adsblol.members import Member, find_half_hours, pieces
from visualizair_downloads.adsblol.releases import find_day

START = seconds("2026-05-01", "10:00")
A, B = 0x3C0001, 0x3C0002


def read(*records, area: vz.Area | None = None, step: int = 10) -> list[dict]:
    """``records``: pairs of a second in the half hour and the bytes."""
    data = half_hour(START, [(START + second, record) for second, record in records], step)
    return Reader(area).read(data, START).table.to_pylist()


def column(rows: list[dict], name: str) -> list:
    return [row[name] for row in rows]


# One file


def test_a_position():
    (row,) = read((20, callsign(A, "DLH1AB", 464)), (20, position(A, -33.946111, 151.177222, 12_025, 421.7)))
    assert row == {
        "time": dt.datetime(2026, 5, 1, 10, 0, 20, tzinfo=dt.UTC),
        "icao24": "3c0001",
        "callsign": "DLH1AB",
        "squawk": "0464",
        "latitude": -33.946111,
        "longitude": 151.177222,
        "altitude_ft": 12_025,
        "groundspeed_kt": pytest.approx(421.7, abs=1e-4),
        "onground": False,
        "position_source": "adsb_icao",
        "emitter_category": None,
    }


def test_values_that_stand_for_something_else():
    rows = read(
        (0, position(A, 50, 10, "ground", 12)), (10, position(A, 50, 10, None, None)), (20, position(A, 50, 10, -325))
    )  # fmt: skip
    assert column(rows, "altitude_ft") == [None, None, -325]
    assert column(rows, "onground") == [True, False, False]
    assert column(rows, "groundspeed_kt") == [12, None, 420]
    assert column(rows, "callsign") == column(rows, "squawk") == [None] * 3


def test_kinds_of_positions_and_addresses():
    records = [(0, position(0x100 + kind, 50, 10, kind=kind)) for kind in range(len(KINDS))]
    assert column(read(*records), "position_source") == list(KINDS)
    assert column(read((0, position(0x100, 50, 10, kind=31))), "position_source") == ["unknown"]
    # The same digits, once from ICAO and once not: two aircraft.
    both = read((0, position(A | 1 << 24, 50, 10, kind=11)), (0, position(A, 50, 10)))
    assert column(both, "icao24") == ["3c0001", "~3c0001"]


@pytest.mark.parametrize(
    "text, squawk, found",
    [
        ("DLH 1", 7700, ("DLH 1", "7700")),
        (".N1US", 21, (".N1US", "0021")),
        ("@@@@@@@@", 0, (None, None)),
        ("", 1289, (None, None)),  # no squawk has an 8 or a 9
        ("\0\0", 77_000, (None, None)),
        ("AB\xe9", 1, ("AB", "0001")),
    ],
)
def test_callsigns_and_squawks(text, squawk, found):
    (row,) = read((0, callsign(A, text, squawk)), (0, position(A, 50, 10)))
    assert (row["callsign"], row["squawk"]) == found


def test_a_callsign_counts_from_then_on_for_its_aircraft():
    rows = read(
        *((second, position(A, 50, 10)) for second in range(0, 200, 10)),
        (100, callsign(A, "NEW", 0)),  # behind the position of this slice
        (110, callsign(A, "", 0)),  # nothing new
        (0, position(B, 50, 10)),
        (150, callsign(A, "NEWER", 0)),
        (160, callsign(A | 1 << 24, "OTHER")),
    )
    of_a = [row["callsign"] for row in rows if row["icao24"] == "3c0001"]
    # Only the last few positions before a first callsign could have it. Here there are more of them.
    assert of_a == [None] * 11 + ["NEW"] * 5 + ["NEWER"] * 4
    assert [row["callsign"] for row in rows if row["icao24"] == "3c0002"] == [None]
    rows = read((0, position(A, 50, 10)), (10, position(A, 50, 10)), (20, callsign(A, "SOON")))
    assert column(rows, "callsign") == ["SOON", "SOON"]


def test_a_callsign_ends_with_a_hole_in_reception():
    rows = read(
        (0, callsign(A, "FIRST")), (0, position(A, 50, 10)), (600, position(A, 50, 10)), (1210, position(A, 50, 10))
    )  # fmt: skip
    assert column(rows, "callsign") == ["FIRST", "FIRST", None]


def test_a_callsign_goes_on_in_the_next_file():
    reader = Reader()
    later = START + 1800
    reader.read(
        half_hour(START, [(START + 1700, callsign(A, "ONE", 1234)), (START + 1700, position(A, 50, 10))]),
        START,
    )
    second = [
        (later + 10, position(A, 50, 10)),
        (later + 10, position(B, 50, 10)),
        (later + 20, callsign(A, "TWO", 0)),
    ]
    second.append((later + 30, position(A, 50, 10)))
    rows = reader.read(half_hour(later, second), later).table.to_pylist()  # fmt: skip
    assert [(row["callsign"], row["squawk"]) for row in rows] == [
        ("ONE", "1234"),
        ("TWO", "1234"),
        (None, None),
    ]
    reader.read(half_hour(later + 1800, []), later + 1800)  # nobody, and nobody is forgotten
    (row,) = reader.read(half_hour(later + 3600, [(later + 3600, position(A, 50, 10))]), later + 3600).table.to_pylist()  # fmt: skip
    assert row["callsign"] is None  # but an hour is too long


def test_the_same_as_going_through_the_records_one_by_one():
    chance = random.Random(3)
    records = []
    for second in range(0, 1800, 10):
        for address in range(40):
            if chance.random() < 0.05:
                records.append((second, callsign(address, chance.choice(["", "AAA", "BBB", "CCC"]), chance.choice([0, 7000, 1]))))  # fmt: skip
            if chance.random() < (0.02 if address % 4 == 0 else 0.7):
                records.append((second, position(address, 50, 10)))
    expected = []
    for address in range(40):
        seen, rows, last = [None, None], [], None
        for second, record in records:
            number, lat = struct.unpack_from("<Ii", record)
            if number != address:
                continue
            if last is not None and second - last > 600:
                seen, rows = [None, None], [*rows, None]
            last = second
            if lat >= 1 << 30:
                text, squawk = record[8:].strip().decode() or None, lat - (1 << 30)
                new = [text, f"{squawk:04d}" if squawk else None]
                for i in range(2):
                    if new[i] and not seen[i]:  # the few before it
                        begin = len(rows) - rows[::-1].index(None) if None in rows else 0
                        if len(rows) - begin <= 8:
                            for row in rows[begin:]:
                                row[i] = new[i]
                    seen[i] = new[i] or seen[i]
                rows.append([*seen, None])
            else:
                rows.append([*seen, second])
        expected += [tuple(row) for row in rows if row and row[2] is not None]
    found = read(*records)
    assert [
        (row["callsign"], row["squawk"], int(row["time"].timestamp()) - START) for row in found
    ] == expected


def test_vehicles():
    van, taxiing, trainer = 1, 2, 3
    first = [position(van, 50, 10, "ground", 5, kind=1), position(taxiing, 50, 10, "ground", 5, kind=1)]
    first += [position(trainer, 50, 10, "ground", 5)]  # with a transponder
    second = [position(van, 50, 10, "ground", 5, kind=1), position(taxiing, 50, 10, 900, 80, kind=1)]
    files = [
        half_hour(START + 1800 * i, [(START + 1800 * i, r) for r in own])
        for i, own in enumerate((first, second))
    ]
    reader = Reader()
    for file in files:
        reader.look(file)
    rows = [
        row for i, file in enumerate(files) for row in reader.read(file, START + 1800 * i).table.to_pylist()
    ]
    assert [(row["icao24"], row["emitter_category"]) for row in rows] == [
        ("000001", "C2"), ("000002", None), ("000003", None), ("000001", "C2"), ("000002", None)
    ]  # fmt: skip
    with pytest.raises(vz.DownloadError, match="not built as"):
        reader.look(gzip.compress(bytes(160)))


def test_only_what_is_near_the_area():
    area = vz.Area(west=9, south=53, east=11, north=54)
    places = [
        (53.5, 10),
        (52.5, 10),
        (52.4, 10),
        (54.5, 10),
        (54.6, 10),
        (53.5, 8.1),
        (53.5, 7.9),
        (53.5, 12.1),
    ]
    rows = read(*((0, position(i, lat, lon)) for i, (lat, lon) in enumerate(places)), area=area)
    # What is up to 60 km outside is needed to see who leaves. The import cuts it off.
    assert column(rows, "icao24") == ["000000", "000001", "000003", "000005"]
    pacific = vz.Area(west=170, south=-10, east=-170, north=10)
    rows = read(*((0, position(i, 0, lon)) for i, lon in enumerate((169.5, 169, 180, -180, -169.5, 0))), area=pacific)  # fmt: skip
    assert column(rows, "icao24") == ["000000", "000002", "000003", "000004"]
    world = vz.Area(west=-180, south=-90, east=180, north=90)
    assert len(read(*((0, position(i, 89 - i, i * 9 - 180)) for i in range(40)), area=world)) == 40


def test_steps_of_30_seconds_and_a_count():
    data = half_hour(START, [(START + 60, position(A, 50, 10)), (START + 90, position(B, 0, 0))], 30)
    half = Reader(vz.Area(west=9, south=49, east=11, north=51)).read(data, START)
    assert (half.step, half.aircraft, half.table.num_rows) == (30, 2, 1)
    assert half.table.schema == SCHEMA


def test_no_aircraft():
    half = Reader().read(half_hour(START, []), START)
    assert (half.table.num_rows, half.table.schema, half.aircraft) == (0, SCHEMA, 0)


@pytest.mark.parametrize("damage", [lambda d: d[:-9], lambda d: d[: len(d) // 2], lambda d: b"x" + d, lambda d: b""])  # fmt: skip
def test_damaged(damage):
    data = half_hour(START, [(second, position(A, 50, 10)) for second in range(START, START + 1800)])
    with pytest.raises(Damaged):
        Reader().read(damage(data), START)
    changed = bytearray(data)
    changed[len(data) // 2] ^= 0xFF
    with pytest.raises(Damaged):
        Reader().read(bytes(changed), START)


def test_too_much_data(monkeypatch):
    from visualizair_downloads.adsblol import heatmap

    monkeypatch.setattr(heatmap, "_MAX_BYTES", 1000)
    with pytest.raises(Damaged):
        unpack(gzip.compress(bytes(1001)))


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"<html>nothing of ours</html>",
        bytes(1600),
        unpack(half_hour(START + 1800, [])),  # another half hour
        struct.pack("<IIIhh", MARKER, *divmod(START * 1000, 1 << 32), 0, 0),  # slices without a length
        struct.pack("<IIIhh", MARKER, *divmod((START + 60) * 1000, 1 << 32), 10_000, 0)
        + struct.pack("<IIIhh", MARKER, *divmod(START * 1000, 1 << 32), 10_000, 0),
    ],
)
def test_another_format(content):
    with pytest.raises(vz.DownloadError, match="not built as this version expects"):
        Reader().read(gzip.compress(content), START)


def test_random_bytes_do_no_harm():
    """Only our own errors, whatever is in a file."""
    chance = np.random.default_rng(5)
    marker = struct.pack("<IIIhh", MARKER, *divmod(START * 1000, 1 << 32), 10_000, 0)
    for _ in range(50):
        Reader().read(gzip.compress(marker + chance.bytes(1600)), START)
        with pytest.raises(vz.DownloadError):
            Reader().read(gzip.compress(chance.bytes(1600)), START)


# The archive

TAG = "v2026.05.01-planes-readsb-prod-0"
HALVES = {
    number: random.Random(number).randbytes(90_000 + 7 * number) for number in range(48) if number != 29
}


def publish(github, data: bytes, *cuts: int):
    parts = [data[a:b] for a, b in zip([0, *cuts], [*cuts, len(data)], strict=True)]
    github.release(TAG, *parts)
    return find_day(dt.date(2026, 5, 1))


ORDERS = [
    ("heatmap", "traces", "acas"),
    ("traces", "heatmap", "acas"),
    ("traces", "acas", "heatmap"),
    ("acas", "traces", "heatmap"),
    ("acas", "heatmap", "traces"),
    ("heatmap", "acas"),
]


@pytest.mark.parametrize("order", ORDERS, ids=", ".join)
@pytest.mark.parametrize("cuts", [(), (1_000_448, 2_000_000)], ids=["whole", "cut"])
def test_half_hours_are_found_in_any_order(github, order, cuts):
    # Traces of all sizes, some larger than what is looked at at once.
    chance = random.Random(7)
    traces = [chance.choice([0, 1, 511, 512, 513, 900, 5_000, 30_000, 120_000]) for _ in range(400)]
    data = archive(HALVES, order, traces, acas=(3000, 200_000, 0))
    day = publish(github, data, *cuts)
    asked = []
    found = find_half_hours(day, asked.append)
    assert found.complete and sorted(found.members) == sorted(HALVES)
    for number, member in found.members.items():
        assert data[member.first : member.first + member.size] == HALVES[number]
        parts = [github.files[file.url.removeprefix("https://")][a : a + n] for file, a, n in pieces(day, member.first, member.size)]  # fmt: skip
        assert b"".join(parts) == HALVES[number]
    assert asked == list(range(1, len(asked) + 1)) and len(asked) < 120


def test_traces_that_look_like_half_hours(github):
    """Larger than even the wide window, so the search is led astray at first."""
    traces = [700] * 50 + [900_000] * 6 + [700] * 50
    data = archive(HALVES, ("traces", "heatmap"), traces)
    found = find_half_hours(publish(github, data), lambda n: None)
    assert sorted(found.members) == sorted(HALVES)


def test_only_a_little_is_downloaded(github):
    data = archive(HALVES, ("traces", "heatmap"), [2_000] * 10_000)
    day = publish(github, data)
    asked = []
    find_half_hours(day, asked.append)
    assert len(asked) < 80 and len(data) > 25e6


@pytest.mark.parametrize("order", [("heatmap", "traces"), ("traces", "heatmap")], ids=", ".join)
def test_an_archive_whose_end_is_not_there_yet(github, order):
    data = archive(HALVES, order, [700] * 5000)
    middle = data.index(HALVES[20]) + 1000
    found = find_half_hours(publish(github, data[:middle]), lambda n: None)
    assert not found.complete and 20 not in found.members
    inside = [number for number, half in HALVES.items() if data.index(half) + len(half) <= middle]
    assert sorted(found.members) == sorted(inside)


def test_an_archive_without_half_hours(github):
    found = find_half_hours(publish(github, archive({}, ("traces", "acas"))), lambda n: None)
    assert found.members == {} and found.complete


def test_no_archive_at_all(github):
    with pytest.raises(vz.DownloadError, match="not built as expected"):
        find_half_hours(publish(github, b"<html>" * 1000), lambda n: None)


def test_a_header_behind_a_file():
    assert Member("a", 512, 0).next == 512
    assert Member("a", 512, 1).next == Member("a", 512, 512).next == 1024
