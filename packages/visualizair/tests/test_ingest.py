import datetime as dt
import json
import os
from dataclasses import replace
from importlib.metadata import EntryPoint
from math import cos, radians
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import DEGREE, T0, SyntheticReader, possible, table, track, write_points

import visualizair as vz
from visualizair.ingest import run
from visualizair.ingest.clean import Stretch, misfits
from visualizair.model import POINT_SCHEMA
from visualizair.sources import base
from visualizair.sources.base import ImportOptions, TrackData
from visualizair.sql import MACROS

MINUTE = 60
HOUR = 3600


def flights(ds, columns="*"):
    return table(ds.sql(f"SELECT {columns} FROM flights ORDER BY flight_id"))


def seconds(rows):
    return [(row["timestamp"] - T0).total_seconds() for row in rows]


# --- Cleaning ---------------------------------------------------------------------------------------------------


def test_every_removed_row_is_counted_under_one_rule(load):
    rows = track(seconds=100)
    rows[1]["latitude"] = None
    rows[2]["longitude"] = 181.0
    rows[3]["latitude"] = float("nan")
    rows[4]["timestamp"] = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
    rows[5]["position_age_s"] = 15.5
    rows[6]["position_age_s"] = 15.0
    rows[0]["longitude"] = 20.0
    rows += [dict(rows[50])]
    ds = load(rows, area=(9, 50, 11, 60), end=T0 + dt.timedelta(seconds=99))

    counts = ds.manifest["counts"]
    assert counts["removed"] == {
        "required_value_missing": 2,  # not a number is no value
        "out_of_range": 2,
        "outside_area": 1,
        "position_too_old": 1,
        "outside_time": 2,
        "duplicate": 1,
        "repeated_position": 0,
        "vehicle_rows": 0,
    }
    assert counts["input_rows"] == len(rows) == sum(counts["removed"].values()) + ds.manifest["rows"]["raw"]
    assert ds.points().aggregate("count(*)").fetchall() == [(93,)]


def test_the_most_complete_duplicate_wins_across_files_in_any_order(tmp_path):
    poor = write_points(tmp_path / "a" / "1.synthetic", track(callsign=None, altitude=None))
    rich = write_points(tmp_path / "a" / "2.synthetic", track(callsign="RICH", altitude=1000))
    for number, paths in enumerate(([poor, rich], [rich, poor])):
        ds = vz.import_tracks(paths, tmp_path / str(number))
        assert ds.manifest["counts"]["removed"]["duplicate"] == 601
        assert ds.points().filter("callsign = 'RICH' AND altitude_m = 1000").aggregate(
            "count(*)"
        ).fetchall() == [(601,)]


def repeat(rows, first, last):
    """From ``first`` on the source only repeats the last position, as OpenSky does without reception."""
    for row in rows[first : last + 1]:
        row["latitude"], row["longitude"] = rows[first - 1]["latitude"], rows[first - 1]["longitude"]


def test_repeated_positions_are_found_without_a_position_time(load):
    rows = track(seconds=700)
    repeat(rows, 101, 140)  # reception comes back
    repeat(rows, 601, 700)  # or it does not
    parked = track("bb0001", speed=0)
    waiting = track("cc0001", groundspeed_ms=None, on_ground=True, speed=0)
    lost = track("dd0001", speed=0, groundspeed_ms=3.0)
    ds = load(rows + parked + waiting + lost)
    counts = {f["track_key"]: f["n_points_raw"] for f in flights(ds)}
    assert counts == {"aa0001": 701 - 40 - 100, "bb0001": 601, "cc0001": 601, "dd0001": 1}
    assert ds.manifest["counts"]["removed"]["repeated_position"] == 40 + 100 + 600
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == 0
    assert flights(ds)[0]["end"] == T0 + dt.timedelta(seconds=600)


@pytest.mark.parametrize(("speed", "step", "repeated"), [(100, 1, 40), (5, 1, 0), (5, 5, 40), (100, 0.1, 0)])
def test_a_repeated_position_with_a_new_time_is_found_if_the_aircraft_must_have_moved(
    load, speed, step, repeated
):
    rows = track(position_age_s=0.5, speed=speed, step=step, seconds=round(300 * step))
    repeat(rows, 101, 140)
    ds = load(rows)
    assert ds.manifest["counts"]["removed"]["repeated_position"] == repeated
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == 0


def test_not_a_number_becomes_null(load):
    rows = track()
    rows[5]["altitude_m"] = float("nan")
    ds = load(rows)
    assert flights(ds)[0]["altitude_max_m"] == 1000
    assert ds.points().filter("altitude_m IS NULL").aggregate("count(*)").fetchall() == [(1,)]


@pytest.mark.parametrize("wrong", [[0], [300], [600], [100, 101, 102], [100, 102, 104], [0, 599]])
def test_only_the_outlier_is_marked(load, wrong):
    rows = track()
    for i in wrong:
        rows[i]["latitude"] += 1
    ds = load(rows)
    assert seconds(table(ds.points().filter("NOT plausible").order("timestamp"))) == wrong
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == len(wrong)
    flight = flights(ds)[0]
    assert flight["north"] == pytest.approx(53 + 60_000 * DEGREE, abs=0.002)
    assert flight["distance_km"] < 61
    assert (flight["end"] - flight["start"]).total_seconds() == 600 - (600 in wrong) - (0 in wrong)
    for view in ("points_5s", "points_30s"):
        assert ds.sql(f"SELECT max(latitude) < 53.6 FROM {view}").fetchall() == [(True,)]


def test_a_jump_between_two_long_stretches_marks_nothing_and_interrupts_the_line(load):
    rows = track(seconds=1000)
    for row in rows[500:]:
        row["longitude"] += 1
    ds = load(rows)
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == 0
    assert flights(ds, "distance_km")[0]["distance_km"] == pytest.approx(99.9, abs=0.1)
    for view in ("points", "points_5s", "points_30s"):
        assert seconds(table(ds.sql(f"FROM {view} WHERE gap_before"))) == [500]


def test_small_outliers_do_not_take_good_rows_with_them(load):
    # The way there is a jump, but the way back takes so long that an aircraft could have flown it.
    rows = {i: row for i, row in enumerate(track(speed=80))}
    for i in (200, 300, 340):
        rows[i]["longitude"] += 0.02  # 1.3 km
        for lost in range(i + 1, i + 7):
            del rows[lost]
    ds = load(list(rows.values()))
    assert seconds(table(ds.points().filter("NOT plausible").order("timestamp"))) == [200, 300, 340]


def test_a_wrong_reported_speed_marks_nothing(load):
    ds = load(track(speed=240, groundspeed_ms=0.0) + track("bb0001", speed=240, groundspeed_ms=None))
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == 0


def test_two_aircraft_with_one_address_are_told_apart():
    mixed = [
        Stretch(
            "a", i, 1, i, 50 + (i % 2), 10, 500, i, 50 + (i % 2), 10, 500
        )  # every second row is 111 km away
        for i in range(500)
    ]
    assert {s.number % 2 for s in misfits(mixed)} in ({0}, {1})


