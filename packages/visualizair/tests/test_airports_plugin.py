"""The bundled plugin ``airports``: made-up flights at real airports, each a case that is easy to get wrong."""

import datetime as dt
import math

import pytest
from conftest import DEGREE, T0

import visualizair as vz

#: Latitude, longitude, elevation. Pasewalk has no other airport within 40 km; Jenec is a grass strip beside Prague.
MUNICH = (48.3538, 11.7861, 453.0)
PRAGUE = (50.1009, 14.2599, 380.0)
JENEC = (50.0825, 14.2228, 379.0)
PASEWALK = (53.5053, 13.9483, 22.0)
#: Two heliports: DE-0496 at a hospital 4.4 km from the middle of Hamburg's airport, and LOSJ with no airfield near it.
HOSPITAL = (53.5915, 9.9740, 61.0)
VALLEY = (47.3941, 13.2215, 550.0)
TOUCH = "touch-and-go or low pass"


def flight(key, start, *corners, field=MUNICH, **columns) -> list[dict]:
    """Straight lines with a row every 5 s between corners ``(seconds, km north of the field, metres above it)``. Height
    0 is on the ground. ``start`` is in seconds after ``T0``."""
    latitude, longitude, elevation = field
    rows = []
    for (t1, north1, height1), (t2, north2, height2) in zip(corners, corners[1:], strict=False):
        for t in range(t1, t2 if (t2, north2, height2) != corners[-1] else t2 + 5, 5):
            share = (t - t1) / (t2 - t1)
            height = height1 + (height2 - height1) * share
            rows.append(
                {
                    "track_key": key,
                    "icao24": key,
                    "timestamp": T0 + dt.timedelta(seconds=start + t),
                    "latitude": latitude + 1000 * (north1 + (north2 - north1) * share) * DEGREE,
                    "longitude": longitude,
                    "altitude_m": elevation + height,
                    "groundspeed_ms": 1000 * abs(north2 - north1) / (t2 - t1),
                    "track": 0.0 if north2 >= north1 else 180.0,
                    "on_ground": height == 0,
                    **columns,
                }
            )
    return rows


#: Comes from the south and lands. 12 km and 700 m of descent before it stops.
LANDING = ((0, -20, 1100), (240, -2, 100), (270, 0, 0), (330, 1, 0))
TAKE_OFF = ((0, -1, 0), (60, 0, 0), (90, 2, 100), (330, 20, 1100))


@pytest.fixture
def movements(load):
    """``movements(rows, ...)``: the movements found, as (airport, movement, evidence), and the result itself."""

    def run(*flights, scope=None, area=None, **params):
        # Two aircraft high above the sea, so that no end of the others is at the edge of the data.
        far = [
            flight(key, -900, (0, 0, 10_000), (9000, 900, 10_000), field=(lat, lon, 0))
            for key, lat, lon in (("ffff01", 54.6, 2.0), ("ffff02", 40.0, 20.0))
        ]
        options = {"area": area} if area else {}
        ds = load([row for rows in (*far, *flights) for row in rows], overwrite=True, **options)
        result = vz.run("airports.movements", ds, scope=scope, **params)
        rows = result.table("movements").arrow.to_pylist()
        return [(row["airport"], row["movement"], row["evidence"]) for row in rows], result

    return run


def test_a_landing_and_a_take_off(movements):
    found, result = movements(flight("aa0001", 0, *LANDING), flight("aa0002", 600, *TAKE_OFF))
    assert found == [("EDDM", "arrival", "observed"), ("EDDM", "departure", "observed")]
    (airport,) = result.table("airports").arrow.to_pylist()
    assert (airport["total"], airport["arrivals_observed"], airport["departures_observed"]) == (2, 1, 1)
    # The panel shows about three columns without scrolling.
    assert list(airport)[:3] == ["airport", "arrivals", "departures"]
    assert (airport["arrivals"], airport["departures"]) == (1, 1)
    assert result.facts["Arrivals observed"] == result.facts["Departures observed"] == 1
    arrival, departure = result.table("movements").arrow["time"].to_pylist()
    assert T0 + dt.timedelta(seconds=210) < arrival < T0 + dt.timedelta(seconds=270)
    assert T0 + dt.timedelta(seconds=690) <= departure < T0 + dt.timedelta(seconds=720)


