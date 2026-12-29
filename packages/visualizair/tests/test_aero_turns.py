"""Turns at fly-by fixes: which are estimated, how they lie on the legs, and what is left of the published corner."""

import math

import duckdb
import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely
from pyproj import Geod
from shapely.geometry import LineString

from visualizair import aero
from visualizair.aero import page, turns
from visualizair.aero.model import Leg, Limit, Procedure, ProcedurePart

EARTH = Geod(ellps="WGS84")
#: Of a turn at 250 kt.
RADIUS = 2456.3


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


def way(*steps, start=(9.0, 53.0)):
    """Corners after steps of (course in degrees, metres)."""
    corners = [start]
    for course, metres in steps:
        corners.append(EARTH.fwd(*corners[-1], course, metres)[:2])
    return corners


def legs(*steps, start=(9.0, 53.0), **shared):
    """One leg per step, all ends flown by. ``shared``: fields of all legs."""
    corners = way(*steps, start=start)
    given = {"type": "TF", "fly_over": False} | shared
    return [
        Leg(LineString(corners[n : n + 2]), start=f"F{n}", end=f"F{n + 1}", **given)
        for n in range(len(steps))
    ]


def feet(value):
    return Limit(value, "FT", "MSL")


def procedure(*parts, kind="star", native_id="p"):
    made = [part if isinstance(part, ProcedurePart) else ProcedurePart(part) for part in parts]
    return Procedure(native_id, "TEST 1A", kind, "made up", made)


def turns_of(found):
    return found.table("procedure_turns").to_pylist()


def lines_of(found):
    table = aero.page_table(found, "procedure_lines")
    assert table.schema == page.PROCEDURE_LINES
    assert all(column.num_chunks == 1 for column in table.columns)
    return table.to_pylist()


def kinds(found):
    return [(row["leg"], row["next_leg"], row["kind"]) for row in lines_of(found)]


def length(path):
    return EARTH.line_length(*zip(*path, strict=True))


def assert_touches(row, first, second):
    """The arc begins on the first line and ends on the second one, both in the direction of flight, and is a circle."""
    corners = shapely.get_coordinates(shapely.from_wkb(row["geometry"]))
    fix, radius, lead = first[-1], row["radius_m"], row["lead_m"]
    to_right = 90 if row["side"] == "right" else -90
    came = (EARTH.inv(*fix, *first[-2])[0] + 180) % 360
    goes = EARTH.inv(*fix, *second[1])[0]
    begin = EARTH.fwd(*fix, came + 180, lead)[:2]
    end = EARTH.fwd(*fix, goes, lead)[:2]
    assert EARTH.inv(*begin, *corners[0])[2] < 1
    assert EARTH.inv(*end, *corners[-1])[2] < 1
    # Beside the beginning, at a right angle to the first line, lies the centre.
    centre = EARTH.fwd(*begin, EARTH.inv(*begin, *fix)[0] + to_right, radius)[:2]
    far = [EARTH.inv(*centre, *corner)[2] for corner in corners]
    assert far == pytest.approx([radius] * len(corners), abs=1.5)
    # And the last line is a tangent, too.
    across = EARTH.inv(*corners[-1], *centre)[0]
    onward = EARTH.inv(*corners[-1], *second[1])[0]
    assert (across - onward) % 360 == pytest.approx(to_right % 360, abs=0.1)


# --- One turn -----------------------------------------------------------------------------------------------------