@pytest.mark.parametrize(
    ("speed", "moved", "is_jump"),
    [
        (80, 450, False),  # one second more would explain it, at 250 m/s
        (80, 700, True),
        (200, 700, False),  # twice the reported speed is possible
        (200, 900, True),
        (400, 900, False),
        (400, 1200, True),  # max_speed_ms is the limit, whatever is reported
    ],
)
def test_what_counts_as_a_jump_depends_on_the_reported_speed(load, speed, moved, is_jump):
    rows = track(speed=speed)
    rows[300]["longitude"] += moved * DEGREE / cos(radians(53.3))
    ds = load(rows)
    assert seconds(table(ds.points().filter("NOT plausible"))) == [300] * is_jump


def test_the_higher_speed_on_both_sides_of_a_step_counts(load):
    rows = track(groundspeed_ms=0.0)
    rows[300]["longitude"] += 700 * DEGREE / cos(radians(53.3))
    rows[299]["groundspeed_ms"] = rows[301]["groundspeed_ms"] = 240.0
    assert load(rows).manifest["counts"]["marked"]["implausible_jump"] == 0


@pytest.mark.parametrize(("length", "marked"), [(40, 40), (60, 0), (90, 0)])
def test_only_short_stretches_are_marked(load, length, marked):
    rows = track()
    for row in rows[200 : 200 + length]:
        row["longitude"] += 1
    ds = load(rows)
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == marked
    assert ds.sql("SELECT count(*) FROM points_5s WHERE gap_before").fetchall() == [(0 if marked else 2,)]


def test_wrong_positions_before_a_hole_do_not_take_the_rows_after_it_along(load):
    rows = track()
    for row in rows[200:205]:
        row["longitude"] += 0.2  # 13 km, which the aircraft could fly back in the 90 s without reception
    ds = load(rows[:205] + rows[295:])
    assert seconds(table(ds.points().filter("NOT plausible").order("timestamp"))) == [200, 201, 202, 203, 204]


def wrong_altitudes(ds):
    return ds.sql("""SELECT track_key, count(*) FROM points JOIN flights USING (flight_id)
                     WHERE NOT altitude_plausible GROUP BY 1 ORDER BY 1""").fetchall()


def test_a_step_to_a_great_height_is_an_error_but_a_balloon_is_not(load):
    glitch = track("aa0001", altitude=10_000)
    for row in glitch[100:110]:
        row["altitude_m"] = 33_000.0
    contradiction = track("bb0001", altitude=33_000, geoaltitude_m=10_500.0)
    balloon = track("cc0001", seconds=6000, speed=5, step=10)
    for i, row in enumerate(balloon):
        row["altitude_m"] = 10_000.0 + 50 * i
    starts_with_step = track("dd0001", altitude=33_000)
    ends_with_step = track("ee0001", altitude=33_000)
    for row in starts_with_step[:300] + ends_with_step[300:]:
        row["altitude_m"] = 10_000.0
    alone = track("ff0001", altitude=None)
    alone[300]["altitude_m"] = 33_000.0
    balloon_nearby = track("gg0001", altitude=20_000, geoaltitude_m=17_500.0)
    ds = load(glitch + contradiction + balloon + starts_with_step + ends_with_step + alone + balloon_nearby)
    assert wrong_altitudes(ds) == [
        ("aa0001", 10),
        ("bb0001", 601),
        ("dd0001", 301),
        ("ee0001", 300),
        ("ff0001", 1),
    ]
    highest = {f["track_key"]: f["altitude_max_m"] for f in flights(ds)}
    assert highest == {
        **dict.fromkeys(("aa0001", "dd0001", "ee0001"), 10_000),
        **dict.fromkeys(("bb0001", "ff0001"), None),
        **{"cc0001": 40_000, "gg0001": 20_000},
    }
    assert ds.manifest["counts"]["marked"] == {"implausible_jump": 0, "implausible_altitude": 1213}


def test_a_wrong_altitude_does_not_take_the_position_from_the_line(load):
    rows = track(geoaltitude_m=1050.0)
    for i in (150, 300, 301):
        rows[i]["altitude_m"] = 3000.0
    ds = load(rows)
    assert ds.sql("SELECT count(*), sum(dt_s) FROM points WHERE plausible").fetchall() == [(601, 600)]
    assert ds.sql("SELECT max(altitude_m), count(*) FROM points WHERE NOT altitude_plausible").fetchall() == [
        (3000, 3)
    ]
    for view in ("points_5s", "points_30s"):
        assert seconds(table(ds.sql(f"FROM {view} WHERE altitude_m IS NULL AND geoaltitude_m IS NULL"))) == [
            150,
            300,
        ]
    assert ds.chunk("2026-05-01", "raw")["altitude_m"].null_count == 3
    (flight,) = flights(ds)
    assert (flight["altitude_min_m"], flight["altitude_max_m"]) == (1000, 1000)


@pytest.mark.parametrize(
    "wrong", [{1000: 0.0}, {1000: 21_500.0}, {0: 0.0}, {600: 0.0}, {7: 0.0, 9: 25_000.0, 400: 30_000.0}]
)
def test_a_wrong_altitude_does_not_condemn_the_rest_of_a_balloon_flight(load, wrong):
    rows = track(seconds=5000, step=5, speed=15, altitude=20_000)
    for i, altitude in wrong.items():
        rows[i]["altitude_m"] = altitude
    ds = load(rows)
    assert wrong_altitudes(ds) == [("aa0001", len(wrong))]
    assert flights(ds)[0]["altitude_max_m"] == flights(ds)[0]["altitude_min_m"] == 20_000


def test_altitudes_that_only_look_wrong_are_kept(load):
    fighter = track("aa0001", seconds=300, step=5, altitude=5000)
    for i, row in enumerate(fighter):
        row["altitude_m"] += 750 * min(max(i - 25, 0), 8)  # 150 m/s for 40 s
    two_kinds = track("bb0001", altitude=3000)
    for row in two_kinds[::3]:
        row |= {"altitude_m": None, "geoaltitude_m": 3400.0}
    touch_and_go = track("cc0001", altitude=600)
    for row in touch_and_go[300:320]:
        row |= {"altitude_m": 0.0, "on_ground": True}
    steep = track("dd0001")
    steep[300]["altitude_m"] += 190
    assert wrong_altitudes(load(fighter + two_kinds + touch_and_go + steep)) == []


def test_implausible_rows_belong_to_the_nearest_flight(load):
    first = track(callsign="OLD", rules="VFR", seconds=300)
    later = track(start=40 * 24 * HOUR, callsign="NEW", rules="IFR", seconds=300)
    later[0]["latitude"] += 1
    later[0]["callsign"] = later[0]["rules"] = "WRONG"
    ds = load(first + later)
    assert [(f["callsign"], f["callsigns"], f["rules"], f["n_points_raw"]) for f in flights(ds)] == [
        ("OLD", 1, "VFR", 301),
        ("NEW", 1, "IFR", 301),
    ]
    day = T0.date() + dt.timedelta(days=40)
    for start in (day, T0 + dt.timedelta(days=40)):
        assert ds.points(start=start).aggregate("count(*)").fetchall() == [(301,)]