def test_a_track_that_ends_low_in_front_of_an_airport_is_inferred(movements):
    """Cut 3 to 6 km before the runway, as where the ground hides aircraft from the receivers."""
    approach = [row for row in flight("aa0001", 0, *LANDING) if row["altitude_m"] > 453 + 300]
    climb = [row for row in flight("aa0002", 600, *TAKE_OFF) if row["altitude_m"] > 453 + 300]
    found, result = movements(approach, climb)
    assert found == [("EDDM", "arrival", "inferred"), ("EDDM", "departure", "inferred")]
    assert result.facts["Arrivals inferred"] == result.facts["Departures inferred"] == 1
    assert result.facts["Arrivals observed"] == 0


@pytest.mark.parametrize(
    ("why", "corners"),
    [
        ("level", ((0, -20, 400), (300, -4, 400))),
        ("too high", ((0, -40, 3000), (300, -10, 1200))),
        ("too far away", ((0, -60, 1500), (300, -30, 500))),
        ("climbs away from the airport as it ends", ((0, 5, 200), (300, 25, 1500))),
    ],
)
def test_other_ends_in_the_air_are_not_arrivals(movements, why, corners):
    found, result = movements(flight("aa0001", 0, *corners))
    assert ("EDDM", "arrival", "inferred") not in found
    assert "in the air near no fitting airport" in result.notes[1]


@pytest.mark.parametrize("direction", [1, -1])
def test_of_two_airfields_with_as_many_points_the_nearer_one_counts(movements, direction):
    """DE-0478 lies 500 m south-west of EDTN. Without a rule, the table changed from run to run."""
    teck = (48.612778, 9.477222, 370.0)
    way = flight("aa0001", 0, (0, -direction * 20, 500), (200, direction * 20, 500), field=teck)
    low = [
        {
            **way[0],
            "timestamp": T0 + dt.timedelta(seconds=second),
            "latitude": teck[0] + km * 1000 * DEGREE,
            "altitude_m": teck[2] + 100,
        }
        for second, km in zip((95, 100), (-0.9, 0.1)[::direction], strict=True)
    ]
    rows = [*(row for row in way if abs((row["timestamp"] - T0).total_seconds() - 97.5) > 40), *low]
    assert movements(rows)[0] == [("EDTN", TOUCH, "observed")]


def test_small_airfields_need_a_lower_end(movements):
    """At 450 m most aircraft near a small airfield fly on; at a large airport they land."""

    def cut(field, height):
        corners = ((0, -20, 1100), (240, -2, 100))
        elevation = field[2]
        return [
            row
            for row in flight(f"aa{height:04d}", 0, *corners, field=field)
            if row["altitude_m"] > elevation + height
        ]

    assert movements(cut(PASEWALK, 450))[0] == []


def test_small_airfields_can_be_inferred_from_low_ends(movements):
    rows = flight("aa0001", 0, (0, -20, 1100), (240, -2, 160), field=PASEWALK)
    assert movements(rows)[0] == [("EDCV", "arrival", "inferred")]


@pytest.mark.parametrize("ends", ["level", "sinking"])
def test_a_last_point_after_a_hole_says_only_with_the_one_before_where_the_way_leads(movements, ends):
    """Nothing received for 100 s, then one last position. Within the last minute it is alone and shows no direction."""
    start_height = {"level": 400, "sinking": 1100}[ends]
    rows = flight("aa0001", 0, (0, -20, start_height), (240, -4, 400))
    rows = [row for row in rows if not 135 < (row["timestamp"] - T0).total_seconds() < 240]
    expected = {"level": [], "sinking": [("EDDM", "arrival", "inferred")]}[ends]
    assert movements(rows)[0] == expected
    # The same the other way round: the first position alone, then a hole.
    for row in rows:
        row["timestamp"] = T0 + dt.timedelta(seconds=900) - (row["timestamp"] - T0)
    expected = {"level": [], "sinking": [("EDDM", "departure", "inferred")]}[ends]
    assert movements(rows)[0] == expected


