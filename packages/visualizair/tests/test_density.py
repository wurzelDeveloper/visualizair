"""The bundled plugin ``density``."""

import datetime as dt
import math

import pytest
from conftest import DEGREE, T0, table, track

import visualizair as vz


def cells(ds, **params) -> dict[int, dict]:
    return {row["cell"]: row for row in vz.run("density.map", ds, **params).table("cells").arrow.to_pylist()}


def zigzag(key: str, seconds: int = 1500, **options) -> list[dict]:
    """A track with turns and changing speed, so that it crosses the borders of cells in all directions."""
    rows, lat, lon = [], options.pop("lat", 50.0), options.pop("lon", 8.0)
    for i in range(0, seconds + 1, 5):
        rows.append(track(key, start=i, seconds=0, lat=lat, lon=lon, altitude=1000 + 4 * i, **options)[0])
        course, step = math.radians(37 * (i // 100)), 5 * (90 + 60 * math.sin(i / 200))
        lat += step * math.cos(course) * DEGREE
        lon += step * math.sin(course) * DEGREE / math.cos(math.radians(lat))
    return rows


def plain_calculation(ds, level: int, steps: int = 400) -> dict[int, float]:
    """Seconds per cell without any of the plugin's formulas: every line is walked along in small steps on the map, and
    each step belongs to the nearest middle of a cell."""
    rows = table(ds.sql("FROM points_5s ORDER BY flight_id, timestamp"))
    width = 1 / 2**level
    height = width * math.sqrt(3) / 2

    def on_map(row):
        return row["longitude"] / 360 + 0.5, math.asinh(math.tan(math.radians(row["latitude"]))) / (
            2 * math.pi
        )

    found: dict[tuple[int, int], float] = {}
    for a, b in zip(rows, rows[1:], strict=False):
        if a["flight_id"] != b["flight_id"] or b["gap_before"]:
            continue
        (x1, y1), (x2, y2) = on_map(a), on_map(b)
        x2 -= round(x2 - x1)
        seconds = (b["timestamp"] - a["timestamp"]).total_seconds()
        for i in range(steps):
            share = (i + 0.5) / steps
            x, y = x1 + (x2 - x1) * share, y1 + (y2 - y1) * share
            near = [
                (row, column)
                for row in (math.floor(y / height), math.floor(y / height) + 1)
                for column in (math.floor(x / width - row / 2), math.floor(x / width - row / 2) + 1)
            ]
            nearest = min(near, key=lambda c: (x - (c[1] + c[0] / 2) * width) ** 2 + (y - c[0] * height) ** 2)
            found[nearest] = found.get(nearest, 0) + seconds / steps
    result: dict[int, float] = {}
    for (row, column), seconds in found.items():
        longitude = ((column + row / 2) * width - 0.5) * 360
        latitude = math.degrees(math.atan(math.sinh(row * height * 2 * math.pi)))
        (cell,) = ds.sql("SELECT hex_cell($x, $y, $level)", x=longitude, y=latitude, level=level).fetchall()[
            0
        ]
        result[cell] = result.get(cell, 0) + seconds
    return result


@pytest.mark.parametrize("width_km", [1, 5])
def test_equals_a_plain_calculation(load, width_km):
    ds = load(zigzag("aa0001") + zigzag("aa0002", lat=50.1) + zigzag("aa0003", lat=49.97, lon=8.1))
    expected = plain_calculation(ds, vz.hexagons.level_for(width_km, 50.05))
    found = cells(ds, width_km=width_km)
    assert len(found) > {1: 100, 5: 8}[width_km]
    for cell in expected.keys() | found.keys():
        # A step of the plain calculation is 1/400 of a line of 5 s, and each border can be wrong by one step.
        assert found.get(cell, {"minutes": 0})["minutes"] * 60 == pytest.approx(
            expected.get(cell, 0), abs=0.15
        )


@pytest.mark.parametrize("width_km", [1, 2, 5, 10, 20])
def test_nothing_is_lost_or_added(load, width_km):
    ds = load(zigzag("aa0001") + zigzag("aa0002", lat=50.1))
    metres = ds.sql("""
        SELECT sum(distance_m(latitude, longitude, lat, lon)) FROM (
            SELECT *, lead(latitude) OVER w AS lat, lead(longitude) OVER w AS lon FROM points_5s
            WINDOW w AS (PARTITION BY flight_id ORDER BY timestamp))""").fetchall()[0][0]
    found = cells(ds, width_km=width_km).values()
    assert sum(row["minutes"] for row in found) == pytest.approx(50, abs=1e-6)
    assert sum(row["km"] for row in found) == pytest.approx(metres / 1000, rel=1e-6)


def test_values_are_per_true_area(load):
    ds = load(track(lat=60.0, seconds=1200))
    by_time, by_distance, by_flights = (
        cells(ds, measure=measure) for measure in ("time", "distance", "flights")
    )
    assert by_time.keys() == by_distance.keys() == by_flights.keys()
    width = vz.hexagons.width_km(vz.hexagons.level_for(5, 60.5), 60.5)
    for cell, row in by_time.items():
        assert row["area_km2"] == pytest.approx(math.sqrt(3) / 2 * width**2, rel=0.05)
        assert row["density"] == pytest.approx(row["minutes"] / row["area_km2"])
        assert by_distance[cell]["density"] == pytest.approx(row["km"] / row["area_km2"])
        assert by_flights[cell]["density"] == row["flights"] == 1


def test_a_flight_counts_once_in_a_cell_it_enters_twice(load):
    there = track("aa0001", seconds=600, lat=50.0)
    back = track("aa0001", start=605, seconds=600, lat=50.0 + 60_000 * DEGREE, course="south")
    ds = load(there + back + track("aa0002", seconds=600, lat=50.0))
    found = cells(ds, measure="flights").values()
    assert {row["flights"] for row in found} == {2}


def test_the_filters_cut_lines_and_do_not_bridge_them(load):
    """Above the band for ten minutes: no straight line may be drawn between the two parts below it."""
    low = track("aa0001", seconds=300, altitude=1000)
    high = track("aa0001", start=305, seconds=600, lat=50.0, lon=11.0, altitude=5000)
    low_again = track("aa0001", start=910, seconds=300, lat=53.0, lon=10.0, altitude=1000)
    for i, row in enumerate(high):  # out to the east and back, so that it is a possible flight
        away = min(i, len(high) - 1 - i) / (len(high) - 1) * 2
        row |= {"latitude": 53.28, "longitude": 10.0 + away * 0.9, "groundspeed_ms": 200.0}
    for row in low_again:
        row["latitude"] += 0.28 + 100 * DEGREE  # not the same position again, that would be dropped
    ds = load(low + high + low_again, max_speed_ms=700)
    result = vz.run("density.map", ds, scope=vz.Scope(altitude_max_m=3000))
    assert result.facts["Time in the air [h]"] == pytest.approx(600 / 3600, abs=0.06)
    minutes = sum(row["minutes"] for row in result.table("cells").arrow.to_pylist())
    # The two parts, and half of the climb and of the descent between them, each a line of 5 s.
    assert minutes == pytest.approx(10 + 5 / 60, abs=0.001)


def test_a_time_window_counts_only_what_is_in_it(load):
    ds = load(track(seconds=1200))
    window = vz.Scope(start=T0 + dt.timedelta(seconds=300), end=T0 + dt.timedelta(seconds=900))
    assert vz.run("density.map", ds, scope=window).table("cells").arrow["minutes"].to_pylist() != []
    found = vz.run("density.map", ds, scope=window).table("cells").arrow.to_pylist()
    assert sum(row["minutes"] for row in found) == pytest.approx(10)


def test_recurring_hours_cut_lines_and_all_parts_add_up(load):
    """Points every 7 s, so that the limits lie within lines."""
    ds = load(
        [row for row in zigzag("aa0001", seconds=1505) if (row["timestamp"] - T0).seconds % 35 in (0, 15)]
    )

    def minutes(**scope) -> float:
        found = vz.run("density.map", ds, scope=vz.Scope(**scope)).table("cells").arrow.to_pylist()
        return sum(row["minutes"] for row in found)

    everything = minutes()
    clock = [f"{T0 + dt.timedelta(minutes=m):%H:%M}" for m in (5, 6, 12)]
    inside = minutes(recurring=vz.Recurring(start=clock[0], end=clock[2]))
    assert inside == pytest.approx(7, abs=1e-6)
    assert minutes(recurring=vz.Recurring(start=clock[2], end=clock[0])) == pytest.approx(
        everything - 7, abs=1e-6
    )
    # The minute between two spans: a line can be in both of them.
    assert minutes(recurring=vz.Recurring(start=clock[1], end=clock[0])) == pytest.approx(
        everything - 1, abs=1e-6
    )
    window = {"start": T0 + dt.timedelta(minutes=10), "end": T0 + dt.timedelta(minutes=20)}
    assert minutes(recurring=vz.Recurring(start=clock[0], end=clock[2]), **window) == pytest.approx(
        2, abs=1e-6
    )
    other_day = "Mon" if T0.weekday() != 0 else "Tue"
    assert minutes(recurring=vz.Recurring(days=other_day)) == 0


def test_lines_are_cut_where_they_cross_a_limit(load):
    """A climb of 16 m in each line of 5 s, so that both limits of the band are inside a line, as are those of the window.
    The expected times are calculated by hand."""
    rows = track(seconds=600)
    for i, row in enumerate(rows):
        row["altitude_m"] = 1000 + 3.2 * i
    ds = load(rows)

    def seconds(**scope) -> float:
        found = vz.run("density.map", ds, scope=vz.Scope(**scope)).table("cells").arrow.to_pylist()
        return sum(row["minutes"] for row in found) * 60

    assert seconds(altitude_min_m=1500, altitude_max_m=1600) == pytest.approx(100 / 3.2, abs=0.01)
    assert seconds(altitude_min_m=2000) == pytest.approx(600 - 1000 / 3.2, abs=0.01)
    window = {"start": T0 + dt.timedelta(seconds=101), "end": T0 + dt.timedelta(seconds=103.5)}
    assert seconds(**window) == pytest.approx(2.5, abs=1e-3)
    assert seconds(**window, altitude_min_m=1000 + 3.2 * 102) == pytest.approx(1.5, abs=0.01)


def test_a_band_of_altitudes_equals_the_map_with_this_band_as_filter(load):
    ds = load(zigzag("aa0001"))
    bands = vz.run("density.map", ds, bands="1,000 ft").table("bands").arrow.to_pylist()
    assert len(bands) == 20
    for band in bands:
        scope = vz.Scope(altitude_min_m=band["from_ft"] * 0.3048, altitude_max_m=band["to_ft"] * 0.3048)
        found = vz.run("density.map", ds, scope=scope).table("cells").arrow.to_pylist()
        assert sum(row["minutes"] for row in found) / 60 == pytest.approx(band["hours"], rel=1e-3)
        assert sum(row["km"] for row in found) == pytest.approx(band["km"], rel=1e-3)


def test_level_flight_is_in_the_band_that_begins_there(load):
    """FL 330 is 10,058.4 m, which as a number of 4 bytes is a little less than 33,000 ft."""
    ds = load(track(seconds=600, altitude=33_000 * 0.3048) + track("aa0002", seconds=600, altitude=9000))
    bands = vz.run("density.map", ds, bands="1,000 ft").table("bands").arrow.to_pylist()
    assert [(row["from_ft"], round(row["hours"], 3)) for row in bands] == [(29_000, 0.167), (33_000, 0.167)]


@pytest.mark.parametrize("width_km", [1, 5])
@pytest.mark.parametrize("degrees", [0, 60, 120])
def test_a_flight_along_the_borders_of_cells_counts_once(load, degrees, width_km):
    """On the map the borders have these three directions. From the point 0, 0 such a flight meets the places where three
    cells touch, and the shares of the cells must still add up to the flight."""
    rows = track(seconds=1200, lat=0.0, lon=0.0)
    for i, row in enumerate(rows):
        row["longitude"] = i * 100 * DEGREE * math.sin(math.radians(degrees))
        north = math.radians(i * 100 * DEGREE * math.cos(math.radians(degrees)))
        row["latitude"] = math.degrees(math.atan(math.sinh(north)))
    found = cells(load(rows), width_km=width_km).values()
    assert sum(row["minutes"] for row in found) == pytest.approx(20, abs=1e-6)
    assert all(row["minutes"] > 0 and row["flights"] == 1 for row in found)


def test_the_table_says_where_a_cell_is(load):
    table = vz.run("density.map", load(track())).table("cells")
    shown = [
        name for name in table.arrow.column_names if not getattr(table.columns.get(name), "hidden", False)
    ]
    assert shown[-2:] == ["longitude", "latitude"]


def test_holes_in_reception_are_not_filled(load):
    before = track(seconds=300)
    after = track(start=300 + 400, seconds=300, lat=53.0 + 70_000 * DEGREE)
    ds = load(before + after)
    assert ds.sql("SELECT count(*) FROM flights").fetchall() == [(1,)]
    found = cells(ds, width_km=5)
    assert sum(row["minutes"] for row in found.values()) == pytest.approx(10)
    middle = 53.0 + 50_000 * DEGREE
    assert all(abs(row["latitude"] - middle) > 0.05 for row in found.values())


def test_impossible_jumps_are_not_drawn(load):
    """Two receivers with different ideas of the position: 60 km within a second. The import marks this as a gap."""
    ds = load(track(seconds=300) + track(start=301, seconds=300, lat=53.0 + 90_000 * DEGREE))
    assert ds.sql("SELECT count(*) FROM points_5s WHERE gap_before AND timestamp > $t", t=T0).fetchall() == [
        (1,)
    ]
    assert vz.run("density.map", ds).facts["Distance flown [km]"] == pytest.approx(60, abs=1)


def test_aircraft_on_the_ground_are_left_out_unless_wanted(load):
    parked = track(seconds=600, speed=0, on_ground=True)
    for i, row in enumerate(parked):
        row["latitude"] += i * 5e-7  # a repeated position would be dropped
    ds = load(parked + track(start=601, seconds=600))
    without, with_ground = vz.run("density.map", ds), vz.run("density.map", ds, on_ground=True)
    assert without.facts["Time in the air [h]"] == pytest.approx(10 / 60, abs=0.06)
    assert with_ground.facts["Time [h]"] == pytest.approx(20 / 60, abs=0.06)
    assert any("in the air" in note for note in without.notes)
    assert not any("in the air" in note for note in with_ground.notes)


def test_a_cell_across_the_180th_meridian_is_one(load):
    rows = track(seconds=1200, lat=10.0)
    for i, row in enumerate(rows):
        longitude = 179.5 + i * 100 * DEGREE / math.cos(math.radians(10))
        row |= {"latitude": 10.0, "longitude": (longitude + 180) % 360 - 180}
    found = cells(load(rows), width_km=10)
    assert sum(row["minutes"] for row in found.values()) == pytest.approx(20)
    assert sum(row["km"] for row in found.values()) == pytest.approx(120, rel=0.01)
    assert 9 <= len(found) <= 30  # one after the other, not once around the earth
    assert all(abs(row["longitude"]) > 179 for row in found.values())


def test_altitude_bands_add_up(load):
    ds = load(zigzag("aa0001"))  # climbs from 1,000 to 7,000 m, 3,281 to 22,966 ft
    result = vz.run("density.map", ds, bands="5,000 ft")
    bands = result.table("bands").arrow.to_pylist()
    assert [(row["from_ft"], row["to_ft"]) for row in bands] == [
        (low, low + 5000) for low in range(0, 25000, 5000)
    ]
    assert sum(row["hours"] for row in bands) == pytest.approx(1500 / 3600)
    assert sum(row["km"] for row in bands) == pytest.approx(result.facts["Distance flown [km]"], abs=0.5)
    assert len(result.charts) == 1
    assert "bands" not in [t.name for t in vz.run("density.map", ds).tables]


def test_the_grid_does_not_depend_on_the_filters(load):
    ds = load(track("aa0001", lat=48.0) + track("aa0002", lat=54.0))
    everything = cells(ds)
    north = {
        row["cell"]
        for row in vz.run("density.map", ds, scope=vz.Scope(where="south > 50"))
        .table("cells")
        .arrow.to_pylist()
    }
    assert north and north < everything.keys()


def test_nothing_to_count(load):
    result = vz.run("density.map", load(track()), scope=vz.Scope(altitude_min_m=9000), bands="1,000 ft")
    assert len(result.table("cells")) == 0
    assert result.facts["Time in the air [h]"] == 0
    assert result.facts["Cell width [km]"] > 0