def test_implausible_rows_far_from_all_others_are_a_flight_of_their_own(load):
    rows = track() + track(start=3 * HOUR)
    moments = (900, 1000, 3600, 2 * HOUR, 3 * HOUR - 500)
    lost = [track(start=start, seconds=0, lat=-60.0 - i)[0] for i, start in enumerate(moments)]
    ds = load(rows + lost, max_gap_s=12 * HOUR)
    found = [
        (f["n_points_raw"], f["n_points_5s"], (f["start"] - T0).total_seconds(), f["west"])
        for f in flights(ds)
    ]
    assert [f[:3] for f in found if f[3] is None] == [(1, 0, 3600), (1, 0, 2 * HOUR)]
    assert [f[:3] for f in found if f[3] is not None] == [(603, 121, 0), (602, 121, 3 * HOUR)]


# --- Splitting --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("gap", "distance_m", "options", "expected"),
    [
        (30 * MINUTE, 5_000, {}, ["start", "gap"]),  # landed and took off again
        (30 * MINUTE, 180_000, {}, ["start"]),  # flew on out of reception
        (9 * MINUTE, 0, {}, ["start"]),
        (7 * HOUR, 2_500_000, {}, ["start", "max_gap"]),
        (30 * MINUTE, 180_000, {"slow_factor": 1}, ["start", "gap"]),
        (9 * MINUTE, 0, {"gap_s": 300}, ["start", "gap"]),
    ],
)
def test_a_gap_splits_if_the_aircraft_was_slow(load, gap, distance_m, options, expected):
    first = track()
    second = track(start=600 + gap, lat=first[-1]["latitude"] + distance_m * DEGREE, course="south")
    assert [f["split_by"] for f in flights(load(first + second, **options))] == expected


def test_hours_on_the_apron_do_not_change_the_typical_speed(load):
    parked = track(start=-3 * HOUR, seconds=3 * HOUR - 1, speed=0, on_ground=True)
    first = track()
    second = track(start=600 + 1800, lat=first[-1]["latitude"] + 5_000 * DEGREE)
    assert [f["split_by"] for f in flights(load(parked + first + second))] == ["start", "gap"]


@pytest.mark.parametrize("columns", [{"speed": 8, "on_ground": None}, {"speed": 30, "on_ground": True}])
def test_taxiing_does_not_change_the_typical_speed(load, columns):
    taxi = track(seconds=2000, **columns)
    airborne = track(start=2001, seconds=600, lat=taxi[-1]["latitude"])
    after = track(start=2601 + 900, lat=airborne[-1]["latitude"] + 900 * 15 * DEGREE)
    assert [f["split_by"] for f in flights(load(taxi + airborne + after))] == ["start", "gap"]


def test_without_a_reported_speed_the_positions_tell_the_typical_one(load):
    first = track(groundspeed_ms=None)
    slow = track(start=600 + 900, lat=first[-1]["latitude"] + 900 * 20 * DEGREE, groundspeed_ms=None)
    fast = track(start=2100 + 900, lat=slow[-1]["latitude"] + 900 * 60 * DEGREE, groundspeed_ms=None)
    assert [f["split_by"] for f in flights(load(first + slow + fast))] == ["start", "gap"]


def test_the_flights_of_a_day_do_not_depend_on_other_days(tmp_path):
    first = track(speed=40)
    second = track(start=600 + 900, speed=40, lat=first[-1]["latitude"] + 900 * 13 * DEGREE)
    write_points(tmp_path / "1.synthetic", first + second)
    write_points(tmp_path / "2.synthetic", track(start=24 * HOUR, seconds=3000, speed=200))
    alone = vz.import_tracks(tmp_path / "1.synthetic", tmp_path / "alone")
    both = vz.import_tracks(tmp_path, tmp_path / "both")
    assert len(flights(alone)) == 1
    columns = "* EXCLUDE (end_reason)"  # the data ends later
    assert flights(both, columns)[:-1] == flights(alone, columns)


def test_the_longest_gap_splits_even_within_one_flight_key(load):
    rows = track(source_flight="F1") + track(start=600 + 7 * HOUR, source_flight="F1")
    assert [f["split_by"] for f in flights(load(rows))] == ["start", "max_gap"]


def test_an_outlier_beside_a_gap_does_not_influence_the_split(load):
    first = track()
    first[-1]["latitude"] += 1.5
    second = track(start=600 + 1800, lat=first[-2]["latitude"])
    ds = load(first + second)
    assert [f["n_points_raw"] for f in flights(ds)] == [601, 601]
    assert ds.manifest["counts"]["marked"]["implausible_jump"] == 1


def test_the_callsign_never_splits_and_the_most_frequent_one_names_the_flight(load):
    rows = track()
    for i, row in enumerate(rows):
        row["callsign"] = "WRONG" if 100 <= i < 200 else None if i < 50 else "RIGHT"
    (flight,) = flights(load(rows))
    assert (flight["callsign"], flight["callsigns"]) == ("RIGHT", 2)


def test_a_source_break_on_a_removed_row_moves_to_the_next_kept_row(load):
    rows = track()
    rows[300] |= {"source_break": True, "position_age_s": 100.0}
    found = flights(load(rows))
    assert [f["split_by"] for f in found] == ["start", "source_break"]
    assert found[1]["start"] == T0 + dt.timedelta(seconds=301)


def test_the_same_file_twice_does_not_split_twice(tmp_path):
    rows = track()
    rows[300]["source_break"] = True
    paths = [write_points(tmp_path / "in" / f"{i}.synthetic", rows) for i in range(2)]
    ds = vz.import_tracks(paths, tmp_path / "out")
    assert [f["n_points_raw"] for f in flights(ds)] == [300, 301]


def test_flight_keys_on_the_rows_win_over_gaps(load):
    rows = track(source_flight="F1", seconds=300) + track(
        start=301, seconds=300, source_flight="F2", lat=53.3
    )
    rows += track(start=301 + 300 + 2 * HOUR, source_flight="F2", lat=53.6)
    found = flights(load(rows))
    assert [(f["source_flight"], f["split_by"], f["n_points_raw"]) for f in found] == [
        ("F1", "start", 301),
        ("F2", "source_flight", 902),
    ]


def test_the_flight_table_is_joined_by_time_and_rows_outside_fall_back_to_gaps(load):
    def at(second):
        return (T0 + dt.timedelta(seconds=second)).isoformat()

    known = {"track_key": "aa0001", "origin": "EDDH", "destination": "EDDM", "callsign": "TABLE"}
    side = {
        "flights": [
            known | {"start": at(100), "end": at(200), "source_flight": "A"},
            known
            | {"start": at(400), "end": at(500), "source_flight": "B", "origin": "EDDM", "destination": None},
        ]
    }
    unknown = track(start=600 + 2 * HOUR, seconds=100, lat=53.6)
    found = flights(load(track() + unknown, side=side))
    # The rows between two source flights go to the nearer one.
    assert [(f["source_flight"], f["n_points_raw"]) for f in found] == [("A", 301), ("B", 300), (None, 101)]
    assert [(f["origin"], f["destination"]) for f in found] == [
        ("EDDH", "EDDM"),
        ("EDDM", None),
        (None, None),
    ]
    assert [f["callsign"] for f in found] == ["TABLE", "TABLE", None]
    assert [f["split_by"] for f in found] == ["start", "source_flight", "gap"]


