"""Holding patterns: the racetrack that is drawn from what files say about a hold."""

import math

import duckdb
import numpy as np
import pytest
import shapely
from pyproj import Geod
from shapely.geometry import LineString, MultiLineString

from visualizair import aero
from visualizair.aero import holds, page, turns
from visualizair.aero.model import Hold, Leg, Limit, Procedure, ProcedurePart

EARTH = Geod(ellps="WGS84")
KNOT = 1852 / 3600
FIX = (9.0, 53.0)


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


def feet(value):
    return Limit(value, "FT", "MSL")


def inbound(course=90, metres=8000, fix=FIX):
    return LineString([EARTH.fwd(*fix, course + 180, metres)[:2], fix])


def waiting(path=None, hold=None, **fields):
    """A leg that is a hold at ``FIX``."""
    return Leg(path, **{"type": "HM", "end": "FIX", "position": FIX, "hold": hold} | fields)


def procedure(*legs, native_id="p"):
    return Procedure(native_id, "TEST 1A", "star", "made up", [ProcedurePart(list(legs))])


def holds_of(found):
    return found.table("procedure_holds").to_pylist()


def lines_of(found):
    table = aero.page_table(found, "procedure_lines")
    assert table.schema == page.PROCEDURE_LINES
    return table.to_pylist()


def corners_of(row):
    return shapely.get_coordinates(shapely.from_wkb(row["geometry"]), include_z=True)


def assert_racetrack(row, fix, course, side, radius, straight):
    """Each corner lies on the outline, and it is flown in the right direction."""
    corners = corners_of(row)
    assert corners[0, :2] == pytest.approx(fix) and corners[-1, :2] == pytest.approx(fix)
    to_side = course + (90 if side == "right" else -90)
    beside = EARTH.fwd(*fix, to_side, radius)[:2]
    begin = EARTH.fwd(*fix, course + 180, straight)
    behind = EARTH.fwd(*begin[:2], begin[2] + to_side - course, radius)[:2]
    # The outline is everything that is one radius away from the line between both centres.
    flat = np.array([EARTH.inv(*beside, *corner)[::2] for corner in corners[:, :2]])
    angle = np.radians(flat[:, 0] - EARTH.inv(*beside, *behind)[0])
    along, across = flat[:, 1] * np.cos(angle), flat[:, 1] * np.sin(angle)
    ends = np.hypot(along - np.clip(along, 0, straight), across)
    assert ends == pytest.approx(np.full(len(ends), radius), abs=5)
    # First to the published side: half way round the first turn it is ahead of the fix and beside it.
    first = EARTH.inv(*fix, *corners[1, :2])[0]
    assert abs((first - course + 180) % 360 - 180) < 5
    turned = (EARTH.inv(*fix, *corners[36, :2])[0] - to_side + 180) % 360 - 180
    assert abs(turned) < 0.5
    last = (EARTH.inv(*corners[-1, :2], *corners[-2, :2])[0] + 180) % 360
    assert abs((last - course + 180) % 360 - 180) < 0.5


# --- With a published inbound track -------------------------------------------------------------------------------


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_hold_with_everything_that_belongs_to_it(records, side):
    path = inbound(40, 8000)
    hold = Hold(side, minutes=1, speed_kt=230)
    leg = waiting(path, hold, lower=feet(5000), remarks="holding pattern")
    found = records(procedure(leg))
    assert found.issues() == []
    (row,) = holds_of(found)
    assert (row["set"], row["uid"], row["part"], row["leg"], row["fix"]) == (found.id, "p", 0, 0, "FIX")
    assert (row["side"], row["speed_kt"], row["speed_from"]) == (side, 230, "hold")
    # With a bank of 25 degrees, because a standard rate turn would need more at this speed.
    assert row["radius_m"] == pytest.approx(3062, abs=1)
    # The published line counts, and not the time.
    assert row["straight_m"] == pytest.approx(8000, abs=0.01)
    assert row["inbound_course"] == pytest.approx(40, abs=0.1)
    assert_racetrack(row, FIX, row["inbound_course"], side, row["radius_m"], 8000)
    assert corners_of(row)[:, 2] == pytest.approx(5000 * 0.3048)
    assert corners_of(row)[-2, :2] == pytest.approx(path.coords[0])

    # What is published stays as it is.
    (stored,) = found.table("procedure_legs").to_pylist()
    assert shapely.force_2d(shapely.from_wkb(stored["geometry"])).equals(path)
    assert (stored["length_m"], stored["remarks"]) == (pytest.approx(8000, abs=0.1), "holding pattern")

    # The page draws the racetrack instead of its inbound track, and says the speed.
    (line,) = lines_of(found)
    assert (line["leg"], line["next_leg"], line["kind"], line["speed_kt"]) == (0, None, "hold", 230)
    assert line["path"][0] == line["path"][-1] == pytest.approx(FIX)
    assert line["heights"] == pytest.approx([5000 * 0.3048] * len(line["path"]))
    (shown,) = aero.page_table(found, "procedure_legs").to_pylist()
    assert (shown["hold_speed_text"], shown["hold_speed_from"]) == ("230 kt", "hold")
    assert (len(shown["path"]), shown["turn_speed_text"]) == (2, None)


