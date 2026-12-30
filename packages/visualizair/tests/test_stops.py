"""The cut after a landing: what is a stop on the ground, and what only looks like one. All tracks are invented."""

import datetime as dt

import pytest
from conftest import DEGREE, T0, table, write_points

import visualizair as vz
from visualizair.ingest import run

MINUTE = 60
#: Above it, so that nothing depends on the ground being at 0 m.
FIELD_M = 40.0


def fly(*legs, start=0, key="aa0001", lat=53.0, lon=10.0, step=4, field=FIELD_M, **columns):
    """One aircraft that flies the ``legs`` north one after the other: (seconds, m/s, height at the end, other columns).

    Heights are above the field. A leg with ``lost=True`` passes, but nobody receives it.
    """
    rows, now, height = [], start, legs[0][2]
    for seconds, speed, end, *others in legs:
        extra = dict(others[0]) if others else {}
        lost, course = extra.pop("lost", False), extra.pop("course", 1)
        for i in range(0, seconds, step):
            if not lost:
                rows.append(
                    {
                        "track_key": key,
                        "timestamp": T0 + dt.timedelta(seconds=now + i),
                        "latitude": lat + course * speed * i * DEGREE,
                        "longitude": lon,
                        "icao24": key,
                        "altitude_m": field + height + (end - height) * i / seconds,
                        "groundspeed_ms": float(speed),
                        "on_ground": None,
                        **columns,
                        **extra,
                    }
                )
        now, height, lat = now + seconds, end, lat + course * speed * seconds * DEGREE
    return rows


#: Arrival and departure of a small aircraft, down to and up from the runway.
ARRIVAL = ((600, 50, 600), (180, 40, 0))
DEPARTURE = ((180, 40, 600), (600, 50, 600))
GROUND = {"on_ground": True, "altitude_m": None}
LOST = {"lost": True}


def flights(ds):
    return table(ds.sql("SELECT * FROM flights ORDER BY flight_id"))


def cuts(ds):
    return [flight["split_by"] for flight in flights(ds)]


def begins(ds):
    """The second at which each flight after the first begins."""
    return [(flight["start"] - T0).total_seconds() for flight in flights(ds)[1:]]


# --- Stops ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("columns", [GROUND, {}], ids=["with the flag", "without it"])
def test_taxiing_in_belongs_to_the_arrival_and_taxiing_out_to_the_departure(load, columns):
    rows = fly(
        *ARRIVAL,
        (120, 8, 0, columns),
        (600, 0, 0, columns),
        (240, 8, 0, columns),
        *DEPARTURE,
        callsign="SAME",
    )
    ds = load(rows)
    assert cuts(ds) == ["start", "stop"]
    # The aircraft stands from 900 to 1500 s, and the cut lies in the middle of it.
    assert begins(ds) == [pytest.approx(1200, abs=8)]


def test_the_cut_lies_in_the_longest_standstill(load):
    ground = (
        (120, 0, 0, GROUND),
        (60, 8, 0, GROUND),
        (900, 0, 0, GROUND),
        (60, 8, 0, GROUND),
        (180, 0, 0, GROUND),
    )
    ds = load(fly(*ARRIVAL, *ground, *DEPARTURE))
    assert cuts(ds) == ["start", "stop"]
    assert begins(ds) == [pytest.approx(780 + 120 + 60 + 450, abs=8)]


def test_a_hole_while_it_stands_is_where_the_cut_lies(load):
    """A transponder that is switched off at the gate and on again: the hole is the stop, not the waiting before it."""
    ground = ((300, 0, 0, GROUND), (400, 0, 0, LOST), (60, 0, 0, GROUND))
    ds = load(fly(*ARRIVAL, *ground, *DEPARTURE))
    assert cuts(ds) == ["start", "stop"]
    assert begins(ds) == [780 + 300 + 400]


def test_fast_taxiing_and_a_hop_do_not_make_two_stops(load):
    ground = (
        (200, 0, 0, GROUND),
        (20, 18, 0),
        (400, 0, 0, GROUND),
        (12, 18, 10),
        (12, 18, 0),
        (200, 0, 0, GROUND),
    )
    ds = load(fly(*ARRIVAL, *ground, *DEPARTURE))
    assert cuts(ds) == ["start", "stop"]
    assert begins(ds) == [pytest.approx(780 + 220 + 200, abs=8)]