# --- Flights ----------------------------------------------------------------------------------------------------


def test_a_flight_across_midnight_and_two_day_files_stays_one(tmp_path):
    midnight = dt.datetime(2026, 5, 2, tzinfo=dt.UTC)
    rows = track(start=midnight - dt.timedelta(seconds=300))
    write_points(tmp_path / "in" / "1.synthetic", rows[:300])
    write_points(tmp_path / "in" / "2.synthetic", rows[300:])
    ds = vz.import_tracks(tmp_path / "in", tmp_path / "out")
    (flight,) = flights(ds)
    assert flight["n_points_raw"] == 601
    assert flight["flight_id"] == (dt.date(2026, 5, 1) - dt.date(2000, 1, 1)).days * 1_000_000 + 1
    assert [p.name for p in (ds.path / "points").iterdir()] == ["day=2026-05-01"]


def test_flights_are_numbered_by_day_start_and_track(load):
    rows = track("cc", start=5) + track("bb") + track("aa") + track("aa", start=24 * HOUR)
    found = flights(load(rows, max_speed_ms=1000))
    assert [(f["flight_id"] % 1_000_000, f["track_key"]) for f in found] == [
        (1, "aa"),
        (2, "bb"),
        (3, "cc"),
        (1, "aa"),
    ]


@pytest.mark.parametrize(
    ("columns", "aircraft", "kind"),
    [
        ({}, {}, "flight"),
        ({"on_ground": True}, {}, "ground"),
        ({"on_ground": None, "speed": 5}, {}, "ground"),
        ({"on_ground": None, "speed": 60}, {}, "flight"),
        ({"on_ground": None, "speed": 5, "climb": 0.5}, {}, "flight"),  # a balloon
        ({}, {"emitter_category": "C2"}, "vehicle"),
        ({}, {"emitter_category": "C0"}, "flight"),
        ({}, {"typecode": "TWR"}, "vehicle"),
    ],
)
def test_kinds(load, columns, aircraft, kind):
    side = {"aircraft": [{"track_key": "aa0001"} | aircraft]}
    climb = columns.pop("climb", 0) if columns else 0
    rows = track(**columns)
    for i, row in enumerate(rows):
        row["altitude_m"] += climb * i
    ds = load(rows + track("bb0001"), side=side, include_vehicles=True)
    assert flights(ds)[0]["kind"] == kind


def test_vehicles_and_never_airborne_flights_can_be_left_out(load):
    rows = track("aa0001") + track("bb0001", on_ground=True) + track("cc0001")
    side = {
        "aircraft": [{"track_key": "aa0001", "typecode": "GND"}, {"track_key": "cc0001", "typecode": "A320"}]
    }
    ds = load(rows, side=side, include_never_airborne=False)
    assert [(f["track_key"], f["typecode"]) for f in flights(ds)] == [("cc0001", "A320")]
    assert ds.manifest["counts"]["flights"]["left_out"] == {"vehicle": 1, "ground": 1}
    removed = {rule: n for rule, n in ds.manifest["counts"]["removed"].items() if n}
    assert removed == {"vehicle_rows": 601, "ground_rows": 601}
    assert ds.manifest["rows"]["raw"] == 601


def test_a_flight_across_the_180th_meridian_has_a_small_box(load):
    rows = track()
    for i, row in enumerate(rows):
        row["longitude"] = (179.9 + i * 0.001 + 180) % 360 - 180
    (flight,) = flights(load(rows))
    assert (flight["west"], flight["east"]) == (pytest.approx(179.9), pytest.approx(-179.5))
    assert flight["distance_km"] < 100


@pytest.mark.parametrize(
    ("others", "west", "east"),
    [
        ([], 179.5, -179.5),
        ([170.0], 170.0, -179.5),
        ([-160.0], 179.5, -160.0),
        ([170.0, -160.0, 10.0], 10.0, -160.0),
        ([0.0], -180.0, 180.0),  # one flight across each end of both ways to count
    ],
)
def test_the_box_of_the_dataset_holds_a_flight_across_the_180th_meridian(load, others, west, east):
    rows = track()
    for i, row in enumerate(rows):
        row["longitude"] = (179.5 + i / 600 + 180) % 360 - 180
    for number, lon in enumerate(others):
        other = track(f"bb{number:04}", lon=lon)
        if lon == 0:
            for i, row in enumerate(other):
                row["longitude"] = -0.1 + i / 6000
        rows += other
    box = load(rows).manifest["box"]
    assert (box["west"], box["east"]) == (pytest.approx(west), pytest.approx(east))


# --- How flights start and end ----------------------------------------------------------------------------------


def box_traffic(lat, lon, prefix, altitude=1000.0, begin=1000):
    """Twenty flights through a box of 0.5 by 0.5 degrees, cut at its northern and southern border."""
    rows = []
    for i in range(20):
        rows += track(
            f"{prefix}{i:03}",
            start=begin + i * 97,
            seconds=555,
            lat=lat,
            lon=lon + i * 0.025,
            altitude=altitude,
        )
    return rows


def test_each_input_folder_has_its_own_borders(tmp_path):
    landing = track("ddd", start=1500, seconds=200, lat=50.2, lon=8.2)
    write_points(tmp_path / "in" / "A" / "x.synthetic", box_traffic(50, 8, "a") + landing)
    write_points(tmp_path / "in" / "B" / "x.synthetic", box_traffic(53, 10, "b"))
    ds = vz.import_tracks(tmp_path / "in", tmp_path / "out")
    sources = {source["input_group"]: source["edges"] for source in ds.manifest["sources"]}
    assert sources["A"]["borders"] == sources["B"]["borders"] == ["south", "north"]
    assert sources["A"]["box"]["south"] == 50
    assert sources["B"]["box"]["south"] == 53
    reasons = {f["track_key"]: (f["start_reason"], f["end_reason"]) for f in flights(ds)}
    assert reasons["ddd"] == ("air", "air")
    assert reasons["a010"] == reasons["b010"] == ("area_edge", "area_edge")


def test_an_airport_at_the_rim_of_the_data_is_not_a_border(load):
    rows = []
    for i in range(20):
        rows += track(f"a{i:03}", start=1000 + i * 300, seconds=300 + 40 * i, lat=50, lon=8 + i * 0.0001)
    ds = load(rows + track("far", start=2000, lat=52, lon=11))
    assert ds.manifest["sources"][0]["edges"]["borders"] == []
    assert ds.manifest["counts"]["flights"]["start_reason"] == {"air": 20, "time_edge": 1}


def test_an_explicit_area_is_always_a_border(load):
    rows = track("aaa", start=0, seconds=10) + track("bbb", start=1000, lat=53.0) + track("ccc", start=3000)
    ds = load(rows, area=(9, 53.2, 11, 53.4))
    assert [(f["start_reason"], f["end_reason"]) for f in flights(ds)] == [
        ("time_edge", "area_edge"),
        ("area_edge", "time_edge"),
    ]


