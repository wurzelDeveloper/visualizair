"""The attributes ``airports.runways``: made-up landings and take-offs on real runways.

Real tracks were compared outside of the tests, because they cannot be in the repository; see the notes of the attributes.
"""

import datetime as dt
import math

import duckdb
import pytest
from conftest import DEGREE, T0, track

import visualizair as vz
from visualizair.airports import RUNWAYS

STEP = 4


def runway(airport: str, name: str) -> dict:
    found = duckdb.sql(f"FROM '{RUNWAYS}' WHERE airport = $1 AND runway = $2", params=[airport, name])
    return found.to_arrow_table().to_pylist()[0]


def flight(key: str, start: float, airport: str, name: str, *corners, **columns) -> list[dict]:
    """Straight lines between ``(seconds, metres beyond the threshold, metres to the right of the middle, metres above it)``.
    Height 0 is on the ground."""
    strip = runway(airport, name)
    course = math.radians(strip["heading"])
    rows = []
    for (t0, x0, y0, h0), (t1, x1, y1, h1) in zip(corners, corners[1:], strict=False):
        direction = (strip["heading"] + math.degrees(math.atan2(y1 - y0, x1 - x0))) % 360
        for second in range(t0, t1, STEP):
            share = (second - t0) / (t1 - t0)
            along, right = x0 + (x1 - x0) * share, y0 + (y1 - y0) * share
            north = along * math.cos(course) - right * math.sin(course)
            east = along * math.sin(course) + right * math.cos(course)
            height = h0 + (h1 - h0) * share
            narrow = math.cos(math.radians(strip["latitude"]))
            rows.append(
                {
                    "track_key": key,
                    "icao24": key,
                    "timestamp": T0 + dt.timedelta(seconds=start + second),
                    "latitude": strip["latitude"] + north * DEGREE,
                    "longitude": strip["longitude"] + east * DEGREE / narrow,
                    "altitude_m": strip["elevation_m"] + height,
                    "groundspeed_ms": math.hypot(x1 - x0, y1 - y0) / (t1 - t0),
                    "track": direction,
                    "on_ground": h0 == h1 == 0,
                    **columns,
                }
            )
    return rows


#: From 16 km before the threshold, which is passed after 200 s, in 15 m.
FINAL = ((0, -16_000, 0, 815), (200, 0, 0, 15))
LANDING = (*FINAL, (206, 420, 0, 0), (246, 1900, 0, 0), (300, 1950, 200, 0))
#: Lift-off after 40 s, 1,500 m beyond the threshold.
ROLL = ((0, 0, 0, 0), (20, 400, 0, 0), (40, 1500, 0, 0))
TAKE_OFF = (*ROLL, (240, 17_500, 0, 2000))


def until(corners, metres: float) -> tuple:
    """Cut off where this place before the threshold is reached."""
    (t0, x0, y0, h0), (t1, x1, y1, h1) = corners[:2]
    share = (metres - x0) / (x1 - x0)
    return corners[0], (round(t0 + (t1 - t0) * share), metres, y0 + (y1 - y0) * share, h0 + (h1 - h0) * share)


@pytest.fixture
def found(load):
    """``found(rows, ...)``: movement, airport and runway of each row, and the whole result."""

    def run(*flights, **options):
        # Two aircraft high above the sea, so that no end of the others is at the edge of the data.
        far = [
            track(key, -900, 9000, lat=lat, lon=lon, altitude=10_000, step=5)
            for key, lat, lon in (("ffff01", 54.6, 2.0), ("ffff02", 40.0, 20.0))
        ]
        ds = load([row for rows in (*far, *flights) for row in rows], overwrite=True, **options)
        table = vz.attributes("airports.runways", ds).arrow.to_pylist()
        return [(row["movement"], row["airport"], row["runway"]) for row in table], table, ds

    return run