#: To a heliport: fast to 400 m before it, then slowly down. Rescue helicopters rarely say "on the ground".
HELICOPTER = ((0, -6, 300), (110, -0.4, 80), (170, 0, 10))


def test_a_heliport_within_the_reach_of_an_airport(movements):
    found, result = movements(flight("aa0001", 0, *HELICOPTER, field=HOSPITAL))
    assert found == [("DE-0496", "arrival", "observed")]
    assert result.table("airports").arrow["kind"].to_pylist() == ["heliport"]


def test_passing_a_heliport_is_no_landing_there(movements):
    """An approach to Hamburg over the hospital, and a slow aeroplane that says it is on the ground beside it."""
    over = flight("aa0001", 0, (0, -5, 300), (100, 0, 100), (140, 2, 50), field=HOSPITAL)
    assert [place for place, *_ in movements(over)[0]] == ["EDDH"]
    taxiing = flight("aa0002", 600, (0, -0.1, 0), (100, 0.1, 0), field=HOSPITAL)
    assert "DE-0496" not in [place for place, *_ in movements(taxiing)[0]]


@pytest.mark.parametrize(("speed", "expected"), [(40, [("LOSJ", "arrival", "inferred")]), (70, [])])
def test_a_track_that_ends_low_before_a_heliport(movements, speed, expected):
    corners = (0, -1 - speed * 0.12, 500), (120, -1, 200)
    assert movements(flight("aa0001", 0, *corners, field=VALLEY))[0] == expected


def test_tracks_cut_at_the_edge_are_not_counted_but_told(movements):
    """The area ends 5 km south of the airport, in the middle of the approach."""
    border = MUNICH[0] - 5000 * DEGREE
    area = vz.Area(west=0, south=30, east=30, north=border)
    found, result = movements(flight("aa0001", 0, *LANDING), area=area)
    assert found == []
    # The end of the approach, and both ends of the aircraft that is there from the first to the last moment.
    assert "3 ends of tracks at the edge" in result.notes[1]


def test_a_touch_and_go_is_neither_arrival_nor_departure(movements):
    circuit = ((0, -20, 1100), (240, -2, 100), (270, 0, 0), (290, 1, 0), (320, 3, 100), (500, 15, 900))
    found, result = movements(flight("aa0001", 0, *circuit))
    assert found == [("EDDM", TOUCH, "observed")]
    assert result.facts["Touch-and-go or low pass"] == 1
    (airport,) = result.table("airports").arrow.to_pylist()
    assert (airport["total"], airport["touches"]) == (0, 1)
    assert len(result.table("counts")) == 0


def test_a_stop_within_one_track_is_an_arrival_and_a_departure(movements):
    corners = (*LANDING[:-1], (330, 1, 0), (900, 1.05, 0), (960, 2, 0), (1000, 4, 200), (1200, 15, 1100))
    found, _ = movements(flight("aa0001", 0, *corners))
    assert found == [("EDDM", "arrival", "observed"), ("EDDM", "departure", "observed")]


def test_a_jump_of_the_height_does_not_make_two_contacts(movements):
    rows = flight("aa0001", 0, *LANDING)
    low = [row for row in rows if row["altitude_m"] < 453 + 140 and not row["on_ground"]]
    low[1]["altitude_m"] = low[2]["altitude_m"] = 453 + 160.0
    assert movements(rows)[0] == [("EDDM", "arrival", "observed")]


def test_training_starts_circles_and_lands_at_one_place(movements):
    corners = [(0, -1, 0), (60, 0, 0)]
    for circuit in range(3):
        begin = 60 + 420 * circuit
        # Out to the north, and back over the same line: 6 km in all, up to 300 m high.
        corners += [(begin + 40, 2, 100), (begin + 200, 5, 300), (begin + 380, 1, 60), (begin + 420, 0, 0)]
    corners.append((60 + 420 * 3 + 60, -1, 0))
    found, result = movements(flight("aa0001", 0, *corners, field=PASEWALK))
    assert found == [
        ("EDCV", "departure", "observed"),
        ("EDCV", TOUCH, "observed"),
        ("EDCV", TOUCH, "observed"),
        ("EDCV", "arrival", "observed"),
    ]
    assert result.table("airports").arrow["total"].to_pylist() == [2]