def test_an_altitude_limit_is_found(load):
    rows = []
    for i in range(20):
        climb = track(
            f"a{i:03}", start=1000 + i * 100, seconds=300, lat=50 + i * 0.03, lon=8 + (i * 7 % 20) * 0.05
        )
        for second, row in enumerate(climb):
            row["altitude_m"] = 48.0 + 10 * second
        rows += climb
    ds = load(rows)
    edges = ds.manifest["sources"][0]["edges"]
    assert (edges["altitude_limit"], edges["altitude_max_m"]) == (True, 3048)
    assert ds.manifest["counts"]["flights"]["end_reason"] == {"altitude_limit": 18, "time_edge": 2}


def test_tracks_cut_by_an_outage_do_not_count_as_ended(load):
    rows = []
    for i in range(6):
        before = track(f"a{i}", start=i * 50, seconds=3600 - i * 50, lat=50 + i)
        rows += before + track(f"b{i}", start=2 * HOUR + i * 0.5, seconds=1000 + 300 * i, lat=50 + i)
    ds = load(rows)
    assert len(ds.manifest["sources"][0]["edges"]["outages"]) == 1
    assert ds.manifest["counts"]["flights"]["end_reason"]["time_edge"] == 7
    assert ds.manifest["counts"]["flights"]["start_reason"]["time_edge"] == 6 + 3


@pytest.mark.parametrize(("inside", "borders"), [(0, ["south", "north"]), (8, ["south"])])
def test_a_border_needs_far_more_stops_than_the_strip_beside_it(load, inside, borders):
    rows = box_traffic(50, 8, "a")
    for i in range(inside):  # tracks that end 2.5 km before the northern border
        rows += track(f"c{i}", start=1500 + i * 60, seconds=400, lat=50.5 - 42_500 * DEGREE, lon=8 + i * 0.05)
    assert load(rows).manifest["sources"][0]["edges"]["borders"] == borders


def test_a_border_needs_several_stops(load):
    rows = [row for row in box_traffic(50, 8, "a") if int(row["track_key"][1:]) % 5 == 0]  # 4 of 20
    assert load(rows).manifest["sources"][0]["edges"]["borders"] == []


def test_a_fast_aircraft_stops_further_away_from_the_border(load):
    # At 240 m/s the last position can be 3.6 km from the border, if it comes only every 15 s.
    end = 53.4 - 3_000 * DEGREE
    fast = track("aaa", start=1000, speed=240, lat=end - 240 * 600 * DEGREE)
    slow = track("bbb", start=1000, speed=80, lat=end - 80 * 600 * DEGREE, lon=10.5)
    ds = load(fast + slow + track("ccc", start=3000, lat=52), area=(9, 50, 11, 53.4))
    assert [f["end_reason"] for f in flights(ds)] == ["area_edge", "air", "time_edge"]


def test_a_border_beyond_the_180th_meridian_is_not_far_away(load):
    rows = track("aaa", start=1000, track=90.0)
    for i, row in enumerate(rows):
        row["longitude"] = 179.995 - (600 - i) * 0.001  # ends 700 m before the border, still in the east
    ds = load(rows + track("ccc", start=3000, lon=179), area=(178, 50, -179.995, 55))
    assert [f["end_reason"] for f in flights(ds)] == ["area_edge", "time_edge"]


def test_times_with_removed_rows_are_no_outage(load):
    rows = []
    for i in range(6):
        rows += track(f"a{i}", start=i * 50, seconds=3600 - i * 50, lat=50 + i)
        rows += track(f"b{i}", start=2 * HOUR + i * 0.5, seconds=1000, lat=50 + i)
    old = track("c", start=HOUR, seconds=HOUR, position_age_s=100.0)  # received, but too old
    assert load(rows + old).manifest["sources"][0]["edges"]["outages"] == []


def test_a_quiet_night_is_not_an_outage(load):
    rows = track("first", start=-HOUR)
    for i in range(3):  # the last three arrivals, and three departures in the morning
        rows += track(f"a{i}", start=i * 50, seconds=600 - i * 50, lat=50 + i)
        rows += track(f"b{i}", start=6 * HOUR + i * 20, lat=50 + i)
    ds = load(rows + track("last", start=8 * HOUR))
    assert ds.manifest["sources"][0]["edges"]["outages"] == []


def test_the_ground_flag_comes_first(load):
    rows = track()
    rows[0]["on_ground"] = rows[-1]["on_ground"] = True
    (flight,) = flights(load(rows))
    assert (flight["start_reason"], flight["end_reason"], flight["kind"]) == ("ground", "ground", "flight")


# --- Levels -----------------------------------------------------------------------------------------------------


