"""Heights, times, shapes and covered parts, each on its own."""

import math

import pytest
import shapely
from shapely.geometry import LineString, MultiPolygon, Polygon, box

from visualizair.aero import covered, geometry, heights, times
from visualizair.aero.covered import Body, Candidate, Level
from visualizair.aero.model import Activation, Limit, Period

# --- Heights ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "metres", "basis", "text"),
    [
        (Limit(245, "FL", "STD"), 7467.6, "pressure", "FL 245"),
        (Limit(2500, "FT", "SFC"), 762, "above_ground", "2500 ft AGL"),
        (Limit(2500, "FT", "MSL"), 762, "msl", "2500 ft MSL"),
        (Limit(300, "M", "MSL"), 300, "msl", "300 m MSL"),
        (Limit(300, "M", "W84"), 300, "ellipsoid", "300 m above the WGS84 ellipsoid"),
        (Limit(0, "FT", "SFC"), 0, "surface", "GND"),
        (Limit(0, "FT", "MSL"), 0, "msl", "0 ft MSL"),
        (Limit(4500, "FT", None), 1371.6, "assumed_msl", "4500 ft (reference not published)"),
        (Limit(5000, "FT", "OTHER:AGL_AMSL"), 1524, "assumed_msl", "5000 ft OTHER:AGL_AMSL"),
        (Limit(950, "FL", "STD"), 28956, "pressure", "FL 950"),
        # Unlimited, not published and a unit that nobody knows have no metres, for three different reasons.
        (Limit(999, "FL", "STD", unlimited=True), None, "unlimited", "unlimited"),
        (Limit(), None, "missing", "not published"),
        (Limit(note="as per AUP"), None, "missing", "not published, as per AUP"),
        (Limit(3, "OTHER:MILE", "MSL"), None, "missing", "3 OTHER:MILE (unit not known)"),
        (Limit(2500, "FT", "MSL", "at least 1000 ft AGL"), 762, "msl", "2500 ft MSL, at least 1000 ft AGL"),
    ],
)
def test_heights(limit, metres, basis, text):
    assert heights.metres(limit) == (None if metres is None else pytest.approx(metres))
    assert (heights.basis(limit), heights.text(limit)) == (basis, text)


@pytest.mark.parametrize(
    ("limit", "code"),
    [
        (Limit(3, "OTHER:MILE", "MSL"), "unknown_unit"),
        (Limit(3, None, "MSL"), "unknown_unit"),
        (Limit(3, "FT", "OTHER:AGL_AMSL"), "unknown_reference"),
        (Limit(3, "FT", None), "reference_not_published"),
        (Limit(180, "FL", "MSL"), "unusual_reference"),
        (Limit("high", "FT", "MSL"), "unreadable_limit"),
        (Limit(math.nan, "FT", "MSL"), "unreadable_limit"),
    ],
)
def test_odd_heights_are_reported(limit, code):
    assert [found for found, _ in heights.problems(limit)] == [code]


def test_usual_heights_are_not_reported():
    for limit in (Limit(245, "FL", "STD"), Limit(0, "FT", "SFC"), Limit(), Limit(unlimited=True)):
        assert heights.problems(limit) == []


# --- Times --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("period", "text"),
    [
        (Period("MON", "SAT", start="04:45", end="23:00"), "Mon to Sat, 04:45 to 23:00 UTC"),
        (
            Period("ANY", from_date="03-27", to_date="10-29", start="09:00", end="19:00"),
            "09:00 to 19:00 UTC, 27 Mar to 29 Oct",
        ),
        (Period("SAT", "SUN"), "Sat to Sun"),
        (Period(start="00:00", end="24:00"), "every day, all day"),
        (
            Period("HOL", start="10:00", end="12:00", zone="local"),
            "public holidays, 10:00 to 12:00 local time",
        ),
        (
            Period(start_event="SR", start_offset=-30, end_event="SS", end_offset=30),
            "30 min before sunrise to 30 min after sunset",
        ),
        (
            Period("MON", start="06:00", start_event="SR", start_which="LATEST", end="18:00"),
            "Mon, 06:00 or sunrise, whichever is later, to 18:00 UTC",
        ),
        (Period("FRI", start="08:00", end="10:00", zone=None), "Fri, 08:00 to 10:00 (time zone not stated)"),
        (
            Period(start="08:00", end="10:00", summer_time=True),
            "08:00 to 10:00 UTC (one hour earlier in summer)",
        ),
        (Period(from_date="SDLST", to_date="EDLST"), "start of summer time to end of summer time"),
        (
            Period(from_date="2026-12-24", to_date="2026-12-24", start="08:00", end="10:00"),
            "08:00 to 10:00 UTC, 24 Dec 2026",
        ),
    ],
)
def test_one_period(period, text):
    assert times.describe([Activation(periods=[period])]) == text