def test_a_turn_with_everything_that_belongs_to_it(records):
    flown = legs((90, 20_000), (0, 30_000))
    flown[0].lower, flown[1].lower = feet(3000), feet(6000)
    found = records(procedure(flown))
    (turn,) = turns_of(found)
    assert (turn["set"], turn["uid"], turn["fix"], turn["side"]) == (found.id, "p", "F1", "left")
    assert [turn[name] for name in ("part", "leg", "next_part", "next_leg")] == [0, 0, 0, 1]
    # A standard rate turn: a full circle in two minutes.
    assert turn["speed_kt"] == 250
    assert turn["radius_m"] == pytest.approx(250 * 1852 / 3600 * 120 / 2 / math.pi)
    assert turn["radius_m"] == pytest.approx(RADIUS, abs=0.1)
    # On the shortest line to the east, the course grows on the way.
    assert turn["angle"] == pytest.approx(90.2, abs=0.1)
    assert turn["lead_m"] == pytest.approx(RADIUS * math.tan(math.radians(turn["angle"]) / 2), abs=1)
    start, fix, end = way((90, 20_000), (0, 30_000))
    # The line on the map is not quite the shortest one, so its direction is taken close to the fix.
    begins = LineString([start, fix]).interpolate(0.87, normalized=True).coords[0]
    assert_touches(turn, [begins, fix], [fix, end])

    # What is published stays as it is, and says how much of it nobody flies.
    stored = found.table("procedure_legs").to_pylist()
    for row, leg in zip(stored, flown, strict=True):
        assert shapely.force_2d(shapely.from_wkb(row["geometry"])).equals(leg.path)
    assert stored[0]["length_m"] == pytest.approx(20_000, abs=0.1)
    assert [(row["corner_start_m"], row["corner_end_m"]) for row in stored] == [
        (0, turn["lead_m"]),
        (turn["lead_m"], 0),
    ]


def test_what_the_page_draws(records):
    flown = legs((90, 20_000), (0, 30_000), speed_kt=210, speed_rule="at_or_below")
    flown[0].lower, flown[1].lower = feet(3000), feet(6000)
    found = records(
        procedure([Leg(LineString([(1, 1), (1, 2)]))], native_id="a"), procedure(flown, native_id="b")
    )
    lines = lines_of(found)
    assert kinds(found) == [
        *((0, None, "solid"), (1, None, "solid"), (1, None, "corner"), (1, 2, "turn")),
        *((2, None, "corner"), (2, None, "solid")),
    ]
    assert [row["procedure"] for row in lines] == [0, 1, 1, 1, 1, 1]
    assert [row["speed_kt"] for row in lines] == [None, None, None, 210, None, None]
    alone, solid, corner, turn, next_corner, next_solid = lines
    assert alone["heights"] is None
    # Without a gap, both ways, also in height.
    assert solid["path"][-1] == corner["path"][0] == pytest.approx(turn["path"][0], abs=1e-9)
    assert corner["path"][-1] == next_corner["path"][0]
    assert next_corner["path"][-1] == next_solid["path"][0] == pytest.approx(turn["path"][-1], abs=1e-9)
    assert solid["heights"][-1] == pytest.approx(turn["heights"][0], abs=1e-6)
    assert next_solid["heights"][0] == pytest.approx(turn["heights"][-1], abs=1e-6)
    assert np.diff(turn["heights"], 2) == pytest.approx(0, abs=1e-6)
    assert turn["heights"][-1] > turn["heights"][0]
    assert all(len(row["heights"]) == len(row["path"]) for row in lines[1:])
    assert length(solid["path"]) + length(corner["path"]) == pytest.approx(20_000, abs=0.1)
    legs_of_page = aero.page_table(found, "procedure_legs").to_pylist()
    assert [row["turn_speed_text"] for row in legs_of_page] == [None, "210 kt", None]
    # The whole published path is still there.
    assert [len(row["path"]) for row in legs_of_page] == [2, 2, 2]


@pytest.mark.parametrize("start", [(9, 53), (179.95, -17), (-179.9, 52), (20, 84), (-60, -80), (0, 0)])
@pytest.mark.parametrize("change", [4, 60, -90, 135, -170])
def test_turns_everywhere_and_of_all_sizes(records, start, change):
    first = way((80, 60_000), start=start)
    came = (EARTH.inv(*first[1], *first[0])[0] + 180) % 360
    second = way((came + change, 60_000), start=first[1])
    # As a reader gives them: with corners in between, because the shortest line is bent on the map, and not cut at 180.
    paths = [[a, *EARTH.npts(*a, *b, 59), b] for a, b in (first, second)]
    paths = [
        np.column_stack([np.unwrap([x for x, _ in one], period=360), [y for _, y in one]]) for one in paths
    ]
    found = records(procedure([Leg(LineString(path), fly_over=False) for path in paths]))
    (turn,) = turns_of(found)
    assert (turn["angle"], turn["side"]) == (
        pytest.approx(abs(change), abs=0.1),
        "right" if change > 0 else "left",
    )
    shape = shapely.from_wkb(turn["geometry"])
    longitudes = shapely.get_coordinates(shape)[:, 0]
    assert np.abs(longitudes).max() <= 180
    for piece in shapely.get_parts(shape):
        assert (
            np.abs(np.diff(shapely.get_coordinates(piece)[:, 0])).max() < 5
        )  # nothing goes around the earth
    if shape.geom_type == "LineString":
        assert_touches(turn, first, second)
    for row in lines_of(found):
        assert np.abs(np.diff([x for x, _ in row["path"]])).max() < 5