def test_an_overflight_is_no_movement(movements):
    assert movements(flight("aa0001", 0, (0, -30, 9000), (300, 30, 9000)))[0] == []


def test_a_small_field_beside_a_large_airport(movements):
    """The strip of Jenec is 3.3 km from the middle of Prague's airport, within its reach."""
    found, _ = movements(
        flight("aa0001", 0, *LANDING, field=JENEC),
        flight("aa0002", 600, *LANDING, field=PRAGUE),
    )
    assert found == [("CZ-0284", "arrival", "observed"), ("LKPR", "arrival", "observed")]


def test_the_direction_decides_which_airport_an_approach_leads_to(movements):
    """The track ends nearer to the strip of Jenec than to Prague, but in line with the runway of Prague."""
    latitude, longitude, elevation = PRAGUE
    rows = [
        row
        for row in flight("aa0001", 0, (0, -20, 1100), (240, -2, 160), field=PRAGUE)
        if row["altitude_m"] > elevation + 320
    ]
    last = rows[-1]
    metres = {
        place[:2]: math.hypot(
            (last["latitude"] - place[0]) / DEGREE,
            (last["longitude"] - place[1]) / DEGREE * math.cos(math.radians(latitude)),
        )
        for place in (JENEC, PRAGUE)
    }
    assert metres[JENEC[:2]] < metres[PRAGUE[:2]]
    assert movements(rows)[0] == [("LKPR", "arrival", "inferred")]


def test_the_ground_elsewhere_is_told(movements):
    nowhere = (PASEWALK[0] + 0.15, PASEWALK[1], 20.0)
    found, result = movements(flight("aa0001", 0, *LANDING, field=nowhere))
    assert found == []
    assert "1 on the ground elsewhere" in result.notes[1]


def test_on_ground_at_cruising_speed_is_not_believed(movements):
    rows = flight("aa0001", 0, (0, -30, 9000), (300, 30, 9000))
    for row in rows[25:35]:  # over the airport
        row["on_ground"] = True
    assert movements(rows)[0] == []


def test_pressure_altitude_is_corrected_where_others_send_the_height_of_gps(movements):
    """Low pressure: every altimeter shows 250 m too much, so an aircraft on the final approach seems to be at 350 m."""
    landing = [row for row in flight("aa0001", 1000, *LANDING) if not row["on_ground"]]
    for row in landing:
        row["altitude_m"] += 250
    assert movements(landing)[0][0][2] == "inferred"

    others = flight("aa0002", 1000, (0, 100, 2000), (300, 130, 2000))
    for row in others:
        row["geoaltitude_m"] = row["altitude_m"] - 250
    assert movements(landing, others)[0] == [("EDDM", "arrival", "observed")]


def test_the_pressure_is_taken_from_the_same_region(movements):
    """The low pressure is only over Munich. Around Pasewalk most aircraft fly, and their altimeters are right."""
    landing = [row for row in flight("aa0001", 1000, *LANDING) if not row["on_ground"]]
    others = [flight("aa0002", 1000, (0, 60, 100), (300, 70, 100))]
    others += [flight(f"bb000{i}", 1000, (0, 60, 800), (300, 90, 800), field=PASEWALK) for i in range(3)]
    for rows in others:
        for row in rows:
            row["geoaltitude_m"] = row["altitude_m"] - (250 if row["icao24"] == "aa0002" else 0)
    for row in landing:
        row["altitude_m"] += 250
    assert ("EDDM", "arrival", "observed") in movements(landing, *others)[0]


