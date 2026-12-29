"""Everything is compared with a second, slow and simple calculation from ``Dataset.points`` and ``Dataset.flights``.

With VISUALIZAIR_TEST_DATASET=<folder> the same comparison also runs on a real dataset.
"""

import datetime as dt
import math
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import groupby, pairwise

import pyarrow as pa
import pytest
from conftest import T0, table, track, write_points

import visualizair as vz
from visualizair import render

HOUR = 3600
LEVELS = ("30s", "5s", "raw")


def wander(key, start, seconds, *, lat, lon, seed, step=4, climb=2.0, **columns):
    """A flight that keeps turning and climbs. Longitudes stay within -180 to 180."""
    dice = random.Random(seed)
    course, turn = dice.uniform(0, 360), dice.uniform(-1.5, 1.5)
    speed, altitude = dice.uniform(60, 240), dice.uniform(300, 3000)
    rows = []
    for i in range(int(seconds / step) + 1):
        rows += track(
            key,
            start + i * step,
            0,
            lat=lat,
            lon=(lon + 180) % 360 - 180,
            speed=speed,
            altitude=altitude,
            vertical_rate_ms=climb,
            **columns,
        )
        lat += speed * step * math.cos(math.radians(course)) / 111_195
        lon += speed * step * math.sin(math.radians(course)) / 111_195 / math.cos(math.radians(lat))
        course += turn * step
        altitude += climb * step
    return rows


@pytest.fixture
def mixed(load):
    """Two days with everything that needs care; no flight starts between 12:00 and 13:00."""
    rows = track("aa", callsign="AAA1", vertical_rate_ms=-5.08)
    rows += track("bb", start=14 * HOUR - 300, lat=50.0)  # 23:55 to 00:05
    rows += track("cc", start=24 * HOUR, lat=47.0, seconds=1200)
    rows += track("dd", start=HOUR, lat=48.0, seconds=0)  # one point
    hole = track("ee", start=100, lat=51.0, seconds=900)
    rows += hole[:300] + hole[540:541] + hole[800:]  # a point with a hole on both sides
    unknown = track("ff", start=HOUR + 0.123, lat=52.0, altitude=None, speed=80)
    for row in unknown[200:]:
        row |= {"groundspeed_ms": None, "altitude_m": 500.0}
    rows += unknown
    rows += track("gg", start=3 * HOUR, lat=45.0, vertical_rate_ms=400.0)  # more than fits into a chunk
    rows[300]["latitude"] += 2  # implausible position of aa
    rows[400]["altitude_m"] = 9000.0  # implausible altitude of aa
    return load(rows)


# --- Chunks -----------------------------------------------------------------------------------------------------


def expected_points(ds, level):
    """Flight id -> rows as they have to appear in a chunk, with the start of the hour or day not yet subtracted."""
    flights = {}
    points = ds.points(level).order("flight_id, timestamp")
    if level == "raw":
        points = points.filter("plausible")
    for flight_id, group in groupby(table(points), key=lambda row: row["flight_id"]):
        rows = list(group)
        flights[flight_id] = [
            {
                "position": pytest.approx([row["longitude"], row["latitude"]], abs=2e-5),
                "altitude": render.MISSING_ALTITUDE
                if row["altitude_m"] is None or not row.get("altitude_plausible", True)
                else row["altitude_m"],
                "time": pytest.approx(row["timestamp"].timestamp(), abs=0.01),
                "rates": pytest.approx(
                    [rate(row["groundspeed_ms"], 10), rate(row["vertical_rate_ms"], 100)], abs=0.51
                ),
                "first": i == 0 or row["gap_before"],
                "last": i == len(rows) - 1 or rows[i + 1]["gap_before"],
            }
            for i, row in enumerate(rows)
        ]
    return flights


def rate(value, factor):
    return -32768 if value is None else max(-32767, min(32767, value * factor))


def unpack(batch):
    epoch = int(batch.schema.metadata[b"epoch"])
    return [
        {
            "index": row["meta"] >> 2,
            "position": row["position"],
            "altitude": row["altitude"],
            "time": epoch + row["time"],
            "rates": row["rates"],
            "first": bool(row["meta"] & render.FIRST),
            "last": bool(row["meta"] & render.LAST),
        }
        for row in batch.to_pylist()
    ]


@pytest.mark.parametrize("level", LEVELS)
def test_chunks_hold_every_drawable_point_once(mixed, level):
    ids = render.flight_table(mixed)["flight_id"].to_pylist()
    expected = expected_points(mixed, level)
    chunks = render.chunks(mixed)
    seen = []
    for chunk in chunks:
        batch = render.track_chunk(mixed, chunk.day, level, chunk.hour)
        assert batch.num_rows <= chunk.points[level]
        for index, group in groupby(unpack(batch), key=lambda row: row.pop("index")):
            assert chunk.first_flight <= index < chunk.end_flight
            rows = list(group)
            assert rows == expected[ids[index]]
            assert chunk.start - 0.01 <= rows[0]["time"] and rows[-1]["time"] <= chunk.end + 0.01
            seen.append(index)
    assert seen == list(range(len(ids))) and len(ids) == 7
    assert sum(chunk.points[level] for chunk in chunks) == mixed.manifest["rows"][level]