@pytest.mark.parametrize(
    ("airport", "name"),
    [
        *(("EDDF", name) for name in ("25L", "25C", "25R", "07L", "07C", "07R")),
        *(("EDDM", "26L"), ("EDDL", "05R"), ("EDDB", "24R"), ("EDDK", "13R"), ("EDDK", "31L")),
        *(("EDDH", name) for name in ("23", "33", "05", "15")),  # these cross each other
    ],
)
def test_a_landing_and_a_take_off_on_each_of_several_runways(found, airport, name):
    rows = flight("aa0001", 0, airport, name, *LANDING), flight("aa0002", 900, airport, name, *TAKE_OFF)
    kinds, table, _ = found(*rows)
    assert kinds == [("landing", airport, name), ("take-off", airport, name)]
    assert [row["evidence"] for row in table] == ["on the runway"] * 2
    landing, take_off = (row["time"] for row in table)
    assert abs((landing - T0).total_seconds() - 200) < 1
    assert abs((take_off - T0).total_seconds() - 940) < 5


@pytest.mark.parametrize("metres", [-1000, -3000])
@pytest.mark.parametrize(
    ("airport", "name"), [("EDDF", "25L"), ("EDDF", "25C"), ("EDDM", "08R"), ("EDDH", "33")]
)
def test_an_approach_that_is_not_seen_to_the_end(found, airport, name, metres):
    kinds, table, _ = found(flight("aa0001", 0, airport, name, *until(FINAL, metres)))
    assert kinds == [("landing", airport, name)]
    assert table[0]["evidence"] == "in line with it"
    assert abs((table[0]["time"] - T0).total_seconds() - 200) < 3


def test_a_take_off_that_is_first_seen_in_the_air(found):
    climb = ((0, 4500, 0, 300), (200, 20_500, 0, 2300))
    kinds, table, _ = found(flight("aa0001", 0, "EDDM", "26L", *climb))
    assert kinds == [("take-off", "EDDM", "26L")]
    assert -45 < (table[0]["time"] - T0).total_seconds() < -15  # 300 m higher than at lift-off


def test_the_height_of_an_approach_can_be_off_by_the_weather(found):
    """200 m too high, as pressure altitude can be. Another aircraft sends the altitude of GPS too, and shows it."""
    rows = flight("aa0001", 0, "EDDH", "23", *LANDING)
    for row in rows:
        row["altitude_m"] += 200
    other = flight("aa0002", 0, "EDDH", "23", (0, -20_000, 2000, 500), (300, 5000, 2000, 500))
    for row in other:
        row["geoaltitude_m"], row["altitude_m"] = row["altitude_m"], row["altitude_m"] + 200
    in_the_air = [row for row in rows if not row["on_ground"]]
    assert found(in_the_air, other)[0] == [("landing", "EDDH", "23")]


def test_between_two_parallel_runways_there_is_no_answer(found):
    """25L and 25C of Frankfurt are 518 m apart."""
    beside = [(t, x, 259, h) for t, x, _, h in until(FINAL, -1500)]
    kinds, table, ds = found(flight("aa0001", 0, "EDDF", "25L", *beside))
    assert kinds == [("landing", "EDDF", None)]
    assert table[0]["evidence"] == "no clear runway"
    assert abs((table[0]["time"] - T0).total_seconds() - 180) < 30  # the last contact
    assert vz.run("airports.movements", ds).facts["Arrivals observed"] == 1


def test_who_taxis_back_on_the_runway_has_landed_in_the_other_direction(found):
    back = ((206, 420, 0, 0), (236, 1500, 0, 0), (300, 1500, 1, 0), (370, 100, 1, 0), (400, 90, 200, 0))
    assert found(flight("aa0001", 0, "EDDH", "23", *FINAL, *back))[0] == [("landing", "EDDH", "23")]