@pytest.mark.parametrize("step", [1, 4, 30, 60])
@pytest.mark.parametrize("hold", [0, 40])
@pytest.mark.parametrize("columns", [GROUND, {"on_ground": True}, {"on_ground": True, "altitude_m": 0.0}])
def test_who_taxies_back_without_standing_has_landed_too(load, columns, hold, step):
    """Back along the runway to its beginning, as small aircraft do that train landings."""
    back = ((180, 7, 0, {"course": -1, **columns}), (hold, 0, 0, columns), (180, 7, 0, columns))
    ds = load(fly(*ARRIVAL, *back, *DEPARTURE, step=step, field=450.0))
    assert cuts(ds) == ["start", "stop"]
    # In the hold, or else in the middle of the taxiing. With a minute between the rows one minute is as good as another.
    assert begins(ds) == [pytest.approx(960 + hold / 2, abs=step + 1 if step < 60 else 180)]


def test_a_short_way_to_the_beginning_of_the_runway_is_no_stop(load):
    assert cuts(load(fly(*ARRIVAL, (80, 7, 0, GROUND), *DEPARTURE))) == ["start"]


def test_an_altitude_of_zero_on_the_ground_is_none(load):
    """Many sources write it wherever the airfield is. It must not look like somebody who flew far below the next stop."""
    zero = {"on_ground": True, "altitude_m": 0.0}
    rows = fly(
        *[*ARRIVAL, (400, 0, 0, zero)],
        *[*DEPARTURE, (300, 50, 600, {"course": -1}), (300, 50, 600, {"course": -1})],
        *[(180, 40, 0, {"course": -1}), (300, 0, 0, LOST), *DEPARTURE],
        field=1600.0,
    )
    assert cuts(load(rows)) == ["start", "stop", "stop"]


def test_a_landing_that_was_seen_counts_whatever_lies_below(load):
    """A pad on a hill, and then down into the valley."""
    down = ((60, 25, -250), (300, 45, -200), (600, 50, 300))
    hill = fly(*ARRIVAL, (300, 0, 0, GROUND), (60, 25, 60), *down, field=600.0)
    assert cuts(load(hill)) == ["start", "stop"]


def test_no_altitudes_while_it_stands(load):
    """And no on-ground flag either."""
    ds = load(fly(*ARRIVAL, (300, 0, 0, {"altitude_m": None}), *DEPARTURE))
    assert cuts(ds) == ["start", "stop"]


def test_the_way_to_the_gate_of_a_large_airport(load):
    """14 minutes, parts of them as fast as a slow flight, and no on-ground flag."""
    way = ((200, 8, 0), (120, 17, 0), (200, 8, 0), (120, 17, 0), (200, 8, 0))
    ds = load(fly(*ARRIVAL, *way, (1200, 0, 0), *way, *DEPARTURE))
    assert cuts(ds) == ["start", "stop"]


def test_every_stop_of_a_day_is_cut(load):
    turn = (*DEPARTURE, *ARRIVAL, (300, 0, 0, GROUND))
    ds = load(fly((300, 0, 0, GROUND), *turn, *turn, *turn))
    assert cuts(ds) == ["start", "stop", "stop"]


@pytest.mark.parametrize("low", [60, 150])
def test_a_gap_near_the_ground_is_a_stop(load, low):
    """Nothing is received on the ground, and nothing close to it: the usual case at small fields."""
    ds = load(fly((600, 50, 600), (150, 40, low), (300, 0, low, LOST), (150, 40, 600), (600, 50, 600)))
    assert cuts(ds) == ["start", "stop"]
    assert begins(ds) == [600 + 150 + 300]


@pytest.mark.parametrize("wrong_by", [-300, 300])
def test_pressure_altitudes_may_differ_from_the_ground(load, wrong_by):
    seen = fly(*ARRIVAL, (400, 0, 0), *DEPARTURE, field=wrong_by)
    unseen = fly(*ARRIVAL, (400, 0, 0, LOST), *DEPARTURE, field=wrong_by, key="bb0002")
    assert cuts(load(seen + unseen)) == ["start", "start", "stop", "stop"]


def test_a_change_of_pressure_during_the_stop_does_not_matter(load):
    """Three hours on the ground: the same runway is 80 m higher afterwards."""
    before = fly(*ARRIVAL, (60, 0, 0, GROUND))
    after = fly(
        (60, 0, 0, GROUND), *DEPARTURE, start=3 * 3600, lat=before[-1]["latitude"], field=FIELD_M + 80
    )
    assert cuts(load(before + after, gap_s=6 * 3600)) == ["start", "stop"]