def test_chunks_of_a_short_and_a_long_period(mixed, load, tmp_path):
    chunks = render.chunks(mixed)
    assert [chunk.key for chunk in chunks] == [
        *("2026-05-01/10", "2026-05-01/11", "2026-05-01/13", "2026-05-01/23", "2026-05-02/10")
    ]
    assert chunks[0].epoch == T0.timestamp()
    assert chunks[3].end == (T0 + dt.timedelta(hours=14, minutes=5)).timestamp()  # after midnight
    assert [(c.first_flight, c.end_flight) for c in chunks] == [(0, 2), (2, 4), (4, 5), (5, 6), (6, 7)]

    folder = tmp_path / "long"
    folder.mkdir()
    rows = track("aa") + track("bb", start=5 * HOUR) + track("aa", start=8 * 24 * HOUR)
    long = vz.import_tracks(write_points(folder / "a.synthetic", rows), folder / "out")
    first, second = render.chunks(long)
    assert (first.key, first.end_flight, second.key) == ("2026-05-01/all", 2, "2026-05-09/all")
    assert first.epoch == dt.datetime(2026, 5, 1, tzinfo=dt.UTC).timestamp()
    whole = unpack(render.track_chunk(long, first.day, "raw"))
    assert len(whole) == 2 * 601
    assert whole[0]["time"] == T0.timestamp()


def test_marks_of_holes_and_single_points(mixed):
    ids = {row["track_key"]: i for i, row in enumerate(render.flight_table(mixed).to_pylist())}
    marks = {}
    for chunk in render.chunks(mixed):
        for row in unpack(render.track_chunk(mixed, chunk.day, "raw", chunk.hour)):
            marks.setdefault(row["index"], []).append(row["first"] * 2 + row["last"])
    assert marks[ids["dd"]] == [3]
    ee = marks[ids["ee"]]
    assert (ee[0], ee[299], ee[300], ee[301], ee[-1]) == (2, 1, 3, 2, 1)
    assert set(ee[1:299]) == {0}


def test_unknown_and_extreme_values(mixed):
    row = {flight["track_key"]: flight for flight in render.flight_table(mixed).to_pylist()}
    index = {key: i for i, key in enumerate(row)}
    points = unpack(render.track_chunk(mixed, T0.date(), "raw"))
    ff = [p for p in points if p["index"] == index["ff"]]
    assert (ff[0]["altitude"], ff[0]["rates"]) == (-99999, [800, -32768])
    assert (ff[-1]["altitude"], ff[-1]["rates"]) == (500, [-32768, -32768])
    assert ff[0]["time"] == pytest.approx(row["ff"]["start"], abs=0.005)
    gg = [p for p in points if p["index"] == index["gg"]]
    assert gg[0]["rates"] == [1000, 32767]
    aa = [p for p in points if p["index"] == index["aa"]]
    assert len(aa) == 600 and aa[399]["altitude"] == render.MISSING_ALTITUDE


def test_a_chunk_is_ready_for_the_graphics_card(mixed):
    """One batch, no nulls, no 64-bit numbers, aligned buffers; the same for an hour without flights."""
    full = render.track_chunk(mixed, T0.date(), "5s", 10)
    empty = render.track_chunk(mixed, T0.date(), "5s", 12)
    unknown_day = render.track_chunk(mixed, dt.date(1999, 1, 1), "raw")
    assert (empty.num_rows, unknown_day.num_rows) == (0, 0)
    for batch in (full, empty, unknown_day):
        data = render.to_ipc(batch)
        reader = pa.ipc.open_stream(data)
        batches = list(reader)
        assert len(batches) == 1
        assert batches[0].equals(batch)
        assert [str(field.type) for field in reader.schema] == [
            "fixed_size_list<: float>[2]",
            "float",
            "float",
            "fixed_size_list<: int16>[2]",
            "uint32",
        ]
        for column in batches[0].columns:
            assert column.null_count == 0
            for buffer in column.buffers():
                assert buffer is None or buffer.size == 0 or (buffer.address - data.address) % 8 == 0
    assert full.schema.metadata == {
        b"epoch": str(int(T0.timestamp())).encode(),
        b"key": b"2026-05-01/10",
        b"level": b"5s",
    }


# --- Flights ----------------------------------------------------------------------------------------------------