def test_a_low_pass_and_a_touch_and_go_are_no_landings(found):
    low = (*FINAL, (230, 2400, 0, 15), (430, 18_000, 0, 1500))
    touch = (*FINAL, (206, 420, 0, 0), (226, 1800, 0, 0), (430, 18_000, 0, 1500))
    assert (
        found(flight("aa0001", 0, "EDDH", "23", *low), flight("aa0002", 900, "EDDH", "23", *touch))[0] == []
    )


def test_the_times_of_circuits_are_not_those_of_the_laps_beside_them(found):
    """Take-off after 40 s, two touch-and-goes, landing after 760 s. The runway is the same each time, four minutes apart."""

    def lap(
        start,
    ):  # from lift-off 1,500 m beyond the threshold until just before the wheels touch 300 m beyond it
        return (
            *((start, 1500, 0, 0), (start + 50, 4000, 0, 200), (start + 70, 4000, -1200, 270)),
            *((start + 160, -1500, -1200, 270), (start + 190, -1500, 0, 100), (start + 220, 300, 0, 2)),
            (start + 224, 450, 0, 0),
        )

    flown = (*ROLL, *lap(40)[1:], (280, 1500, 0, 0), *lap(280)[1:], (520, 1500, 0, 0), *lap(520)[1:])
    corners = (*flown, (770, 1300, 0, 0), (800, 1310, 200, 0))
    kinds, table, _ = found(flight("aa0001", 0, "EDHL", "25", *corners))
    assert kinds == [("take-off", "EDHL", "25"), ("landing", "EDHL", "25")]
    take_off, landing = ((row["time"] - T0).total_seconds() for row in table)
    assert abs(take_off - 40) < 8
    assert abs(landing - 735) < 4  # over the threshold


def test_a_turn_right_after_the_take_off(found):
    """Weeze has one runway, so one point near its end is enough. With several, such a turn can lead anywhere."""
    turn = ((0, 2600, 0, 120), (4, 2900, 20, 160), (60, 6000, 3500, 700), (240, 6500, 18_000, 2500))
    assert found(flight("aa0001", 0, "EDLV", "27", *turn))[0] == [("take-off", "EDLV", "27")]
    assert found(flight("aa0001", 0, "LSZH", "32", *turn))[0] == [("take-off", "LSZH", None)]


def test_a_turn_onto_the_line_of_another_runway(found):
    """After 32 of Zurich many turn by 15 degrees, and then fly nearly along the line of 34."""
    turn = (
        *((0, 5000, 100, 430), (10, 5850, 250, 540), (60, 10_000, 1380, 1000)),
        (240, 14_000, 16_000, 2500),
    )
    assert found(flight("aa0001", 0, "LSZH", "32", *turn))[0] == [("take-off", "LSZH", None)]


def test_taxiing_along_another_runway_is_no_proof_of_landing_on_it(found):
    """As seen at Cologne: 31R until just before its threshold, nothing for two minutes, then 24 as the way to the apron."""
    approach = flight("aa0001", 0, "EDDK", "31R", *until(FINAL, -200))
    taxi = ((310, 900, 1, 0), (370, 1920, 1, 0), (400, 1950, 200, 0))
    assert found(approach, flight("aa0001", 0, "EDDK", "24", *taxi))[0] == [("landing", "EDDK", None)]
    # The same speed is proof enough of a slow landing for which nothing else speaks.
    slow = (*until(FINAL, -200), (206, 300, 0, 0), (266, 1320, 0, 0), (290, 1330, 200, 0))
    assert found(flight("aa0001", 0, "EDDK", "24", *slow))[0] == [("landing", "EDDK", "24")]


def test_of_two_strips_side_by_side_the_nearer_one_counts(found):
    """At Pribram a grass strip lies 40 m beside the runway, and its beginning is 640 m further. Who is over the end of the
    runway, 5 m beside its middle, is over the grass too."""
    climb = ((0, 1230, 5, 40), (16, 1870, 5, 110), (90, 4830, 5, 500))
    kinds, _, _ = found(flight("aa0001", 0, "LKPM", "24L", *climb))
    assert kinds == [("take-off", "LKPM", "24L")]