def test_levels_hold_real_points_and_the_same_time(load):
    rows = [row for i, row in enumerate(track(start=3, seconds=3000)) if i % 7 != 3 and not 1000 < i < 1300]
    ds = load(rows)
    times = {
        view: seconds(table(ds.sql(f"FROM {view} ORDER BY timestamp")))
        for view in ("points", "points_5s", "points_30s")
    }
    assert set(times["points_30s"]) < set(times["points_5s"]) < set(times["points"])
    for step, view in ((5, "points_5s"), (30, "points_30s")):
        assert (times[view][0], times[view][-1]) == (times["points"][0], times["points"][-1])
        assert {t // step for t in times[view]} == {t // step for t in times["points"]}
        assert len(times[view]) <= len({t // step for t in times["points"]}) + 3
        assert table(ds.sql(f"FROM {view} WHERE gap_before"))[0]["timestamp"] == T0 + dt.timedelta(
            seconds=1303
        )
        assert 1003 in times[view]
    for view in times:
        total, largest, holes = ds.sql(
            f"SELECT sum(dt_s), max(dt_s), count(*) FILTER (gap_before) FROM {view}"
        ).fetchall()[0]
        assert total == pytest.approx(3000 - 300 + 120, abs=2)
        assert (largest, holes) == (120, 1)


def test_every_level_stands_for_exactly_the_same_time(load):
    # Reception every 7 s with waits of 119 s: not holes, but the next row of a coarser level is still further away.
    waits = [7 if i % 5 else 119 for i in range(60)]
    rows = [
        row for i, row in enumerate(track(seconds=sum(waits))) if i in {sum(waits[:n]) for n in range(61)}
    ]
    ds = load(rows)
    for view in ("points", "points_5s", "points_30s"):
        assert ds.sql(f"SELECT sum(dt_s), bool_or(gap_before) FROM {view}").fetchall() == [
            (sum(waits), False)
        ]


def test_the_coarse_level_follows_turns_from_the_last_kept_point(load):
    rows = track(seconds=120)
    for i, row in enumerate(rows):
        row["track"] = (
            (355.0 + i) % 360 if i < 60 else 55.0
        )  # one degree per second across north, then straight
    ds = load(rows)
    kept = seconds(table(ds.sql("FROM points_30s ORDER BY timestamp")))
    assert kept == [0, 15, 30, 45, 60, 90, 120]


def test_without_a_track_column_turns_come_from_the_positions(load):
    rows = track(seconds=120, track=None)
    for row in rows[63:]:
        row["longitude"] += (row["latitude"] - rows[63]["latitude"]) * 2
        row["latitude"] = rows[63]["latitude"]
    kept = seconds(table(load(rows).sql("FROM points_30s ORDER BY timestamp")))
    assert 60 in kept
    assert any(60 < second < 80 for second in kept)


def test_cut_out_rows_interrupt_the_line_at_all_levels(load):
    rows = track()
    rows[203]["removed_before"] = True
    for row in rows[400:410]:
        row["longitude"] = 12.0
    ds = load(rows, area=(9, 50, 11, 60))
    for view in ("points", "points_5s", "points_30s"):
        assert seconds(table(ds.sql(f"FROM {view} WHERE gap_before ORDER BY timestamp"))) == [203, 410]


def test_storage_types(load):
    ds = load(track())
    raw = dict(zip(ds.points().columns, map(str, ds.points().types), strict=True))
    coarse = dict(zip(ds.points("5s").columns, map(str, ds.points("5s").types), strict=True))
    assert (raw["latitude"], coarse["latitude"], raw["altitude_m"]) == ("DOUBLE", "FLOAT", "FLOAT")
    assert raw["timestamp"] == coarse["timestamp"] == "TIMESTAMP WITH TIME ZONE"


# --- Extra columns ----------------------------------------------------------------------------------------------


def test_extra_columns_describe_flights_if_constant_and_points_otherwise(load):
    rows = track(rules="IFR", receivers=[1, 2]) + track(start=2 * HOUR, rules="VFR", receivers=[3])
    for i, row in enumerate(rows):
        row["noise"] = i
        row["note"] = "touchdown" if i == 7 else None  # one value and nulls: not a property of the flight
        row['odd "name" [m/s]'] = 1.5
        row["Kind"] = "mine"
    ds = load(rows)
    assert ds.manifest["extra_columns"] == {
        "points": {"noise": "BIGINT", "note": "VARCHAR"},
        "flights": {
            "Kind_source": "VARCHAR",
            'odd "name" [m/s]': "DOUBLE",
            "receivers": "BIGINT[]",
            "rules": "VARCHAR",
        },
    }
    assert [(f["rules"], f["receivers"], f["Kind_source"]) for f in flights(ds)] == [
        ("IFR", [1, 2], "mine"),
        ("VFR", [3], "mine"),
    ]
    assert ds.points().filter("note = 'touchdown'").aggregate("count(*)").fetchall() == [(1,)]
    assert "noise" not in ds.points("5s").columns


def test_folders_may_differ_in_extra_columns(tmp_path):
    write_points(tmp_path / "in" / "A" / "x.synthetic", track("aa", mark=1))
    write_points(tmp_path / "in" / "B" / "x.synthetic", track("bb", MARK=2.5, other="z"))
    ds = vz.import_tracks(tmp_path / "in", tmp_path / "out")
    assert [(f["track_key"], f["mark"], f["other"]) for f in flights(ds)] == [
        ("aa", 1.0, None),
        ("bb", 2.5, "z"),
    ]


def test_folders_with_types_that_do_not_go_together_are_refused(tmp_path):
    write_points(tmp_path / "in" / "A" / "x.synthetic", track("aa", mark=1))
    write_points(tmp_path / "in" / "B" / "x.synthetic", track("bb", mark={"a": 1}))
    with pytest.raises(vz.ReaderError, match="'mark' has types.*BIGINT, STRUCT"):
        vz.import_tracks(tmp_path / "in", tmp_path / "out")


def test_distance_without_a_previous_position_is_unknown():
    con = duckdb.connect()
    for macro in MACROS:
        con.execute(macro)
    far, none, same = con.execute(
        "SELECT distance_m(90, 0, -90, 0), distance_m(NULL, 0, 1, 1), distance_m(53.6, 10, 53.6, 10)"
    ).fetchall()[0]
    assert (far, none, same) == (pytest.approx(20_015_114, abs=1), None, 0)


# --- Folders, files, batches ------------------------------------------------------------------------------------


@pytest.mark.parametrize("failure", [vz.ReaderError("half of the archive is missing"), KeyboardInterrupt()])
def test_a_reader_that_fails_while_streaming_is_heard(tmp_path, monkeypatch, failure):
    def broken(self, inspection, options, ctx):
        points = pa.Table.from_pylist(track(), schema=POINT_SCHEMA)

        def batches():
            yield from points.to_batches()
            raise failure

        return TrackData(points=pa.RecordBatchReader.from_batches(points.schema, batches()))

    monkeypatch.setattr(SyntheticReader, "read", broken)
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    with pytest.raises(type(failure)) as caught:
        vz.import_tracks(file, tmp_path / "out")
    assert caught.value is failure


def reading(monkeypatch, points, extras=()):
    """Let the synthetic reader deliver ``points``, or what this function makes of its context."""

    def read(self, inspection, options, ctx):
        return TrackData(points=points(ctx) if callable(points) else points, extras=list(extras))

    monkeypatch.setattr(SyntheticReader, "read", read)


def test_batches_must_have_the_announced_columns(tmp_path, monkeypatch):
    """DuckDB reads them by position: swapped columns would be swapped values, and other types crash Python."""
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    rows = pa.Table.from_pylist(track(), schema=POINT_SCHEMA)
    swapped = rows.select(["track_key", "timestamp", "longitude", "latitude", *POINT_SCHEMA.names[4:]])
    for wrong, first in ((swapped, "'latitude'"), (rows.select(POINT_SCHEMA.names[::-1]), "'track_key'")):
        stream = pa.RecordBatchReader.from_batches(POINT_SCHEMA, iter(wrong.to_batches()))
        reading(monkeypatch, stream)
        with pytest.raises(vz.ReaderError, match=f"Expected was {first}.*but found was"):
            vz.import_tracks(file, tmp_path / "out")


@pytest.mark.parametrize(
    ("points", "extras", "message"),
    [
        (lambda ctx: [1, 2], [], "not list"),
        (lambda ctx: duckdb.connect().sql("SELECT 1 AS track_key"), [], "Use ctx.con"),
        (lambda ctx: pa.table({"track_key": ["a"]}), [], "did not deliver the columns timestamp"),
        (lambda ctx: points_with("altitude"), [], "'altitude', which is neither.*Did you mean 'altitude_m'"),
        (lambda ctx: points_with("Foo"), ["bar"], "did not deliver the columns bar"),
        (lambda ctx: points_with("Foo"), [], "'Foo', which is neither"),
    ],
)
def test_mistakes_of_a_reader_are_explained(tmp_path, monkeypatch, points, extras, message):
    reading(monkeypatch, points, extras)
    with pytest.raises(vz.ReaderError, match=message):
        vz.import_tracks(write_points(tmp_path / "in" / "a.synthetic", track()), tmp_path / "out")


def points_with(name):
    points = pa.Table.from_pylist(track(), schema=POINT_SCHEMA)
    return points.append_column(name, pa.array([1.5] * len(points)))


def test_a_reader_may_return_a_table(tmp_path, monkeypatch):
    reading(monkeypatch, points_with("Foo"), ["Foo"])
    ds = vz.import_tracks(write_points(tmp_path / "in" / "a.synthetic", track()), tmp_path / "out")
    assert flights(ds)[0]["Foo"] == 1.5


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda found: True, "inspect.. returned True"),
        (lambda found: replace(found, files=[]), "at least one Path"),
        (lambda found: replace(found, files=["a.synthetic"]), "at least one Path"),
        (lambda found: replace(found, licence="CC0"), "must be a Licence"),
    ],
)
def test_mistakes_in_an_inspection_are_explained(tmp_path, monkeypatch, change, message):
    original = SyntheticReader.inspect
    monkeypatch.setattr(SyntheticReader, "inspect", lambda *args: change(original(*args)))
    with pytest.raises(vz.ReaderError, match=message):
        vz.inspect(write_points(tmp_path / "in" / "a.synthetic", track()))