def test_the_flight_table_has_every_column_in_simple_types(load):
    rows = track("aa", callsign="A", rules="VFR", weight=7, wide=2**40, night=True)
    rows += track("bb", start=60, lat=50.0, callsign="B", rules="VFR", weight=8, wide=None, night=None)
    rows += track("cc", start=90, lat=47.0, rules="IFR", weight=9, wide=3, night=False)
    ds = load(rows)
    batch = render.flight_table(ds)
    assert batch.schema.names == ds.flights.columns
    kinds = {field.name: str(field.type) for field in batch.schema}
    assert {"int64", "timestamp[us, tz=UTC]"}.isdisjoint(kinds.values())
    assert (kinds["flight_id"], kinds["start"], kinds["callsigns"], kinds["night"]) == (
        *("double", "double", "int32", "bool"),
    )
    for new, old in zip(batch.to_pylist(), table(ds.flights.order("flight_id")), strict=True):
        times = {name: old[name].timestamp() for name in ("start", "end")}
        assert new == old | times
    assert list(pa.ipc.open_stream(render.to_ipc(batch)))[0].equals(batch)


def test_lists_dates_and_other_types_become_text_or_numbers(load):
    ds = load(track("aa"))
    flights = ds.path / "flights.parquet"
    ds.sql(f"""COPY (SELECT *, ['a', 'b'] AS list, DATE '2026-05-01' AS day_of_flight, 1.25::DECIMAL(9,2) AS price,
                         {{'a': 1}} AS pair, 3::UTINYINT AS small
                     FROM flights) TO '{ds.path / "new.parquet"}'""")
    (ds.path / "new.parquet").replace(flights)
    batch = render.flight_table(vz.open(ds.path))
    kinds = {field.name: field.metadata[b"kind"] for field in batch.schema if field.metadata}
    assert kinds == {"start": b"time", "end": b"time", "day_of_flight": b"date"}
    row = batch.to_pylist()[0]
    assert (row["list"], row["price"], row["small"]) == ("a,b", 1.25, 3)
    assert row["day_of_flight"] == dt.datetime(2026, 5, 1, tzinfo=dt.UTC).timestamp()
    assert "1" in row["pair"]


def test_repeated_texts_take_less_space(load):
    rows = [row for i in range(300) for row in track(f"{i:06}", i * 10, 20, lat=i / 10, rules="VFR/IFR")]
    batch = render.flight_table(load(rows))
    assert pa.types.is_dictionary(batch["rules"].type) and batch["rules"].type.index_type == pa.int32()
    assert pa.types.is_string(batch["track_key"].type)


def test_one_flight_with_all_columns(mixed):
    flight = next(row for row in table(mixed.flights) if row["track_key"] == "aa")
    batch = render.flight(mixed, flight["flight_id"])
    expected = table(mixed.points(flights=[flight["flight_id"]]).order("timestamp"))
    assert batch.num_rows == 601  # the implausible row too
    rows = batch.to_pylist()
    assert [row["timestamp"] for row in rows] == [row["timestamp"].timestamp() for row in expected]
    for name in set(batch.schema.names) - {"timestamp"}:
        assert [row[name] for row in rows] == [row[name] for row in expected]
    assert (rows[300]["plausible"], rows[400]["altitude_plausible"], rows[400]["altitude_m"]) == (
        *(False, False, 9000),
    )
    with pytest.raises(KeyError):
        render.flight(mixed, 5)


def test_gaps_are_the_hours_without_any_data(mixed):
    begin = T0.timestamp()
    assert render.gaps(mixed) == [
        (begin + 2 * HOUR, begin + 3 * HOUR),
        (begin + 4 * HOUR, begin + 13 * HOUR),
        (begin + 15 * HOUR, begin + 24 * HOUR),
    ]


def slow_airborne(ds) -> list[tuple]:
    kinds = {row["flight_id"]: (i, row["kind"]) for i, row in enumerate(table(ds.flights.order("flight_id")))}
    found = []
    for flight, rows in groupby(
        table(ds.points("5s").order("flight_id, timestamp")), lambda r: r["flight_id"]
    ):
        index, kind = kinds[flight]
        stretch = None
        for here, after in pairwise([*rows, None]):
            if kind == "flight" and after and not here["on_ground"] and not after["gap_before"]:
                begin = stretch[1] if stretch else here["timestamp"].timestamp()
                altitude = after["altitude_m"]
                stretch = (index, begin, after["timestamp"].timestamp(), altitude and round(altitude, 2))
            elif stretch:
                found.append(stretch)
                stretch = None
    return found


def as_tuples(batch) -> list[tuple]:
    return [
        (row["flight"], row["start"], row["end"], row["altitude_end"] and round(row["altitude_end"], 2))
        for row in batch.to_pylist()
    ]


def test_time_in_the_air_of_every_flight(mixed):
    assert as_tuples(render.airborne(mixed)) == slow_airborne(mixed)