def test_a_turn_over_180_degrees_is_cut(records):
    found = records(procedure(legs((90, 20_000), (0, 20_000), start=(179.828, 10))))
    shape = shapely.from_wkb(turns_of(found)[0]["geometry"])
    west, east = shapely.get_parts(shape)
    assert (west.coords[-1][0], east.coords[0][0]) == (180, -180)
    lines = lines_of(found)
    assert [row["kind"] for row in lines].count("turn") == 2
    assert all(row["next_leg"] == 1 for row in lines if row["kind"] == "turn")


# --- Where there is none ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fly_over", [True, None])
def test_only_where_the_fix_is_flown_by(records, fly_over):
    found = records(procedure(legs((90, 20_000), (0, 20_000), fly_over=fly_over)))
    assert turns_of(found) == []
    assert kinds(found) == [(0, None, "solid"), (1, None, "solid")]


def test_not_into_or_out_of_a_hold(records):
    """The leg after the hold does not begin where the one before it ends."""
    before, hold, after = legs((90, 20_000), (0, 20_000), (270, 20_000))
    hold.type = "HM"
    assert turns_of(records(procedure([before, hold, after]))) == []


def test_past_a_hold_the_turn_is_that_without_it(records):
    before, after = legs((90, 20_000), (0, 20_000), speed_kt=220, speed_rule="at_or_below")
    fix = after.path.coords[0]
    # Its low speed holds only in the hold, and it does not matter how its own fix is passed.
    hold = Leg(
        LineString([EARTH.fwd(*fix, 180, 8000)[:2], fix]),
        type="HM",
        turn="left",
        fly_over=True,
        speed_kt=170,
        speed_rule="at",
    )
    without = records(procedure([before, after]))
    (expected,) = turns_of(without)
    found = records(procedure([before, hold, hold, after]))
    (turn,) = turns_of(found)
    assert (turn["leg"], turn["next_leg"], turn["speed_kt"]) == (0, 3, 220)
    assert turn["geometry"] == expected["geometry"]
    assert kinds(found) == [
        *((0, None, "solid"), (0, None, "corner"), (0, 3, "turn"), (1, None, "hold"), (2, None, "hold")),
        *((3, None, "corner"), (3, None, "solid")),
    ]
    # Flown over is flown over.
    before.fly_over = True
    assert turns_of(records(procedure([before, hold, after]))) == []


@pytest.mark.parametrize(("bend", "count"), [(2.9, 0), (3.2, 1)])
def test_a_small_bend_is_no_turn(records, bend, count):
    # To the north, where a course stays what it is.
    found = records(procedure(legs((0, 20_000), (bend, 20_000))))
    assert len(turns_of(found)) == count
    assert kinds(found).count((0, None, "corner")) == count


def arc(radius_m, degrees, step, start=(9.0, 53.0)):
    """To the right, beginning northwards."""
    centre = EARTH.fwd(*start, 90, radius_m)[:2]
    return [
        EARTH.fwd(*centre, 270 + turned, radius_m)[:2] for turned in np.arange(0, degrees + step / 2, step)
    ]