def test_the_corners_of_a_long_inbound_track_stay(records):
    start, fix = inbound(90, 39_000).coords
    path = LineString([start, *EARTH.npts(*start, *fix, 3), fix])
    (row,) = holds_of(records(procedure(waiting(path, Hold("left")))))
    assert corners_of(row)[-5:, :2] == pytest.approx(np.array(path.coords))
    assert row["straight_m"] == pytest.approx(39_000, abs=0.01)
    # The other side has corners as well, because the shortest line is bent on the map.
    assert len(corners_of(row)) == 37 + 3 + 37 + 4


def test_a_hold_is_level_at_the_height_of_the_way(records):
    to = Leg(LineString([(8, 53), FIX]), type="TF", lower=feet(8000), height_rule="at", end="FIX")
    found = records(procedure(to, waiting(inbound(), Hold("left"), lower=feet(3000))))
    assert corners_of(holds_of(found)[0])[:, 2] == pytest.approx(8000 * 0.3048)
    found = records(procedure(waiting(inbound(), Hold("left"))))
    assert not shapely.from_wkb(holds_of(found)[0]["geometry"]).has_z
    assert lines_of(found)[0]["heights"] is None


@pytest.mark.parametrize(
    ("rule", "height"),
    [("at", 4000), ("at_or_above", 4000), ("between", 4000), ("at_or_below", 3000), (None, 3000)],
)
def test_a_hold_is_not_below_the_lowest_height_for_waiting_there(records, rule, height):
    to = Leg(LineString([(8, 53), FIX]), type="TF", lower=feet(3000), height_rule="at", end="FIX")
    wait = waiting(inbound(), Hold("left"), lower=feet(4000), upper=feet(6000), height_rule=rule)
    found = records(procedure(to, wait))
    assert corners_of(holds_of(found)[0])[:, 2] == pytest.approx(height * 0.3048)
    # The way itself comes to it as before.
    assert [leg["end_height_m"] for leg in found.table("procedure_legs").to_pylist()] == pytest.approx(
        [914.4] * 2
    )


@pytest.mark.parametrize(
    "path",
    [
        LineString([(8.8, 53.0), (8.9, 53.1), FIX]),  # bent
        LineString([FIX, (9.1, 53.0), (9.1, 53.1), FIX]),  # a round trip: the publisher has drawn it himself
        LineString([(8.999, 53.0), FIX]),  # only a few metres, whose direction says nothing
        MultiLineString([[(8.8, 53), (8.85, 53)], [(8.9, 53), FIX]]),
        LineString([(1.0, 53.0), FIX]),  # farther than anybody holds
    ],
)
def test_a_line_that_is_no_inbound_track_stays_as_it_is(records, path):
    found = records(procedure(waiting(path, Hold("left", minutes=1, course=90))))
    assert holds_of(found) == []
    lines = lines_of(found)
    assert {line["kind"] for line in lines} == {"solid"}
    assert sum(len(line["path"]) for line in lines) == len(shapely.get_coordinates(path))


# --- Without it ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hold", "straight"),
    [
        (Hold("right", minutes=1.5, speed_kt=200, course=130), 200 * KNOT * 90),
        (Hold("right", minutes=1.5, length_m=9260, speed_kt=200, course=130), 9260),
        (Hold("right", speed_kt=200, course=130), 200 * KNOT * 60),
    ],
)
def test_from_the_course_and_a_length_or_a_time(records, hold, straight):
    found = records(procedure(waiting(None, hold)))
    (row,) = holds_of(found)
    assert row["straight_m"] == pytest.approx(straight, abs=0.01)
    assert row["inbound_course"] == 130
    assert_racetrack(row, FIX, 130, "right", holds.radius(200), straight)
    (shown,) = found.table("procedures").to_pylist()
    assert shown["has_path"] and shown["length_m"] is None
    assert shown["west"] < FIX[0] < shown["east"]
    assert found.answer()["box"] == pytest.approx(
        [shown[name] for name in ("west", "south", "east", "north")], abs=1e-6
    )
    (line,) = lines_of(found)
    assert line["kind"] == "hold"