def test_time_in_the_air_leaves_out_the_ground_and_holes(load):
    rows = track("aa", seconds=900)
    for i, row in enumerate(rows):
        row["on_ground"] = i < 100 or i >= 800
    ds = load(rows[:400] + rows[700:])  # a hole from 399 to 700 s
    assert as_tuples(render.airborne(ds)) == slow_airborne(ds)
    begin = T0.timestamp()
    (first, second) = render.airborne(ds).to_pylist()
    assert first["start"] == pytest.approx(begin + 100, abs=5) and first["end"] == begin + 399
    assert second["start"] == begin + 700 and second["end"] == pytest.approx(begin + 800, abs=5)


def test_several_threads_can_use_one_dataset(mixed):
    """Each thread has its own connection; all of them see the views and give times in UTC."""
    ids = render.flight_table(mixed)["flight_id"].to_pylist()

    def work(i):
        flight = mixed.points("5s", flights=[ids[i % 7]])
        joined = flight.join(mixed.flights, "flight_id").aggregate("count(*)").fetchall()
        zone = mixed.sql("SELECT current_setting('TimeZone')").fetchall()
        return render.track_chunk(mixed, T0.date(), LEVELS[i % 3]), joined, zone

    expected = [work(i) for i in range(21)]
    with ThreadPoolExecutor(8) as pool:
        for i, (chunk, joined, zone) in enumerate(pool.map(work, range(210))):
            assert chunk.equals(expected[i % 21][0])
            assert (joined, zone) == (expected[i % 21][1], [("UTC",)])


# --- Search by area ---------------------------------------------------------------------------------------------


def mercator(lat):
    return math.degrees(math.asinh(math.tan(math.radians(lat))))


def visible_pieces(rows, start=None, end=None, altitude_min=None, altitude_max=None, spans=None):
    """What is drawn of one flight: lines as (x0, y0, x1, y1), and every visible point as a line of no length."""
    low, high = altitude_min, altitude_max
    limited = low is not None or high is not None

    def shown(t, h):
        return (
            (start is None or t >= start)
            and (end is None or t <= end)
            and (spans is None or any(a <= t < b for a, b in spans))
            and (not limited or h is not None and (low is None or h >= low) and (high is None or h <= high))
        )

    points = [
        (
            r["longitude"],
            mercator(r["latitude"]),
            r["timestamp"].timestamp(),
            r["altitude_m"],
            r["gap_before"],
        )
        for r in rows
    ]
    for x, y, t, h, _ in points:
        if shown(t, h):
            yield x, y, x, y
    for (x0, y0, t0, h0, _), (x1, y1, t1, h1, gap) in pairwise(points):
        if gap or (limited and (h0 is None or h1 is None)):
            continue
        x1 += 360 if x1 - x0 < -180 else -360 if x1 - x0 > 180 else 0
        # Cut at every place where a limit may begin or end, and keep the parts whose middle is visible.
        cuts = [0.0, 1.0]
        cuts += [(limit - t0) / (t1 - t0) for limit in (start, end) if limit is not None]
        cuts += [(limit - t0) / (t1 - t0) for span in spans or [] for limit in span]
        if limited and h0 != h1:
            cuts += [(limit - h0) / (h1 - h0) for limit in (low, high) if limit is not None]
        cuts = sorted(cut for cut in cuts if 0 <= cut <= 1)
        for a, b in pairwise(cuts):
            middle = (a + b) / 2
            if shown(t0 + middle * (t1 - t0), h0 + middle * (h1 - h0) if limited else None):
                yield x0 + a * (x1 - x0), y0 + a * (y1 - y0), x0 + b * (x1 - x0), y0 + b * (y1 - y0)


def sides_of(rings):
    for ring in rings:
        yield from zip(ring, ring[1:] + ring[:1], strict=True)


def touches(piece, rings):
    x0, y0, x1, y1 = piece
    turns = 0.0
    for (ax, ay), (bx, by) in sides_of(rings):
        determinant = (x1 - x0) * (by - ay) - (y1 - y0) * (bx - ax)
        if determinant:
            along = ((ax - x0) * (by - ay) - (ay - y0) * (bx - ax)) / determinant
            across = ((ax - x0) * (y1 - y0) - (ay - y0) * (x1 - x0)) / determinant
            if 0 <= along <= 1 and 0 <= across <= 1:
                return True
        # The angle under which the side is seen from the first point; together 0 from outside.
        turns += math.atan2(
            (ax - x0) * (by - y0) - (ay - y0) * (bx - x0), (ax - x0) * (bx - x0) + (ay - y0) * (by - y0)
        )
    return round(turns / math.tau) % 2 != 0