def test_an_installed_reader_that_cannot_be_loaded_does_not_disturb_the_others(tmp_path, monkeypatch):
    entry = EntryPoint("oldplugin", "no_such_module:Reader", "visualizair.trajectory_readers")
    monkeypatch.setattr(base, "entry_points", lambda group: [entry])
    base._installed.cache_clear()
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    try:
        with pytest.warns(UserWarning, match="oldplugin.*no_such_module"):
            assert vz.inspect(file).ready
        with pytest.raises(vz.ReaderError, match="installed, but cannot be loaded: ModuleNotFoundError"):
            vz.inspect(file, reader="oldplugin")
    finally:
        base._installed.cache_clear()


def test_notes_from_reading_are_kept(tmp_path, monkeypatch):
    original = SyntheticReader.read

    def read(self, inspection, options, ctx):
        ctx.note("2 files are damaged")
        return original(self, inspection, options, ctx)

    monkeypatch.setattr(SyntheticReader, "read", read)
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    ds = vz.import_tracks(file, tmp_path / "out")
    assert ds.manifest["sources"][0]["notes"] == ["2 files are damaged"]


def test_the_size_of_a_folder_is_that_of_its_files(tmp_path):
    write_points(tmp_path / "in" / "a.synthetic", track())
    (tmp_path / "in" / "deeper").mkdir()
    (tmp_path / "in" / "deeper" / "b").write_bytes(b"12345")
    assert run._size(tmp_path / "in") == run._size(tmp_path / "in" / "a.synthetic") + 5


def test_the_result_does_not_depend_on_batches_or_file_order(tmp_path, monkeypatch):
    rows = [
        row
        for i in range(40)
        for row in track(f"a{i:03}", start=i * 1000, seconds=300, lat=40 + i / 4, mark=i)
    ]
    for i, row in enumerate(rows):  # nothing but the track may decide which rows are worked on together
        row |= {"callsign": f"C{i // 90}", "squawk": f"{i // 70:04}", "source_flight": f"F{i // 150}"}
    first = write_points(tmp_path / "in" / "1.synthetic", rows[:5000])
    second = write_points(tmp_path / "in" / "2.synthetic", rows[4000:], stream=True)
    once = vz.import_tracks([first, second], tmp_path / "once")
    monkeypatch.setattr(run, "_batch_rows", lambda options: 1000)
    batches = []
    keep_rows = run.keep_rows
    monkeypatch.setattr(run, "keep_rows", lambda *args: batches.append(1) or keep_rows(*args))
    split = vz.import_tracks([second, first], tmp_path / "split", threads=2)
    assert len(batches) > 5
    for name in ("points", "points_5s", "points_30s", "flights", "coverage"):
        assert table(once.sql(f"FROM {name}")) == table(split.sql(f"FROM {name}"))


def test_odd_paths(tmp_path):
    folder = tmp_path / possible("it's [a] *folder?")
    file = write_points(folder / possible('day "1" [x].synthetic'), track())
    write_points(folder / "day x.synthetic", track("other"))
    ds = vz.import_tracks(file, folder / "out [1]")
    assert [f["track_key"] for f in flights(ds)] == ["aa0001"]
    assert vz.open(folder / "out [1]").points(start=T0).aggregate("count(*)").fetchall() == [(601,)]


def test_wildcards_and_finished_datasets_in_the_input_folder(tmp_path):
    write_points(tmp_path / "data" / "a1.synthetic", track("aa"))
    write_points(tmp_path / "data" / "b1.synthetic", track("bb"))
    ds = vz.import_tracks(str(tmp_path / "data" / "a*.synthetic"), tmp_path / "data" / "out")
    assert [f["track_key"] for f in flights(ds)] == ["aa"]
    ds = vz.import_tracks(tmp_path / "data", tmp_path / "data" / "out", overwrite=True)
    assert [f["track_key"] for f in flights(ds)] == ["aa", "bb"]
    with pytest.raises(vz.ReaderError, match="finished dataset"):
        vz.inspect(tmp_path / "data" / "out")
    with pytest.raises(vz.ReaderError, match="does not exist"):
        vz.inspect(tmp_path / "nothing*")


def test_nothing_is_replaced_by_accident(tmp_path):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    vz.import_tracks(file, tmp_path / "out")
    with pytest.raises(vz.ReaderError, match="already exists"):
        vz.import_tracks(file, tmp_path / "out")
    with pytest.raises(vz.ReaderError, match="not a visualizair dataset"):
        vz.import_tracks(file, tmp_path / "in", overwrite=True)
    assert file.exists()


def test_a_failed_import_leaves_the_old_dataset_and_no_rubbish(tmp_path, monkeypatch):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    vz.import_tracks(file, tmp_path / "out")

    def fail(*args):
        raise RuntimeError("disk full")

    monkeypatch.setattr(run.write, "write_flights", fail)
    for target, overwrite in (("out", True), ("new", False)):
        with pytest.raises(RuntimeError):
            vz.import_tracks(file, tmp_path / target, overwrite=overwrite)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in", "out"]
    assert len(flights(vz.open(tmp_path / "out"))) == 1


def test_input_inside_the_dataset_to_replace_is_not_deleted(tmp_path):
    ds = vz.import_tracks(write_points(tmp_path / "in" / "a.synthetic", track()), tmp_path / "out")
    file = write_points(ds.path / "mine.synthetic", track("mine"))
    with pytest.raises(vz.ReaderError, match="which would be replaced"):
        vz.import_tracks(file, ds.path, overwrite=True)
    assert file.exists()


@pytest.mark.parametrize("overwrite", [False, True])
def test_what_appears_at_the_target_during_the_import_is_not_deleted(tmp_path, overwrite):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    thesis = tmp_path / "out" / "thesis.txt"

    def appear(fraction, text):
        if text == "Checking the result":
            thesis.parent.mkdir()
            thesis.write_text("three years of work")

    with pytest.raises(vz.ReaderError, match="already exists|not a visualizair dataset"):
        vz.import_tracks(file, tmp_path / "out", overwrite=overwrite, progress=appear)
    assert thesis.read_text() == "three years of work"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in", "out"]