def test_the_leg_says_what_the_hold_does_not(records):
    leg = waiting(None, Hold(), turn="left", course=200, speed_kt=210, speed_rule="at_or_below")
    (row,) = holds_of(records(procedure(leg)))
    assert (row["side"], row["speed_kt"], row["speed_from"], row["inbound_course"]) == (
        "left",
        210,
        "leg",
        200,
    )
    # That is enough without a record of its own, too, and what the hold says counts first.
    leg.hold = None
    assert holds_of(records(procedure(leg)))[0]["speed_from"] == "leg"
    leg.hold = Hold("right", speed_kt=180, course=10)
    (row,) = holds_of(records(procedure(leg)))
    assert (row["side"], row["speed_kt"], row["speed_from"], row["inbound_course"]) == (
        "right",
        180,
        "hold",
        10,
    )


@pytest.mark.parametrize(
    ("hold", "length", "straight"),
    [
        (Hold("right", course=90, speed_kt=230), 9260, 9260),
        (Hold("right", course=90, speed_kt=230, minutes=2), 9260, 230 * KNOT * 120),
        (Hold("right", course=90, speed_kt=230, length_m=7000), 9260, 7000),
        # A length that no hold can have, and one of 0 that some files write for "none".
        (Hold("right", course=90, speed_kt=230), 300_000, 230 * KNOT * 60),
        (Hold("right", course=90, speed_kt=230), 0, 230 * KNOT * 60),
    ],
)
def test_the_length_of_the_leg_counts_if_the_hold_says_nothing(records, hold, length, straight):
    (row,) = holds_of(records(procedure(waiting(None, hold, length_m=length))))
    assert row["straight_m"] == pytest.approx(straight, abs=0.01)


def test_a_speed_from_another_unit_is_said_without_many_digits(records):
    hold = waiting(inbound(), Hold("left", speed_kt=425 / 1.852))
    found = records(procedure(hold))
    legs = aero.page_table(found, "procedure_legs").to_pylist()
    assert legs[0]["hold_speed_text"] == "229.5 kt"


@pytest.mark.parametrize(
    ("height", "speed", "minutes"),
    [
        *((None, 230, 1), (feet(14_000), 230, 1), (feet(14_100), 240, 1.5), (feet(20_000), 240, 1.5)),
        *((Limit(210, "FL", "STD"), 265, 1.5), (Limit(450, "FL", "STD"), 265, 1.5)),
    ],
)
def test_without_a_speed_it_is_the_highest_of_icao(records, height, speed, minutes):
    leg = waiting(None, Hold("left", course=0), lower=height or Limit())
    # A lowest speed is no highest one.
    leg.speed_kt, leg.speed_rule = 150, "at_or_above"
    found = records(procedure(leg))
    (row,) = holds_of(found)
    assert (row["speed_kt"], row["speed_from"]) == (speed, "icao")
    assert row["straight_m"] == pytest.approx(minutes * 60 * speed * KNOT)
    # The height of the hold itself counts if there is no other.
    leg.lower, leg.hold.lower = Limit(), height or Limit()
    (row,) = holds_of(records(procedure(leg)))
    assert (row["speed_kt"], corners_of(row)[0, 2]) == (speed, pytest.approx(math.nan, nan_ok=True))


@pytest.mark.parametrize(
    "leg",
    [
        waiting(None, Hold("left", minutes=1, speed_kt=230)),  # no course, such as one from magnetic north
        waiting(None, Hold(minutes=1, speed_kt=230, course=90)),  # no side
        waiting(None, Hold("left", course=90), position=None),
        waiting(None, Hold("left", course=90), type="TF"),  # no hold
    ],
)
def test_what_is_not_known_is_not_drawn(records, leg):
    found = records(procedure(leg))
    assert holds_of(found) == [] and lines_of(found) == []
    assert not found.table("procedures")["has_path"][0].as_py()
    assert aero.page_table(found, "procedure_legs")["hold_speed_text"].to_pylist() == [None]


def test_without_a_side_the_inbound_track_stays(records):
    (line,) = lines_of(records(procedure(waiting(inbound(), Hold()))))
    assert line["kind"] == "solid"


# --- Values without sense, and places -----------------------------------------------------------------------------