def search_slowly(ds, *rings, recurring=None, **limits):
    moments = {name: value.timestamp() for name, value in limits.items() if name in ("start", "end")}
    if recurring:
        limits["spans"] = recurring.periods(T0.timestamp(), T0.timestamp() + 86400)
    corners = [(x, mercator(y)) for ring in rings for x, y in ring]
    copies = [[[(x + turn, mercator(y)) for x, y in ring] for ring in rings] for turn in (-360, 0, 360)]
    west, east = min(x for x, _ in corners), max(x for x, _ in corners)
    south, north = min(y for _, y in corners), max(y for _, y in corners)
    found = []
    points = ds.points("5s").order("flight_id, timestamp").select("*")
    for flight_id, rows in groupby(table(points), key=lambda row: row["flight_id"]):
        for piece in visible_pieces(list(rows), **(limits | moments)):
            x0, y0, x1, y1 = piece
            if max(y0, y1) < south or min(y0, y1) > north:
                continue
            if any(
                min(x0, x1) <= east + turn and max(x0, x1) >= west + turn and touches(piece, copy)
                for turn, copy in zip((-360, 0, 360), copies, strict=True)
            ):
                found.append(flight_id)
                break
    return found


def star(x, y, radius, corners, seed):
    """A polygon without crossing sides, mostly concave."""
    dice = random.Random(seed)
    angles = sorted(dice.uniform(0, 2 * math.pi) for _ in range(corners))
    if seed % 2:
        angles.reverse()  # clockwise
    return [
        (x + r * math.cos(a) / math.cos(math.radians(y)), y + r * math.sin(a))
        for a in angles
        for r in [radius * dice.uniform(0.2, 1)]
    ]


@pytest.fixture(scope="module")
def crowd(tmp_path_factory):
    """Forty flights around 54 N 10 E and thirty around 180 degrees, with holes and unknown altitudes."""
    rows = []
    for i in range(70):
        lon = 10 if i < 40 else 180
        flight = wander(
            f"{i:06}", i * 40, 600, lat=54 + i % 7 / 50, lon=lon + (i % 5 - 2) / 20, seed=i, step=3 + i % 9
        )
        if i % 3 == 0:
            flight = [row for j, row in enumerate(flight) if not 0.4 < j / len(flight) < 0.7]
        if i % 4 == 0:
            for row in flight[10:25]:
                row["altitude_m"] = None
        rows += flight
    folder = tmp_path_factory.mktemp("crowd")
    return vz.import_tracks(write_points(folder / "in.synthetic", rows), folder / "out")


RECURRING = vz.Recurring(start="10:14", end="10:24")
LIMITS = [
    {},
    {"start": T0 + dt.timedelta(seconds=900.5), "end": T0 + dt.timedelta(seconds=1100)},
    {"start": T0 + dt.timedelta(seconds=2000)},
    {"altitude_min": 1500.0, "altitude_max": 1800.0},
    {"altitude_max": 900.0},
    {"end": T0 + dt.timedelta(seconds=1500), "altitude_min": 1200.0},
    {"recurring": RECURRING},
    {"recurring": RECURRING, "start": T0 + dt.timedelta(seconds=800), "altitude_min": 1500.0},
]


@pytest.mark.parametrize("limits", LIMITS, ids=lambda limits: "+".join(limits) or "none")
def test_the_search_finds_what_a_slow_search_finds(crowd, limits):
    answers = []
    for seed in range(24):
        place = (10, 180, -180)[seed % 3]
        radius = (0.004, 0.02, 0.1, 0.4)[seed % 4]
        dice = random.Random(seed)
        center = place + dice.uniform(-0.15, 0.15), 54 + dice.uniform(-0.05, 0.2)
        polygon = star(*center, radius, 3 + seed % 8, seed)
        found = render.flights_in_area(crowd, polygon, **limits)
        assert found == search_slowly(crowd, polygon, **limits), (seed, polygon)
        assert found == render.flights_in_area(crowd, polygon[::-1], **limits)
        answers.append(len(found))
    assert min(answers) == 0 and max(answers) > (
        4 if limits else 15
    )  # otherwise the comparison proves little


@dataclass
class Volume:
    polygons: list
    lower_m: float | None = None
    upper_m: float | None = None


def ring(x, y, radius, corners=4, first=0.0):
    return [
        (x + radius * math.cos(a) / math.cos(math.radians(y)), y + radius * math.sin(a))
        for a in (first + 2 * math.pi * i / corners for i in range(corners))
    ]