@pytest.mark.parametrize("seconds, higher", [(1800, 10), (3 * 3600, 40)])
def test_the_pressure_changes_while_it_is_seen_standing(load, seconds, higher):
    """Without an on-ground flag this must not look like a helicopter that does not keep its height."""
    ds = load(fly(*ARRIVAL, (seconds, 0, higher), *DEPARTURE, step=10))
    assert cuts(ds) == ["start", "stop"]


def test_only_altitudes_from_satellites(load):
    rows = fly(*ARRIVAL, (400, 0, 0, LOST), *DEPARTURE)
    for row in rows:
        row["geoaltitude_m"], row["altitude_m"] = row["altitude_m"], None
    assert cuts(load(rows)) == ["start", "stop"]


def test_without_reported_speeds(load):
    rows = fly(*ARRIVAL, (400, 0, 0), *DEPARTURE, groundspeed_ms=None)
    assert cuts(load(rows)) == ["start", "stop"]


def test_a_helicopter_that_lands_beside_a_house_makes_two_flights(load):
    rows = fly(
        (300, 45, 300), (60, 20, 40), (20, 5, 0), (400, 0, 0), (20, 5, 40), (60, 20, 300), (300, 45, 300)
    )
    assert cuts(load(rows)) == ["start", "stop"]


# --- No stops ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "between",
    [
        [(30, 30, 0, GROUND)],
        [(30, 30, 0)],
        [(50, 30, 0, LOST)],
        [(20, 25, 0, GROUND), (60, 5, 0, GROUND), (20, 25, 0, GROUND)],  # a full stop, and off again
        [(60, 40, 15)],
        [(60, 40, 90), (60, 40, 90)],
    ],
    ids=["touch-and-go", "without the flag", "not received", "stop-and-go", "low pass", "go-around"],
)
def test_no_stop_no_cut(load, between):
    assert cuts(load(fly(*ARRIVAL, *between, *DEPARTURE))) == ["start"]


def test_circuits_with_touch_and_goes_stay_one_flight(load):
    circuit = ((60, 35, 250), (180, 45, 250), (90, 35, 0), (40, 30, 0, LOST))
    assert cuts(load(fly(*DEPARTURE, *ARRIVAL, *circuit * 6))) == ["start"]


@pytest.mark.parametrize(
    "legs",
    [
        # Level all the time, with holes.
        [(600, 50, 150), (400, 50, 150, LOST), (200, 50, 150), (300, 50, 150, LOST), (600, 50, 150)],
        # It went down to a low level before the first hole, and climbed after the last one, but flew the way between.
        [
            (300, 50, 800),
            (120, 50, 150),
            (400, 50, 150, LOST),
            (200, 50, 150),
            (300, 50, 150, LOST),
            (300, 50, 900),
        ],
        # It circled in the holes, and was seen flying level between them.
        [
            *[(300, 40, 800), (120, 40, 150), (200, 40, 150, LOST), (200, 40, 150, LOST | {"course": -1})],
            *[(100, 40, 150), (200, 40, 150, LOST), (200, 40, 150, LOST | {"course": -1}), (300, 40, 900)],
        ],
        # Lost while level, and found again while level.
        [
            *[(300, 40, 800), (100, 40, 150), (300, 40, 150), (200, 40, 150, LOST)],
            *[(200, 40, 150, LOST | {"course": -1}), (300, 40, 150), (300, 40, 900)],
        ],
        # The hole begins and ends high above the lowest place where it was seen nearby.
        [
            *[(300, 40, 700), (100, 10, 50), (100, 10, 500), (60, 40, 300), (100, 20, 300, LOST)],
            *[(100, 20, 300, LOST | {"course": -1}), (60, 40, 600), (300, 40, 900)],
        ],
        # Lost low and found again low, but far away.
        [(300, 60, 900), (100, 40, 150), (500, 20, 150, LOST), (100, 40, 900), (300, 60, 900)],
        # Lost and found at one place, but it only came down by 80 m.
        [(300, 40, 230), (60, 40, 150), (400, 1, 150, LOST), (60, 40, 230), (300, 40, 230)],
        # Further apart, and it came down by 120 m.
        [(300, 40, 270), (60, 40, 150), (400, 10, 150, LOST), (60, 40, 270), (300, 40, 270)],
        # A jet that crosses low.
        [(300, 120, 3000), (300, 110, 300), (500, 10, 300, LOST), (300, 110, 3000)],
        # Found again much higher: it climbed in the hole.
        [(300, 40, 900), (100, 40, 150), (400, 5, 450, LOST), (100, 40, 900), (300, 40, 900)],
        # It flies low for a long time, and is lost for a while in the middle of it.
        [
            *[(300, 40, 700), (100, 40, 150), (900, 40, 150), (100, 40, 120), (120, 40, 120, LOST)],
            *[
                (120, 40, 120, LOST | {"course": -1}),
                (100, 40, 150),
                (900, 40, 150),
                (100, 40, 700),
                (300, 40, 700),
            ],
        ],
    ],
    ids=[
        *("level", "went on", "level between two holes", "level at both ends", "was lower"),
        *(
            "far away",
            "hardly lower",
            "not low enough for the distance",
            "a jet",
            "found higher",
            "low for long",
        ),
    ],
)
def test_bad_reception_at_low_altitude_is_no_stop(load, legs):
    assert cuts(load(fly(*legs))) == ["start"]