def test_times_that_recur_decide_by_the_event(movements):
    """The approach begins at 10:00 and ends at 10:04 UTC. Only the time of the landing counts."""
    rows = (flight("aa0001", 0, *LANDING), flight("aa0002", 600, *TAKE_OFF))
    recurring = vz.Recurring("Fri", "12:03", "12:09", "Europe/Berlin")
    found, result = movements(*rows, scope=vz.Scope(recurring=recurring))
    assert found == [("EDDM", "arrival", "observed")]
    assert "0 in the air near no fitting airport" in result.notes[1]
    # Six minutes, not the whole recording, and the hours of that clock.
    assert result.facts["Hours counted"] == 0.1
    assert [row["hour"] for row in result.table("counts").arrow.to_pylist()] == [12]
    per_hour = movements(*rows, scope=vz.Scope(recurring=recurring), per="hour of the day")[1]
    assert per_hour.charts[0].title == "Arrivals and departures per hour of the day (Europe/Berlin)"
    before = vz.Scope(recurring=vz.Recurring("Fri", "10:00", "10:03"))
    assert movements(*rows, scope=before)[0] == []


def test_the_time_window_cuts_no_tracks(movements):
    """The window ends in the middle of the approach. That is no arrival, and no track that ends in the air either."""
    window = vz.Scope(start=T0 + dt.timedelta(seconds=100), end=T0 + dt.timedelta(seconds=200))
    found, result = movements(flight("aa0001", 0, *LANDING), scope=window)
    assert found == []
    assert "0 in the air near no fitting airport" in result.notes[1]
    later = vz.Scope(start=T0 + dt.timedelta(seconds=200), end=T0 + dt.timedelta(seconds=400))
    assert movements(flight("aa0001", 0, *LANDING), scope=later)[0] == [("EDDM", "arrival", "observed")]


def test_the_altitude_filter_only_selects_flights(movements):
    high = flight(
        "aa0001", 0, (0, -150, 9000), (1400, -20, 1100), (1640, -2, 100), (1670, 0, 0), (1730, 1, 0)
    )
    low = flight("aa0002", 600, *LANDING)
    found, result = movements(high, low, scope=vz.Scope(altitude_min_m=8000))
    assert found == [("EDDM", "arrival", "observed")]
    assert "only selects flights" in result.notes[-1]
    assert not any("only selects" in note for note in movements(low)[1].notes)


@pytest.mark.parametrize("code", ["EDDM", " eddm", "muc"])
def test_one_airport_by_either_code(movements, code):
    rows = flight("aa0001", 0, *LANDING), flight("aa0002", 600, *LANDING, field=PRAGUE)
    found, result = movements(*rows, airport=code)
    assert found == [("EDDM", "arrival", "observed")]
    assert result.table("airports").arrow["airport"].to_pylist() == ["EDDM"]


def test_an_unknown_airport_is_told(movements):
    found, result = movements(flight("aa0001", 0, *LANDING), airport="XXXX")
    assert found == []
    assert "no movement at an airport with this code" in result.notes[0]


def test_the_airports_lead_to_their_flights(movements):
    _, result = movements(flight("aa0001", 0, *LANDING), flight("aa0002", 600, *LANDING, field=PRAGUE))
    link = result.table("airports").link
    assert (link.table, link.on, link.flight) == (result.table("movements"), "airport", "flight_id")


@pytest.mark.parametrize("per", ["automatic", "hour", "day", "hour of the day"])
def test_the_chart_counts_every_movement_once(movements, per):
    rows = flight("aa0001", 0, *LANDING), flight("aa0002", 600, *LANDING), flight("aa0003", 5000, *TAKE_OFF)
    _, result = movements(*rows, per=per)
    counts = result.table("counts").arrow.to_pylist()
    assert sum(row["number"] for row in counts) == 3
    assert sum(row["bar"] for row in counts) == 1  # two up, one down
    assert {row["hour"] for row in counts} == {10, 11}
    assert len({row["begin"] for row in counts}) == (1 if per == "day" else 2)


def test_no_flight_at_all(movements):
    found, result = movements(flight("aa0001", 0, *LANDING), scope=vz.Scope(altitude_min_m=20_000))
    assert found == []
    assert set(result.facts.values()) == {0}