@pytest.mark.parametrize("limits", LIMITS[:1] + LIMITS[3:4] + LIMITS[6:], ids=lambda limits: "+".join(limits))
def test_volumes_find_what_a_slow_search_finds(crowd, limits):
    """Two polygons and a hole each, once per place, as one volume with a height."""
    sizes = []
    for seed in range(12):
        place = (10, 180, -180)[seed % 3]
        radius = (0.02, 0.05, 0.12)[seed // 3 % 3]
        dice = random.Random(seed)
        x, y = place + dice.uniform(-0.1, 0.1), 54 + dice.uniform(-0.02, 0.12)
        outer, hole = star(x, y, radius, 9, seed), ring(x, y, radius * 0.19, 5)
        far, far_hole = ring(x, y + 4 * radius, radius, 6), ring(x, y + 4 * radius, radius * 0.8, 6)
        low, high = [(None, None), (0.0, 1600.0), (1300.0, 2000.0)][seed % 4 % 3]
        volume = Volume([[outer, hole], [far, far_hole]], low, high)
        lows = [limit for limit in (low or None, limits.get("altitude_min")) if limit is not None]
        highs = [limit for limit in (high, limits.get("altitude_max")) if limit is not None]
        both = limits | {"altitude_min": max(lows, default=None), "altitude_max": min(highs, default=None)}
        found = render.flights_through(crowd, [volume], **limits)
        assert found == search_slowly(crowd, outer, hole, far, far_hole, **both), seed
        sizes.append(len(found))
    assert max(sizes) > 4


def test_a_volume_needs_area_and_height_at_the_same_time(load):
    rows = track("aa", seconds=600, speed=100, vertical_rate_ms=5)
    for i, row in enumerate(rows):
        row["altitude_m"] = 1000.0 + 5 * i
    ds = load(rows)  # after 300 s it is 30 km further north and 2500 m high
    here = [ring(10, 53 + 30_000 / 111_195, 0.02)]
    there = [ring(10, 53 + 50_000 / 111_195, 0.02)]

    def found(*volumes, **limits):
        return len(render.flights_through(ds, volumes, **limits))

    assert found(Volume([here], 2400, 2600)) == 1
    assert found(Volume([here], 3400, 3600)) == found(Volume([there], 2400, 2600)) == 0
    assert found(Volume([there], 2400, 2600), Volume([here], 2400, None)) == 1
    assert found(Volume([here], None, 2600), altitude_min=2700) == 0
    assert found(Volume([here], 2700, 2600)) == 0  # a volume without any height
    assert found() == 0


def test_a_volume_from_the_ground_holds_flights_below_zero(load):
    rows = [row | {"altitude_m": -40.0} for row in track("aa")]
    assert len(render.flights_through(load(rows), [Volume([[ring(10, 53, 0.02)]], 0.0, 500.0)])) == 1


def test_a_hole_is_outside(load):
    ds = load(track("aa", seconds=100, speed=1) + track("bb", seconds=100, speed=1, lon=10.2))
    outer, hole = ring(10, 53, 0.3), ring(10, 53, 0.05)
    assert len(render.flights_through(ds, [Volume([[outer]])])) == 2
    (outside,) = render.flights_through(ds, [Volume([[outer, hole]])])
    assert ds.sql(f"SELECT icao24 FROM flights WHERE flight_id = {outside}").fetchall() == [("bb",)]


def test_a_volume_can_have_very_many_corners(crowd):
    coast = [(x + (i % 7) * 1e-5, y + (i % 5) * 1e-5) for i, (x, y) in enumerate(ring(10, 54, 0.05, 15_000))]
    began = time.perf_counter()
    found = render.flights_through(crowd, [Volume([[coast]])])
    assert time.perf_counter() - began < 5  # usually 0.2 s
    assert found == render.flights_in_area(crowd, coast[::20])


def test_spans_begin_with_their_start_and_end_before_their_end(load):
    ds = load(track("aa", seconds=0))
    clock = f"{T0:%H:%M}"
    later, before = f"{T0 + dt.timedelta(minutes=1):%H:%M}", f"{T0 - dt.timedelta(minutes=1):%H:%M}"
    area = ring(10, 53, 0.1)
    assert len(render.flights_in_area(ds, area, recurring=vz.Recurring(start=clock, end=later))) == 1
    assert render.flights_in_area(ds, area, recurring=vz.Recurring(start=before, end=clock)) == []


def test_an_area_between_two_points_is_crossed(load):
    ds = load(track("aa", step=60, speed=200))  # a point every 12 km, going north from 53 N 10 E
    between = 53.05
    small = [(9.99, between), (10.01, between), (10.01, between + 0.01), (9.99, between + 0.01)]
    assert len(render.flights_in_area(ds, small)) == 1
    beside = [(x + 0.02, y) for x, y in small]
    assert render.flights_in_area(ds, beside) == []
    # A concave area around the line, open to the north, and one that touches it with a corner.
    around = [
        (9.9, 52.9),
        (10.1, 52.9),
        (10.1, 54),
        (10.05, 54),
        (10.05, 52.95),
        (9.95, 52.95),
        (9.95, 54),
        (9.9, 54),
    ]
    assert render.flights_in_area(ds, around) == []
    assert len(render.flights_in_area(ds, [(10, between), (10.1, between), (10.1, between + 0.1)])) == 1


def test_an_area_without_height_is_a_line(load):
    ds = load(track("aa", step=60, speed=200))
    assert len(render.flights_in_area(ds, [(9.9, 53.05), (10.1, 53.05), (10.0, 53.05)])) == 1
    assert render.flights_in_area(ds, [(10.1, 53.05), (10.2, 53.05), (10.15, 53.05)]) == []


def test_no_line_leads_across_a_hole(load):
    rows = track("aa", seconds=900, speed=100)
    ds = load(rows[:301] + rows[600:])  # from 30 to 60 km nothing was received
    hole = 53 + 45_000 / 111_195
    assert render.flights_in_area(ds, [(9.9, hole), (10.1, hole), (10.1, hole + 0.02)]) == []
    assert len(render.flights_in_area(ds, [(9.9, hole), (10.1, hole), (10, hole + 0.2)])) == 1


def test_a_flight_with_one_point_is_found(load):
    ds = load(track("aa", seconds=0) + track("bb", start=60, lat=50))
    assert len(render.flights_in_area(ds, [(9.9, 52.9), (10.1, 52.9), (10.0, 53.2)])) == 1
    assert len(render.flights_in_area(ds, [(10, 53), (10.1, 52.9), (10.1, 53.2)])) == 1  # on the corner


def test_limits_apply_where_the_line_crosses(load):
    rows = track("aa", seconds=600, speed=100, vertical_rate_ms=5)
    for i, row in enumerate(rows):
        row["altitude_m"] = 1000.0 + 5 * i
    ds = load(rows)  # after 300 s it is 30 km further north and 2500 m high
    middle = 53 + 30_000 / 111_195
    area = [(9.9, middle - 0.001), (10.1, middle - 0.001), (10.1, middle + 0.001), (9.9, middle + 0.001)]

    def found(**limits):
        return len(render.flights_in_area(ds, area, **limits))

    assert found(start=T0 + dt.timedelta(seconds=298), end=T0 + dt.timedelta(seconds=302)) == 1
    assert found(start=T0 + dt.timedelta(seconds=302)) == 0
    assert found(end=T0 + dt.timedelta(seconds=298)) == 0
    assert found(altitude_min=2490, altitude_max=2492) == 0
    assert found(altitude_min=2499, altitude_max=2501) == 1


def test_an_area_across_the_180th_meridian(load):
    rows = [
        row | {"longitude": (179.9 + i / 1000 + 180) % 360 - 180}
        for i, row in enumerate(track("aa", seconds=200, speed=0.1))
    ]
    ds = load([row | {"groundspeed_ms": 70.0, "track": 90.0} for row in rows] + track("bb"))
    for turn in (-360, 0, 360):
        across = [(179.95 + turn, 52.9), (180.05 + turn, 52.9), (180.05 + turn, 53.1), (179.95 + turn, 53.1)]
        assert len(render.flights_in_area(ds, across)) == 1
    assert len(render.flights_in_area(ds, [(-179.95, 52.9), (-179.92, 52.9), (-179.92, 53.1)])) == 1
    # The long way around the world, which the line across the meridian must not cross.
    assert render.flights_in_area(ds, [(-179, 52.9), (9, 52.9), (9, 53.1), (-179, 53.1)]) == []
    assert len(render.flights_in_area(ds, [(-180, -80), (180, -80), (180, 80), (-180, 80)])) == 2


@pytest.mark.parametrize(
    ("polygon", "message"),
    [
        ([(1, 2), (3, 4)], "at least three"),
        ([(1, 2), (3, 4), (1, 2)], "at least three"),
        ([(0, 0), (1, 95), (2, 2)], "latitude"),
        ([(0, 0), (float("nan"), 5), (2, 2)], "latitude"),
        ([(0, 0), (400, 5), (2, 2)], "wider"),
        ([(i, i % 2) for i in range(1001)], "1,000 corners"),
    ],
)
def test_impossible_areas_are_refused(mixed, polygon, message):
    with pytest.raises(ValueError, match=message):
        render.flights_in_area(mixed, polygon)


# --- A real dataset ---------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def real():
    folder = os.environ.get("VISUALIZAIR_TEST_DATASET")
    if not folder:
        pytest.skip("VISUALIZAIR_TEST_DATASET is not set")
    return vz.open(folder)


@pytest.mark.parametrize("level", LEVELS)
def test_real_chunks(real, level):
    """The same as above, column by column in SQL, because there are millions of rows."""
    ids = render.flight_table(real)["flight_id"]
    plausible = "WHERE plausible" if level == "raw" else ""
    altitude = "CASE WHEN altitude_plausible THEN altitude_m END" if level == "raw" else "altitude_m"
    view = {"raw": "points", "5s": "points_5s", "30s": "points_30s"}[level]
    seen = set()
    rows = 0
    con = real._con
    con.register("ids", pa.table({"flight_id": ids, "index": pa.array(range(len(ids)))}))
    for chunk in render.chunks(real):
        batch = render.track_chunk(real, chunk.day, level, chunk.hour)
        con.register("chunk", pa.Table.from_batches([batch]))
        indices = {i for (i,) in con.execute("SELECT DISTINCT meta >> 2 FROM chunk").fetchall()}
        assert not indices & seen
        seen |= indices
        rows += batch.num_rows
        wrong, compared = con.execute(f"""
            WITH mine AS (SELECT *, meta >> 2 AS index, row_number() OVER () AS n FROM chunk),
            theirs AS (
                SELECT *, row_number() OVER (ORDER BY flight_id, timestamp) AS n FROM (
                    SELECT index, flight_id, timestamp, longitude, latitude, {altitude} AS altitude_m, groundspeed_ms,
                        vertical_rate_ms, gap_before FROM {view} JOIN ids USING (flight_id) {plausible}
                ) WHERE index >= {chunk.first_flight} AND index < {chunk.end_flight}
            ), marked AS (
                SELECT *, coalesce(lag(index) OVER (ORDER BY n), -1) <> index OR gap_before AS first,
                    coalesce(lead(index) OVER (ORDER BY n), -1) <> index OR lead(gap_before) OVER (ORDER BY n) AS last
                FROM theirs
            )
            SELECT count(*) FILTER (NOT coalesce(
                mine.index = marked.index
                AND abs(position[1] - longitude) < 2e-5 AND abs(position[2] - latitude) < 2e-5
                AND altitude = coalesce(altitude_m, -99999)
                AND abs({chunk.epoch} + time::DOUBLE - epoch_us(timestamp) / 1e6) < 0.01
                AND CASE WHEN groundspeed_ms IS NULL THEN rates[1] = -32768 ELSE abs(rates[1] - groundspeed_ms * 10) < 0.51 END
                AND CASE WHEN vertical_rate_ms IS NULL THEN rates[2] = -32768
                         ELSE abs(rates[2] - vertical_rate_ms * 100) < 0.51 OR abs(vertical_rate_ms) > 327 END
                AND ((meta & 2) = 2) = first AND ((meta & 1) = 1) = last, false)), count(*)
            FROM mine FULL JOIN marked USING (n)""").fetchall()[0]
        assert (wrong, compared) == (0, batch.num_rows)
    assert rows == real.sql(f"SELECT count(*) FROM {view} {plausible}").fetchall()[0][0]
    assert seen == set(range(len(ids)))


@pytest.mark.parametrize("seed", range(4))
def test_real_search(real, seed):
    box = real.manifest["box"]
    dice = random.Random(seed)
    center = dice.uniform(box["west"], box["east"]), dice.uniform(box["south"], box["north"])
    polygon = star(*center, (0.02, 0.1, 0.5, 2)[seed], 9, seed)
    middle = dt.datetime.fromisoformat(real.manifest["time_range"][0]) + dt.timedelta(hours=10)
    limits = [{}, {"start": middle, "end": middle + dt.timedelta(hours=2), "altitude_max": 6000.0}][seed % 2]
    assert render.flights_in_area(real, polygon, **limits) == search_slowly(real, polygon, **limits)


def test_the_flights_through_an_airspace_of_a_set(load, tmp_path):
    """The whole way: a file with an airspace up to FL50, its set, and two flights, one of them above it."""
    from aero_files import airspace, limit, square, write

    from visualizair import aero

    rows = [
        {**row, "altitude_m": height}
        for key, height in (("low", 1000.0), ("high", 3000.0))
        for row in track(key, seconds=60, lat=53.2, lon=9.2)
    ]
    ds = load(rows)
    file = write(tmp_path, "de_asp.geojson", airspace(rings=[square(9, 53)], upperLimit=limit(50, 6, 2)))
    made = aero.add([file])
    try:
        (uid,) = aero.page_table(made, "airspaces")["uid"].to_pylist()
        (low,) = ds.sql("SELECT flight_id FROM flights WHERE track_key = 'low'").fetchall()[0]
        assert ds.flights_through(made.id, uid) == [low]
        assert ds.flights_through(made.id, uid, altitude_min_m=2000) == []
        assert ds.flights_through(made.id, uid, recurring=vz.Recurring("Sun")) == []
        with pytest.raises(aero.AeroError):
            ds.flights_through(made.id, "nothing")
    finally:
        aero.remove(made.id)
    file = write(tmp_path, "gb_asp.geojson", airspace(rings=[square(9, 53)], upperLimit=None))
    made = aero.add([file])
    try:
        (uid,) = aero.page_table(made, "airspaces")["uid"].to_pylist()
        with pytest.warns(
            UserWarning, match="upper limit of .* is not published, so flights at any height above it"
        ):
            assert len(ds.flights_through(made.id, uid)) == 2
    finally:
        aero.remove(made.id)