def test_a_helicopter_that_hovers_in_the_air_is_still_flying(load):
    """It keeps its height only roughly, and drifts. It also flew lower near the same place."""

    def hover(height, seconds):
        return [
            (20, 1, height + (6 if i % 2 else -6), {"course": 1 if i % 4 < 2 else -1})
            for i in range(seconds // 20)
        ]

    high = fly((300, 45, 400), (60, 25, 200), *hover(200, 400), (60, 25, 400), (300, 45, 400), step=2)
    drifts = fly(
        *[(300, 45, 400), (60, 25, 200), (400, 2, 200), (60, 25, 400), (300, 45, 400)], key="bb0002", lon=11.0
    )
    lower = fly(
        *[(300, 45, 400), (60, 25, 200), (400, 0, 200), (30, 20, 50), (60, 25, 400), (300, 45, 400)],
        key="cc0003",
        lon=12.0,
    )
    assert cuts(load(high + drifts + lower)) == ["start"] * 3


def test_a_ground_flag_in_slow_flight_is_no_stop(load):
    """Gliders and helicopters send it below some speed, wherever they are."""
    slow = [(60, 20, 500, {"on_ground": True}), (60, 12, 480, {"on_ground": True})] * 4
    slow.insert(4, (12, 1, 480, {"on_ground": True}))  # against the wind
    assert cuts(load(fly((600, 30, 900), (100, 30, 500), *slow, (200, 30, 900), (600, 30, 900)))) == ["start"]


def test_gliders_and_balloons_stay_one_flight(load):
    climb = [(20, 24, 0, {"course": 1 if i % 2 else -1}) for i in range(30)]
    circling = [(s, v, 500 + 20 * i, extra) for i, (s, v, _, extra) in enumerate(climb)]
    glider = fly((100, 30, 400), (400, 30, 900), (300, 28, 500), *circling, (400, 30, 500), (100, 30, 0))
    # Down to the trees and up again with the wind, at 3 m/s, and once without wind.
    heights = [300, 40, 250, 60, 400, 0]
    balloon = fly(*[(400, 0 if i == 2 else 3, h) for i, h in enumerate(heights)], key="bb0002", lon=11.0)
    fast = fly(*[(400, 16, h) for h in heights], key="cc0003", lon=12.0)
    assert cuts(load(glider + balloon + fast)) == ["start"] * 3


def test_the_ground_before_the_first_departure_and_after_the_last_landing_is_not_cut(load):
    """Waiting, fast taxiing and holes there belong to the only flight there is."""
    ground = (
        (400, 0, 0, GROUND),
        (30, 18, 0),
        (300, 0, 0, GROUND),
        (20, 18, 25),
        (20, 18, 0),
        (600, 0, 0, GROUND),
        (300, 0, 0, LOST),
        (60, 0, 0, GROUND),
    )
    ds = load(fly(*ground, *DEPARTURE, *ARRIVAL, *ground))
    assert cuts(ds) == ["start"]


# --- The option, and what others say ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stands", "options", "expected"),
    [
        (60, {}, 1),
        (180, {}, 2),
        (180, {"stop_s": 300}, 1),
        (400, {"stop_s": 300}, 2),
        (60, {"stop_s": 45}, 2),
        (3000, {"stop_s": 0}, 1),
    ],
)
@pytest.mark.parametrize("columns", [GROUND, {}, LOST], ids=["ground", "still", "gap"])
def test_how_long_a_stop_is(load, stands, options, expected, columns):
    ds = load(fly(*ARRIVAL, (stands, 0, 0, columns), *DEPARTURE), gap_s=2 * 3600, **options)
    assert len(cuts(ds)) == expected