def test_a_source_without_speed_and_course(found):
    rows = [
        row | {"groundspeed_ms": None, "track": None, "on_ground": None}
        for row in flight("aa0001", 0, "EDDH", "23", *LANDING)
    ]
    assert found(rows)[0] == [("landing", "EDDH", "23")]


def test_a_flight_can_land_twice(found):
    """With a stop of ten minutes in between, during which nothing is received."""
    first = flight("aa0001", 0, "EDDH", "23", *LANDING)
    again = flight("aa0001", 700, "EDDH", "33", *TAKE_OFF)
    kinds, table, _ = found(first, again)
    assert kinds == [("landing", "EDDH", "23"), ("take-off", "EDDH", "33")]


def test_airfields_without_known_runways_are_told(found, capsys):
    from visualizair import cli

    strip = runway("EDDH", "23")
    (key, latitude, longitude, elevation), *_ = duckdb.sql(f"""
        SELECT airport, latitude, longitude, elevation_m FROM '{RUNWAYS.with_name("airports.parquet")}'
        WHERE airport = 'EDKB'""").fetchall()
    assert duckdb.sql(f"SELECT count(*) FROM '{RUNWAYS}' WHERE airport = '{key}'").fetchall() == [(0,)]
    rows = flight("aa0001", 0, "EDDH", "23", *LANDING)
    for row in rows:
        row["latitude"] += latitude - strip["latitude"]
        row["longitude"] += longitude - strip["longitude"]
        row["altitude_m"] += elevation - strip["elevation_m"]
    kinds, _, ds = found(rows)
    assert kinds == [("landing", "EDKB", None)]
    assert cli.main(["attributes", "airports.runways", str(ds.path)]) == 0
    printed = capsys.readouterr().out
    assert "1 of the landings and 0 of the take-offs have no runway here, 1 of them at heliports" in printed


def test_filters_by_runway(found):
    """One row has to meet the whole condition: nobody who landed on 23 and took off from 33 has landed on 33."""
    both = flight("aa0001", 0, "EDDH", "23", *LANDING) + flight("aa0001", 700, "EDDH", "33", *TAKE_OFF)
    # It is on the ground for almost seven minutes, and would be two flights otherwise.
    _, _, ds = found(both, flight("aa0002", 1500, "EDDH", "33", *LANDING), stop_s=0)

    def flights(condition):
        scope = vz.Scope(attributes={"airports.runways": condition})
        result = vz.run("airports.movements", ds, scope=scope)
        return sorted({row["flight_id"] % 10 for row in result.table("movements").arrow.to_pylist()})

    everybody = flights("airport = 'EDDH'")
    assert len(everybody) == 2
    assert flights("movement = 'landing' AND runway = '33'") == [everybody[1]]
    assert flights("runway = '33'") == everybody
    assert flights("runway = '05'") == flights(None) == []


def test_only_landings_at_the_chosen_times_count(found):
    """aa0001 lands on 23 at 10:03:20 and departs 15 minutes later: it is there, but does not land in that time."""
    _, table, ds = found(
        flight("aa0001", 0, "EDDH", "23", *LANDING) + flight("aa0001", 900, "EDDH", "33", *TAKE_OFF)
    )
    landing = table[0]["time"]

    def arrivals(**times):
        scope = vz.Scope(attributes={"airports.runways": "movement = 'landing' AND runway = '23'"}, **times)
        result = vz.run("airports.movements", ds, scope=scope)
        return result.origin["flights"]

    minute = dt.timedelta(minutes=1)
    assert arrivals() == arrivals(end=landing + minute) == arrivals(start=landing) == 1
    assert arrivals(start=landing + minute) == 0
    assert arrivals(recurring=vz.Recurring(start="10:00", end="10:05")) == 1
    assert arrivals(recurring=vz.Recurring(start="10:05", end="11:00")) == 0