def test_conditions_exclusions_and_notes():
    working = Period("MON", "FRI", start="07:00", end="15:00")
    holidays = Period("HOL", excluded=True)
    found = times.describe(
        [
            Activation("notam", [working, holidays], "ask  TOWER\nfirst"),
            Activation("on_request", note="On request"),
        ]
    )
    assert (
        found == "by NOTAM; Mon to Fri, 07:00 to 15:00 UTC; not public holidays; ask TOWER first; on request"
    )
    assert times.describe([]) is None


def test_equal_days_one_after_the_other_are_joined():
    def days(*names, **hours):
        return [Period(name, start="07:00", end="22:30", **hours) for name in names]

    found = [*days("MON", "TUE", "WED", "THU"), Period("FRI", start="07:00", end="12:00")]
    text = times.describe([Activation(periods=found)])
    assert text == "Mon to Thu, 07:00 to 22:30 UTC; Fri, 07:00 to 12:00 UTC"
    text = times.describe(
        [Activation(periods=[*days("MON"), *days("WED", "THU"), *days("FRI", excluded=True)])]
    )
    assert text == "Mon, 07:00 to 22:30 UTC; Wed to Thu, 07:00 to 22:30 UTC; not Fri, 07:00 to 22:30 UTC"
    assert times.describe([Activation(periods=days("SUN", "MON"))]).startswith("Sun, 07:00")


def test_what_the_text_can_only_repeat_is_reported():
    period = Period("OTHER:FULL_MOON", start="dusk")
    text = times.describe([Activation("sometimes", [period])])
    assert "OTHER:FULL_MOON" in text and "dusk" in text and "sometimes" in text
    codes = [code for code, _ in times.problems([Activation("sometimes", [period])])]
    assert codes == ["unknown_activation", "unknown_time"]


# --- Shapes -------------------------------------------------------------------------------------------------------


def test_a_plain_shape_stays_as_it_is():
    clockwise = Polygon([(9, 53), (9, 54), (10, 54), (10, 53)], [[(9.2, 53.2), (9.4, 53.2), (9.4, 53.4)]])
    shape, done = geometry.clean(clockwise)
    assert done == []
    assert shape.equals(clockwise)
    # The page draws the inside edge on the left of each line.
    assert shape.exterior.is_ccw and not shape.interiors[0].is_ccw


def test_a_shape_over_180_degrees_is_cut_there():
    hole = [(179.8, 1), (-179.8, 1), (-179.8, 2), (179.8, 2)]
    shape, done = geometry.clean(Polygon([(170, 0), (-170, 0), (-170, 10), (170, 10)], [hole]))
    assert [code for _, code, _ in done] == ["cut_at_180"]
    assert shape.is_valid
    assert shape.area == pytest.approx(20 * 10 - 0.4 * 1)
    assert sorted(part.bounds for part in shape.geoms) == [(-180, 0, -170, 10), (170, 0, 180, 10)]


def test_longitudes_from_0_to_360_come_home():
    shape, _ = geometry.clean(box(185, 10, 195, 20))
    assert shape.bounds == (-175, 10, -165, 20)


@pytest.mark.parametrize("pole", [90, -90])
def test_a_shape_around_a_pole_is_closed_along_it(pole):
    edge = pole * 2 / 3
    shape, _ = geometry.clean(Polygon([(x, edge) for x in range(-180, 180, 30)]))
    assert shape.is_valid
    assert shape.area == pytest.approx(360 * 30)
    assert shape.covers(shapely.Point(12, pole * 0.9))


def test_a_small_repair_is_a_note_and_a_large_one_a_warning():
    spike = Polygon([(0, 0), (10, 0), (10, 10), (5, 10), (5, 10.01), (5.01, 9.99), (0, 10)])
    shape, done = geometry.clean(spike)
    assert shape.is_valid and [(severity, code) for severity, code, _ in done] == [("info", "shape_repaired")]
    bow_tie = Polygon([(0, 0), (10, 10), (10, 0), (0, 9)])
    shape, done = geometry.clean(bow_tie)
    assert shape.is_valid and [(severity, code) for severity, code, _ in done] == [
        ("warning", "shape_changed")
    ]
    assert "%" in done[0][2]


@pytest.mark.parametrize(
    ("shape", "code"),
    [
        (None, "no_shape"),
        (Polygon(), "no_shape"),
        (LineString([(0, 0), (1, 1)]), "no_area"),
        (Polygon([(0, 0), (1, 1), (0, 0)]), "no_area"),
        (box(0, 80, 10, 95), "impossible_position"),
        (box(500_000, 0, 500_100, 10), "impossible_position"),
        (Polygon([(0, 0), (1, 0), (math.inf, 1)]), "impossible_position"),
    ],
)
def test_what_is_no_area_is_refused(shape, code):
    with pytest.raises(geometry.ShapeError) as reason:
        geometry.clean(shape)
    assert reason.value.args[0] == code