def test_a_slow_gap_keeps_its_own_rule(load):
    ds = load(fly(*ARRIVAL, (20 * MINUTE, 0, 0, LOST), *DEPARTURE))
    assert cuts(ds) == ["start", "gap"]


STOPS = (*ARRIVAL, (400, 0, 0, GROUND), *DEPARTURE)


def test_flight_keys_of_the_source_win(load, tmp_path):
    """Somebody has already said what a flight is: nothing is cut, neither where all rows have a key nor where some do."""
    whole = fly(*STOPS, source_flight="A")
    some = fly(*STOPS, key="bb0002", lon=11.0)
    for row in some[:20]:
        row["source_flight"] = "B"
    two = fly(*STOPS, key="cc0003", lon=12.0)
    for i, row in enumerate(two):
        row["source_flight"] = "C1" if i < 100 else "C2"
    without = fly(*STOPS, key="dd0004", lon=13.0)
    file = write_points(tmp_path / "in" / "day.synthetic", whole + some + two + without)
    new, old = (vz.import_tracks(file, tmp_path / f"out{s}", stop_s=s) for s in (120, 0))
    keyed = "SELECT * EXCLUDE (flight_id) FROM flights WHERE track_key < 'dd' ORDER BY track_key, start"
    assert table(new.sql(keyed)) == table(old.sql(keyed))
    assert [(f["track_key"][:2], f["split_by"]) for f in flights(new)] == [
        *[("aa", "start"), ("bb", "start"), ("cc", "start"), ("dd", "start")],
        *[("cc", "source_flight"), ("dd", "stop")],
    ]


@pytest.mark.parametrize("format", ["parquet", "csv"])
@pytest.mark.parametrize("stop_s", [0, 120])
def test_export_and_import_again_gives_the_same_flights(load, tmp_path, format, stop_s):
    first = load(fly(*STOPS) + fly(*STOPS, key="bb0002", lon=11.0), stop_s=stop_s)
    vz.export(first, tmp_path / "export", format=format)
    again = vz.import_tracks(tmp_path / "export", tmp_path / "again")
    columns = 'SELECT track_key, start, "end", n_points_raw FROM flights ORDER BY flight_id'
    assert table(again.sql(columns)) == table(first.sql(columns))
    assert len(flights(again)) == (4 if stop_s else 2)


def test_the_cut_does_not_depend_on_what_else_is_imported(tmp_path, monkeypatch):
    """Neither on other aircraft and days, nor on the batches that are worked on together."""
    write_points(tmp_path / "1.synthetic", fly(*STOPS))
    lower = fly(*STOPS, start=24 * 3600, field=-500)
    write_points(tmp_path / "2.synthetic", lower + fly(*STOPS, key="bb0002", lon=11.0))
    alone = vz.import_tracks(tmp_path / "1.synthetic", tmp_path / "alone")
    monkeypatch.setattr(run, "_batch_rows", lambda options: 1000)
    both = vz.import_tracks([tmp_path / "1.synthetic", tmp_path / "2.synthetic"], tmp_path / "both")
    columns = (
        "SELECT start, \"end\", split_by, n_points_raw FROM flights WHERE track_key = 'aa0001' ORDER BY start"
    )
    assert table(both.sql(columns))[:2] == table(alone.sql(columns))
    assert cuts(both) == ["start", "start", "stop", "stop", "max_gap", "stop"]


def test_wrong_rows_neither_make_nor_hide_a_stop(load):
    rows = fly(*STOPS)
    middle = 780 // 4 + 30
    rows[middle]["latitude"] += 1.5
    rows[middle + 5] |= {"altitude_m": 12_000.0, "on_ground": None}
    flight = fly((1200, 50, 600), key="bb0002", lon=11.0)
    flight[100] |= {"altitude_m": FIELD_M, "groundspeed_ms": 0.0}
    assert cuts(load(rows + flight)) == ["start", "start", "stop"]


def test_the_manifest_and_the_command_name_the_cut(load):
    counts = load(fly(*STOPS)).manifest["counts"]["flights"]
    assert counts["split_by"] == {"start": 1, "stop": 1}