def test_values_without_sense_cost_only_themselves(records):
    odd = Hold("up", minutes=-1, length_m=math.nan, speed_kt=5000, course=720, lower=Limit("high", "FT"))
    leg = waiting(None, odd, turn="right", course=90)
    found = records(procedure(leg))
    codes = sorted(issue["code"] for issue in found.issues())
    assert codes == ["impossible_number"] * 4 + ["unknown_rule", "unreadable_limit"]
    (row,) = holds_of(found)
    assert (row["side"], row["speed_kt"], row["speed_from"], row["inbound_course"]) == (
        "right",
        230,
        "icao",
        90,
    )
    assert row["straight_m"] == pytest.approx(230 * KNOT * 60)
    # A speed that nobody can hold with, which the leg may have.
    leg = waiting(None, None, turn="right", course=90, speed_kt=3, speed_rule="at")
    assert holds_of(records(procedure(leg)))[0]["speed_from"] == "icao"


@pytest.mark.parametrize(
    "fix", [(180, 10), (-180, 10), (179.99, -17), (-179.98, 70), (30, 89.99), (0, -90), (0, 0)]
)
@pytest.mark.parametrize("course", [0, 90, 233, 360])
@pytest.mark.parametrize("with_line", [True, False])
def test_everywhere_on_the_earth(records, fix, course, with_line):
    path = inbound(course, 8000, fix) if with_line else None
    if path is not None:
        path = LineString(np.column_stack([np.unwrap(path.coords.xy[0], period=360), path.coords.xy[1]]))
    leg = waiting(path, Hold("right", minutes=1, course=course), position=fix)
    found = records(procedure(leg))
    assert [issue for issue in found.issues() if issue["severity"] != "info"] == []
    (row,) = holds_of(found)
    corners = corners_of(row)[:, :2]
    assert np.isfinite(corners).all() and np.abs(corners[:, 0]).max() <= 180
    lines = lines_of(found)
    assert {line["kind"] for line in lines} == {"hold"}
    assert len({line["leg"] for line in lines}) == 1
    if abs(fix[1]) > 80:
        return  # straight lines between corners are no measure close to a pole
    whole = 2 * row["straight_m"] + 2 * math.pi * row["radius_m"]
    assert sum(EARTH.line_length(*zip(*line["path"], strict=True)) for line in lines) == pytest.approx(
        whole, rel=0.002
    )


@pytest.mark.parametrize(
    ("speed", "bank", "rate"), [(120, 18, 3), (169, 25, 3), (171, 25, 3), (230, 25, 2.2), (265, 25, 1.9)]
)
def test_a_hold_is_flown_with_the_smaller_bank(speed, bank, rate):
    """3 degrees per second, but never more than 25 degrees of bank."""
    metres = holds.radius(speed)
    v = speed * KNOT
    assert math.degrees(math.atan(v * v / metres / 9.80665)) == pytest.approx(bank, abs=0.3)
    assert math.degrees(v / metres) == pytest.approx(rate, abs=0.05)
    assert metres >= turns.radius(speed)


def test_two_holds_and_the_order_of_the_lines(records):
    to = Leg(LineString([(8, 53), FIX]), type="TF")
    on = Leg(LineString([FIX, (10, 53)]), type="TF")
    hold = waiting(inbound(), Hold("left", speed_kt=200))
    found = records(procedure(to, hold, on, native_id="a"), procedure(hold, native_id="b"))
    assert [(line["procedure"], line["leg"], line["kind"]) for line in lines_of(found)] == [
        *((0, 0, "solid"), (0, 1, "hold"), (0, 2, "solid"), (1, 3, "hold")),
    ]


# --- Storage ------------------------------------------------------------------------------------------------------


def test_in_sql(records):
    records(procedure(waiting(inbound(), Hold("left", speed_kt=200))))
    con = duckdb.connect()
    aero.views(con)
    query = (
        "SELECT p.name, h.fix, h.side, h.speed_kt FROM procedure_holds h JOIN procedures p USING (set, uid)"
    )
    assert con.sql(query).fetchall() == [("TEST 1A", "FIX", "left", 200)]


def test_a_set_that_was_stored_without_holds(records):
    found = records(procedure(waiting(inbound(), Hold("left"))))
    (found.folder / "procedure_holds.parquet").unlink()
    (old,) = aero.sets()
    assert aero.damaged() == [] and holds_of(old) == []
    (line,) = lines_of(old)
    assert (line["kind"], len(line["path"])) == ("solid", 2)
    con = duckdb.connect()
    aero.views(con)
    assert con.sql("SELECT count(*) FROM procedure_holds").fetchall() == [(0,)]