def test_the_label_lies_inside_and_in_the_widest_part():
    horseshoe = Polygon([(0, 0), (10, 0), (10, 10), (9, 10), (9, 4), (1, 4), (1, 10), (0, 10)])
    far = MultiPolygon([horseshoe, box(20, 0, 21, 1)])
    for longitude, latitude in geometry.label_positions([horseshoe, far]):
        assert horseshoe.contains(shapely.Point(longitude, latitude))
        assert latitude < 4
    assert geometry.label_positions([]).shape == (0, 2)


# --- Covered parts --------------------------------------------------------------------------------------------------

GROUND = Level(0, "surface", "GND")


def msl(metres):
    return Level(metres, "msl", f"{metres} m MSL")


def flight_level(level):
    return Level(level * 30.48, "pressure", f"FL {level}")


def candidate(uid, *bodies, parts_of=(), kind="tma", group="controlled"):
    return Candidate(uid, kind, group, bodies, parts_of)


LOW = msl(1000)


def body(shape, lower=GROUND, upper=LOW, icao_class="D"):
    return Body(shape, lower, upper, icao_class)


BIG, SMALL = box(0, 0, 10, 10), box(1, 1, 3, 3)


def covering(part, *wholes):
    return covered.covered([part, *wholes]).get(part.uid)


def test_a_part_is_covered_only_in_area_height_and_class():
    part = candidate("part", body(SMALL, msl(300), msl(900)), parts_of=["whole"])
    assert covering(part, candidate("whole", body(BIG))) == "whole"
    assert covering(part, candidate("whole", body(box(2, 0, 10, 10)))) is None
    assert covering(part, candidate("whole", body(BIG, upper=msl(800)))) is None
    assert covering(part, candidate("whole", body(BIG, lower=msl(400)))) is None
    assert covering(part, candidate("whole", body(BIG, icao_class="C"))) is None
    assert covering(part, candidate("whole", body(BIG, icao_class=None))) is None
    assert (
        covering(part, candidate("whole", body(BIG, upper=Level(None, "unlimited", "unlimited")))) == "whole"
    )


def test_missing_heights_cover_nothing():
    missing = Level(None, "missing", "not published")
    part = candidate("part", body(SMALL), parts_of=["whole"])
    assert covering(part, candidate("whole", body(BIG, missing, missing))) is None


def test_heights_from_different_references_are_not_compared():
    part = candidate("part", body(SMALL, upper=msl(900)), parts_of=["whole"])
    assert covering(part, candidate("whole", body(BIG, upper=flight_level(100)))) is None
    assert (
        covering(part, candidate("whole", body(BIG, upper=Level(1000, "above_ground", "1000 m AGL")))) is None
    )


def test_an_area_inside_another_is_not_a_part_of_it():
    """A danger area in a control zone, and also a small TMA in a large one, unless the source says so."""
    assert covering(candidate("small", body(SMALL)), candidate("whole", body(BIG))) is None


def test_another_kind_does_not_cover():
    """A filter for the kind of the part would show neither."""
    part = candidate("part", body(SMALL), parts_of=["whole"], kind="ctr")
    assert covering(part, candidate("whole", body(BIG))) is None


def test_volumes_of_the_whole_count_together():
    part = candidate("part", body(SMALL, msl(100), msl(900)), parts_of=["whole"])
    side_by_side = candidate("whole", body(box(0, 0, 2, 10)), body(box(2, 0, 10, 10)))
    stacked = candidate("whole", body(BIG, msl(0), msl(500)), body(BIG, msl(500), msl(1000)))
    with_a_hole = candidate("whole", body(BIG, msl(0), msl(500)), body(BIG, msl(600), msl(1000)))
    assert covering(part, side_by_side) == "whole"
    assert covering(part, stacked) == "whole"
    assert covering(part, with_a_hole) is None


def test_the_one_that_is_visible_in_the_end_is_named():
    found = covered.covered(
        [
            candidate("inner", body(SMALL), parts_of=["middle"]),
            candidate("middle", body(box(0, 0, 5, 5)), parts_of=["whole"]),
            candidate("whole", body(BIG)),
        ]
    )
    assert found == {"inner": "whole", "middle": "whole"}


def test_two_equal_ones_do_not_make_each_other_disappear():
    found = covered.covered(
        [candidate("a", body(BIG), parts_of=["b"]), candidate("b", body(BIG), parts_of=["a", "nobody"])]
    )
    assert found == {"a": "b"}