@pytest.mark.parametrize("radius_m", [500, 5000])
def test_where_the_file_has_the_turn_itself(records, radius_m):
    """The first line of a drawn arc is no tangent: here it is 3 and 4 degrees off, which is not a turn."""
    before = way((0, 20_000))
    for step in (6, 8):
        turn = Leg(LineString(arc(radius_m, 88 // step * step, step, before[1])), type="RF", fly_over=False)
        found = records(procedure([Leg(LineString(before), fly_over=False), turn]))
        assert turns_of(found) == []


def test_no_turn_into_an_arc(records):
    before = way((90, 20_000))
    turn = Leg(LineString(arc(8000, 90, 5, before[1])), type="AF", fly_over=False)
    found = records(procedure([Leg(LineString(before), fly_over=False), turn]))
    assert turns_of(found) == []
    assert kinds(found) == [(0, None, "solid"), (1, None, "solid")]


def test_legs_that_do_not_touch(records):
    first, second = legs((90, 20_000), (0, 20_000))
    second.path = shapely.affinity.translate(second.path, 0.001)
    assert turns_of(records(procedure([first, second]))) == []


# --- Speeds -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "limits", "used"),
    [
        ("star", [None, None, None], [250, 250]),
        ("star", [(210, "at_or_below"), (185, "at"), None], [210, 185]),
        # A departure keeps a limit until it is there, an arrival has it from there on.
        ("sid", [None, None, (220, "at_or_below")], [220, 220]),
        ("star", [None, None, (220, "at_or_below")], [250, 250]),
        ("sid", [(220, "at_or_below"), None, None], [220, 250]),
        ("star", [(220, "at_or_below"), None, None], [220, 220]),
        ("approach", [(220, "at_or_below"), None, None], [220, 220]),
        # No maximum, and none that is lower.
        ("star", [(170, "at_or_above"), (210, None), None], [250, 250]),
        ("star", [(280, "at_or_below"), None, None], [250, 250]),
    ],
)
def test_the_speed_in_a_turn(records, kind, limits, used):
    flown = legs((90, 20_000), (0, 20_000), (90, 20_000))
    for leg, limit in zip(flown, limits, strict=True):
        leg.speed_kt, leg.speed_rule = limit or (None, None)
    rows = turns_of(records(procedure(flown, kind=kind)))
    assert [row["speed_kt"] for row in rows] == used
    assert [row["radius_m"] for row in rows] == pytest.approx(
        [RADIUS * speed / 250 for speed in used], abs=0.1
    )


def test_the_speed_of_a_hold_is_not_that_of_the_way(records):
    first, second, third, hold = legs((90, 20_000), (0, 20_000), (90, 20_000), (0, 10_000))
    hold.type, hold.speed_kt, hold.speed_rule = "HM", 180, "at_or_below"
    rows = turns_of(records(procedure([first, second, third, hold], kind="sid")))
    assert [row["speed_kt"] for row in rows] == [250, 250]


def test_a_limit_counts_only_if_all_ways_have_one(records):
    """Two arrivals join. Behind the place, nobody can say which one an aircraft came from."""

    def found(*speeds):
        joined = way((0, 30_000))[1]
        parts = [
            ProcedurePart(
                [Leg(LineString([EARTH.fwd(*joined, course, 20_000)[:2], joined]), fly_over=None)],
                role="enroute",
            )
            for course in (180, 200)
        ]
        for part, speed in zip(parts, speeds, strict=True):
            part.legs[0].speed_kt, part.legs[0].speed_rule = speed, speed and "at_or_below"
        onward = ProcedurePart(legs((0, 20_000), (90, 20_000), start=joined))
        return [row["speed_kt"] for row in turns_of(records(procedure(*parts, onward)))]

    assert found(200, 220) == [220]
    assert found(200, None) == [250]


def test_many_ways_need_no_long_search(monkeypatch):
    """Six parts one after another with eight alternatives each are 8 ** 6 ways, and none of them has a limit."""
    asked = 0
    first_limit = turns._first_limit

    def counted(steps):
        nonlocal asked
        asked += 1
        return first_limit(steps)

    monkeypatch.setattr(turns, "_first_limit", counted)
    corners = np.array([(9 + 0.3 * ((n + 1) // 2), 50 + 0.3 * (n // 2), np.nan) for n in range(7)])
    roles = ("enroute", "approach", "common", "runway", "final", "missed")
    parts = [
        turns.Part([turns.Step([corners[n : n + 2]], fly_over=False)], role)
        for n, role in enumerate(roles)
        for _ in range(8)
    ]
    found = turns.estimate("approach", parts)
    assert len(found) == 5 * 8 * 8
    assert {turn.speed_kt for turn in found} == {250}
    assert asked <= len(found) + len(parts)


# --- Room ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("metres", [(2000, 20_000), (20_000, 2000)])
def test_a_turn_that_does_not_fit_is_left_out(records, metres):
    found = records(procedure(legs((90, metres[0]), (0, metres[1]))))
    assert turns_of(found) == []
    assert [row["kind"] for row in lines_of(found)] == ["solid", "solid"]
    assert found.issues() == []


@pytest.mark.parametrize("nowhere", [[(180, 10), (-180, 10)], [(180, 10), (180, 10 + 1e-9)]])
def test_a_leg_without_a_length(records, nowhere):
    before, after = LineString([(179, 10), (180, 10)]), LineString([(180, 10), (180, 11)])
    paths = (before, LineString(nowhere), after)
    found = records(procedure([Leg(path, fly_over=False) for path in paths]))
    assert found.issues() == []
    assert turns_of(found) == []


@pytest.mark.parametrize("change", [177.5, 180])
def test_there_is_no_arc_for_the_way_back(records, change):
    assert turns_of(records(procedure(legs((0, 50_000), (change, 50_000))))) == []


def test_only_the_straight_piece_at_the_fix_counts(records):
    """The leg is long enough, but it bends away before the turn is complete."""
    corners = way((0, 20_000), (270, 2000), (330, 20_000))
    bent = [Leg(LineString(corners[:2]), fly_over=False), Leg(LineString(corners[1:]), fly_over=False)]
    assert turns_of(records(procedure(bent))) == []
    # A corner that is only there because of rounded positions does not matter.
    corners = way((0, 20_000), (270, 2000), (270.4, 20_000))
    even = [Leg(LineString(corners[:2]), fly_over=False), Leg(LineString(corners[1:]), fly_over=False)]
    found = records(procedure(even))
    assert len(turns_of(found)) == 1
    assert [len(row["path"]) for row in lines_of(found) if row["leg"] == 1] == [3, 2]


def test_two_turns_on_one_leg(records):
    # 90 degrees need 2,456 m on each side.
    enough = records(procedure(legs((0, 20_000), (90, 5000), (0, 20_000))))
    assert len(turns_of(enough)) == 2
    assert [kind for leg, _, kind in kinds(enough) if leg == 1] == ["corner", "solid", "corner", "turn"]
    # The wider one goes, and its corner is flown again.
    crowded = records(procedure(legs((0, 20_000), (90, 4500), (180, 20_000), (100, 20_000))))
    assert [row["fix"] for row in turns_of(crowded)] == ["F2", "F3"]
    crowded = records(procedure(legs((0, 20_000), (70, 4000), (180, 20_000))))
    assert [row["fix"] for row in turns_of(crowded)] == ["F1"]
    first, second, _ = crowded.table("procedure_legs").to_pylist()
    assert first["corner_end_m"] == second["corner_start_m"] > 0
    assert second["corner_end_m"] == 0


# --- Parts --------------------------------------------------------------------------------------------------------

FIX = (9.0, 53.0)


def into(course, role, metres=20_000, **fields):
    """A part of one leg that ends at ``FIX``."""
    start = EARTH.fwd(*FIX, course + 180, metres)[:2]
    names = {key: fields.pop(key) for key in ("name", "runways") if key in fields}
    leg = Leg(LineString([start, FIX]), end="FIX", **{"fly_over": False} | fields)
    return ProcedurePart([leg], role=role, **names)


def out_of(course, role, metres=20_000, first=None, **names):
    """A part that begins there."""
    leg = Leg(LineString([FIX, EARTH.fwd(*FIX, course, metres)[:2]]), start="FIX", fly_over=False)
    return ProcedurePart([*([first] if first else []), leg], role=role, **names)


def test_from_one_part_into_the_next(records):
    found = records(procedure(into(0, "runway"), out_of(90, "common"), kind="sid"))
    (turn,) = turns_of(found)
    assert [turn[name] for name in ("part", "leg", "next_part", "next_leg", "fix")] == [0, 0, 1, 0, "FIX"]
    assert kinds(found) == [
        *((0, None, "solid"), (0, None, "corner"), (0, 1, "turn")),
        *((1, None, "corner"), (1, None, "solid")),
    ]


def test_only_what_no_way_flies_is_a_corner(records):
    parts = [into(0, "runway", name="A"), into(60, "runway", name="B"), out_of(90, "common")]
    two_turns = records(procedure(*parts, kind="sid"))
    wide, narrow = turns_of(two_turns)
    assert wide["lead_m"] > narrow["lead_m"]
    rows = two_turns.table("procedure_legs").to_pylist()
    assert [row["corner_end_m"] for row in rows] == [wide["lead_m"], narrow["lead_m"], 0]
    assert rows[2]["corner_start_m"] == narrow["lead_m"]
    # One of them goes straight on.
    parts[1] = into(90, "runway", name="B")
    straight_on = records(procedure(*parts, kind="sid"))
    assert len(turns_of(straight_on)) == 1
    assert [kind for leg, _, kind in kinds(straight_on) if leg == 2] == ["solid"]
    # Or has to fly over the fix.
    parts[1] = into(60, "runway", name="B", fly_over=True)
    assert [kind for leg, _, kind in kinds(records(procedure(*parts, kind="sid"))) if leg == 2] == ["solid"]


def test_several_ways_on(records):
    limited = out_of(300, "enroute")
    limited.legs[0].speed_kt, limited.legs[0].speed_rule = 210, "at_or_below"
    found = records(procedure(into(0, "common"), out_of(90, "enroute"), limited, kind="sid"))
    assert [(row["next_part"], row["speed_kt"], row["side"]) for row in turns_of(found)] == [
        (1, 250, "right"),
        (2, 210, "left"),
    ]
    texts = aero.page_table(found, "procedure_legs")["turn_speed_text"].to_pylist()
    assert texts == ["210 to 250 kt", None, None]


def test_parts_that_do_not_follow_each_other(records):
    # Alternatives, the wrong order, and the way from another runway.
    for parts in (
        [into(0, "runway"), out_of(90, "runway")],
        [into(0, "enroute"), out_of(90, "common")],
        [into(0, "runway", runways=["05"]), out_of(90, "common", runways=["23"])],
    ):
        assert turns_of(records(procedure(*parts, kind="sid"))) == []
    shared = [into(0, "runway", runways=["05"]), out_of(90, "common", runways=["05", "23"])]
    assert len(turns_of(records(procedure(*shared, kind="sid")))) == 1


def test_the_first_fix_of_a_part_repeats_the_last_one(records):
    def found(**fields):
        first = Leg(type="IF", end="FIX", position=FIX, **fields)
        return turns_of(
            records(procedure(into(0, "approach"), out_of(90, "final", first=first), kind="approach"))
        )

    (turn,) = found(fly_over=False, speed_kt=160, speed_rule="at")
    assert (turn["next_leg"], turn["speed_kt"]) == (1, 160)
    assert len(found()) == 1
    # German approaches often say so at the beginning of the final part. The leg that leads to the fix counts.
    assert len(found(fly_over=True)) == 1


def test_a_hold_between_two_parts(records):
    hold = into(180, "common").legs[0]
    hold.type, hold.turn = "HM", "left"
    onward = out_of(90, "runway")
    ending = into(0, "common")
    ending.legs.append(hold)
    beginning = ProcedurePart([hold, *onward.legs], role="runway")
    for parts in ((ending, onward), (into(0, "common"), beginning)):
        (turn,) = turns_of(records(procedure(*parts)))
        assert (turn["leg"], turn["next_part"], turn["side"]) == (0, 1, "right")


def test_the_final_approach_goes_on_to_the_runway(records):
    """Also if a missed approach turns away before the last fix."""
    found = records(procedure(into(0, "final"), out_of(90, "missed"), kind="approach"))
    assert len(turns_of(found)) == 1
    assert kinds(found) == [
        *((0, None, "solid"), (0, 1, "turn"), (1, None, "corner"), (1, None, "solid")),
    ]
    # But turns inside of it are like all others.
    inside = records(procedure(ProcedurePart(legs((0, 20_000), (20, 20_000)), role="final"), kind="approach"))
    assert (0, None, "corner") in kinds(inside)


def test_empty_parts_and_legs_without_a_path(records):
    flown = legs((0, 20_000), (90, 20_000))
    parts = [
        ProcedurePart([]),
        ProcedurePart([Leg(type="IF", end="F0"), *flown]),
        ProcedurePart([Leg(end="X")]),
    ]
    (turn,) = turns_of(records(procedure(*parts)))
    assert (turn["part"], turn["leg"], turn["next_leg"]) == (1, 1, 2)


# --- Heights ------------------------------------------------------------------------------------------------------


def test_without_heights_the_turn_has_none(records):
    found = records(procedure(legs((0, 20_000), (90, 20_000))))
    assert not shapely.from_wkb(turns_of(found)[0]["geometry"]).has_z
    assert [row["heights"] for row in lines_of(found)] == [None] * 5


# --- Cutting ------------------------------------------------------------------------------------------------------


def test_a_path_in_three():
    whole = np.array(
        [(*corner, height) for corner, height in zip(way((0, 9000), (0, 1000)), (0, 900, 1000), strict=True)]
    )
    start, middle, end = turns.cut([whole], 3000, 2000)
    assert [len(one) for one in (start, middle, end)] == [1, 1, 1]
    assert start[0][:, 2] == pytest.approx([0, 300], abs=0.1)
    assert middle[0][:, 2] == pytest.approx([300, 800], abs=0.1)
    assert end[0][:, 2] == pytest.approx([800, 900, 1000], abs=0.1)
    assert turns.cut([whole], 0, 0)[1][0].tolist() == whole.tolist()
    # In two pieces, as after the cut at 180 degrees: exactly between them, behind it, and nothing left.
    pieces = [whole[:2], whole[1:]]
    assert [len(one) for one in turns.cut(pieces, 9000, 0)] == [1, 1, 0]
    start, middle, end = turns.cut(pieces, 9500, 0)
    assert [len(one) for one in (start, middle, end)] == [2, 1, 0]
    assert middle[0][:, 2] == pytest.approx([950, 1000], abs=0.1)
    assert [len(one) for one in turns.cut(pieces, 9500, 500)] == [2, 0, 1]


# --- Storage ------------------------------------------------------------------------------------------------------


def test_in_sql(records):
    records(procedure(legs((0, 20_000), (90, 20_000))))
    con = duckdb.connect()
    aero.views(con)
    query = "SELECT p.name, t.fix, round(t.angle), t.speed_kt FROM procedure_turns t JOIN procedures p USING (set, uid)"
    assert con.sql(query).fetchall() == [("TEST 1A", "F1", 90, 250)]


def test_a_set_that_was_stored_without_turns(records):
    found = records(procedure(legs((0, 20_000), (90, 20_000))))
    (found.folder / "procedure_turns.parquet").unlink()
    legs_file = found.folder / "procedure_legs.parquet"
    table = pq.read_table(legs_file, partitioning=None)
    pq.write_table(table.drop_columns(["corner_start_m", "corner_end_m"]), legs_file)
    (old,) = aero.sets()
    assert aero.damaged() == []
    assert turns_of(old) == []
    assert kinds(old) == [(0, None, "solid"), (1, None, "solid")]
    con = duckdb.connect()
    aero.views(con)
    assert con.sql("SELECT count(*) FROM procedure_turns").fetchall() == [(0,)]
    assert con.sql("SELECT count(corner_end_m), count(*) FROM procedure_legs").fetchall() == [(0, 2)]


def test_a_set_without_procedures_has_empty_tables(records):
    found = records(Procedure("p", "WORDS", "sid", "x", [], description="Climb."))
    assert lines_of(found) == []