@pytest.mark.parametrize("failure", [OSError("no"), KeyboardInterrupt()])
def test_the_old_dataset_comes_back_if_the_new_one_cannot_take_its_place(tmp_path, monkeypatch, failure):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    vz.import_tracks(file, tmp_path / "out")
    rename = Path.rename

    def fail(self, target):
        if self.name == "dataset":
            raise failure
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(type(failure)):
        vz.import_tracks(file, tmp_path / "out", overwrite=True)
    assert len(flights(vz.open(tmp_path / "out"))) == 1
    rest = {p.name for p in tmp_path.iterdir()} - {"in", "out"}
    if isinstance(failure, KeyboardInterrupt):
        assert not rest
    else:  # nothing could be moved, so the finished one is where it was made
        (place,) = rest
        assert vz.open(tmp_path / place / "dataset").version


@pytest.mark.parametrize(
    ("error", "expected", "message"),
    [
        (
            duckdb.OutOfMemoryException("failed to allocate"),
            vz.ReaderError,
            "out of memory at 4GB. Raise memory_limit",
        ),
        (duckdb.IOException("Could not write: No space left on device"), OSError, "The disk with .* is full"),
        (duckdb.IOException("Could not read file"), OSError, "Reading or writing a file failed"),
        (duckdb.BinderException("our mistake"), duckdb.BinderException, "our mistake"),
    ],
)
def test_a_computer_that_is_too_small_is_explained(tmp_path, monkeypatch, error, expected, message):
    def fail(*args):
        raise error

    monkeypatch.setattr(run.limits, "_found", lambda: (8, 64_000_000_000))
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    for place in ("build_points", "keep_rows"):
        with monkeypatch.context() as patch, pytest.raises(expected, match=message):
            patch.setattr(run, place, fail)
            vz.import_tracks(file, tmp_path / "out")
    assert [p.name for p in tmp_path.iterdir()] == ["in"]


def test_the_number_of_threads_follows_the_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(run.limits, "processors", lambda: 4)
    for limit, threads in (("100MB", 1), ("1GB", 2), ("4GB", 4)):
        with run._connection(ImportOptions(memory_limit=limit), tmp_path) as con:
            assert con.execute("SELECT current_setting('threads')").fetchall() == [(threads,)]


@pytest.mark.parametrize(("there", "threads", "limit"), [(64, 8, "3.7 GiB"), (3, 3, "1.3 GiB")])
def test_the_memory_follows_the_computer_or_container(tmp_path, monkeypatch, there, threads, limit):
    monkeypatch.setattr(run.limits, "_found", lambda: (8, there * 1_000_000_000))
    monkeypatch.setattr(run.limits, "processors", lambda: 8)
    with run._connection(ImportOptions(), tmp_path) as con:
        found = con.execute("SELECT current_setting('threads'), current_setting('memory_limit')").fetchall()
    assert found == [(threads, limit)]


def test_the_folder_of_a_killed_import_is_mentioned(tmp_path):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    rest = tmp_path / ".out [1].import-abc"
    rest.mkdir()
    with pytest.warns(
        UserWarning, match="import-abc belongs to an import that is still running or was killed"
    ):
        vz.import_tracks(file, tmp_path / "out [1]")
    assert rest.exists()


@pytest.mark.parametrize(
    ("damage", "message"),
    [(b"PAR1 rubbish", "cannot be read back"), (b"flip", "cannot be read back"), (None, "0 rows instead of")],
)
def test_damaged_files_are_noticed_before_the_dataset_appears(tmp_path, monkeypatch, damage, message):
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    write = run.write.write_points

    def write_and_damage(con, staged, dataset, *args):
        write(con, staged, dataset, *args)
        (level,) = dataset.glob("points/*/5s.parquet")
        if damage == b"flip":  # the number of rows can still be read, one value cannot
            content = bytearray(level.read_bytes())
            place = pq.read_metadata(level).row_group(0).column(1).data_page_offset + 30
            content[place : place + 40] = bytes(40)
            level.write_bytes(content)
        elif damage:
            level.write_bytes(damage)
        else:
            pq.write_table(pq.read_table(level).slice(0, 0), level)

    monkeypatch.setattr(run.write, "write_points", write_and_damage)
    with pytest.raises(OSError, match=message):
        vz.import_tracks(file, tmp_path / "out")
    assert [p.name for p in tmp_path.iterdir()] == ["in"]


def test_open_questions_stop_the_import_until_they_are_answered(tmp_path):
    file = write_points(tmp_path / "a.synthetic", track(), ask=True)
    assert not vz.inspect(file).ready
    with pytest.raises(vz.OpenQuestions, match=r"units=\{'altitude': 'ft' or 'm'\}"):
        vz.import_tracks(file, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert vz.import_tracks(file, tmp_path / "out", units={"altitude": "m"}).manifest["options"]["units"] == {
        "altitude": "m"
    }


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"gap": 5}, "gap"),
        ({"area": (1, 2, 3)}, "four numbers"),
        ({"memory_limit": "lots"}, "4GB"),
        ({"start": "2030-01-01"}, "No usable positions.*outside time 601.*west, south, east, north"),
        ({"area": (53, 10, 54, 11)}, "No usable positions.*outside area 601"),
    ],
)
def test_wrong_options_are_explained(load, options, message):
    with pytest.raises(vz.ReaderError, match=message):
        load(track(), **options)


def test_a_reader_without_any_row_gives_the_same_message(tmp_path, monkeypatch):
    def read(self, inspection, options, ctx):
        ctx.count("row_without_time", 17)
        return TrackData(points=POINT_SCHEMA.empty_table())

    monkeypatch.setattr(SyntheticReader, "read", read)
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    with pytest.raises(vz.ReaderError, match="No usable positions.*row without time 17"):
        vz.import_tracks(file, tmp_path / "out")


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="the user may open every folder")
def test_a_folder_that_cannot_be_opened_is_named(tmp_path):
    write_points(tmp_path / "in" / "a.synthetic", track())
    closed = tmp_path / "in" / "closed"
    closed.mkdir(mode=0)
    with pytest.raises(vz.ReaderError, match="closed cannot be opened: Permission denied"):
        vz.inspect(tmp_path / "in")
    closed.chmod(0o700)


def test_coverage_shows_hours_without_data(load):
    ds = load(track() + track(start=3 * HOUR))
    assert [row["rows"] for row in table(ds.sql("FROM coverage"))] == [601, 0, 0, 601]


def test_the_manifest_says_what_was_done(load):
    ds = load(track(), source_name="My receiver", gap_s=300)
    manifest = json.loads((ds.path / "manifest.json").read_text())
    assert manifest["options"]["gap_s"] == 300
    assert manifest["counts"]["reported_by_reader"] == {"reader_said_hello": 1}
    assert manifest["rows"] == {"raw": 601, "5s": 121, "30s": 21}
    (source,) = manifest["sources"]
    assert (source["name"], source["licence"]["name"]) == ("My receiver", "CC0")
    assert source["columns"][0]["evidence"] == "written by the test"
    assert {file["path"]: (ds.path / file["path"]).stat().st_size for file in manifest["files"]} == {
        file["path"]: file["bytes"] for file in manifest["files"]
    }
    assert len(manifest["files"]) == 5
