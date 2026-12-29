"""Departures, arrivals and approaches from AIXM files. Airports, fixes and runways are made up.

Around 0 degrees north and 10 degrees east, 0.1 degrees are 11 km in all directions, so that lines are easy to think of.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest
from aixm.builder import (
    Read,
    area,
    departure,
    feature,
    fix,
    flown,
    height,
    leg,
    link,
    message,
    note,
    place,
    tag,
    trajectory,
    transition,
)
from aixm.builder import read as read_files

from visualizair.aero.aixm.curves import WGS84, distance
from visualizair.aero.aixm.tracks import Tracks
from visualizair.aero.heights import text
from visualizair.aero.model import Hold, Issue, Leg, Limit, Procedure

A, B, C = (10.0, 0.0), (10.2, 0.0), (10.2, 0.2)


def procedure(folder, *features: str) -> Procedure:
    (found,) = Read(folder, *features).procedures.values()
    return found


def legs(folder, *features: str) -> list[Leg]:
    """Of the only part of the only procedure."""
    (part,) = procedure(folder, *features).parts
    return part.legs


def corners(leg: Leg) -> list[tuple[float, float]]:
    return [(round(x, 4) + 0.0, round(y, 4) + 0.0) for x, y in leg.path.coords]


def point(id: str, name: str, at: tuple[float, float], *content: str) -> str:
    return feature("DesignatedPoint", id, tag("designator", name), tag("type", "ICAO"), place(*at), *content)


# ---------------------------------------------------------------- a departure with everything


def test_a_departure_has_all_its_fields(tmp_path):
    found = Read(
        tmp_path,
        departure(
            "P",
            "ALPHA4B",
            tag("name", "XXAA ALPHA FOUR BRAVO"),
            tag("RNAV", "YES"),
            tag("instruction", "Climb on course\n     090° to BRAVO;\n   LT to ALPHA."),
            *(
                f"<aixm:aircraftCharacteristic><aixm:AircraftCharacteristic>{tag('aircraftLandingCategory', one)}"
                "</aixm:AircraftCharacteristic></aixm:aircraftCharacteristic>"
                for one in "BA"
            ),
            note("WATCH OUT   FOR BIRDS."),
            note("Watch out for birds."),
            note("RADAR REQUIRED"),
            transition("l1", "l2", type="COMMON", name="ALPHA", runways="05 23"),
            runways="05 23",
        ),
        leg("l1", "CF", fix("start", "b", "BRAVO"), flown(A, B), height("ABOVE_LOWER", "700 FT MSL")),
        leg(
            "l2",
            "TF",
            fix("start", "a", "ALPHA", over="YES"),
            flown(B, C),
            height("BETWEEN", "4000 FT MSL", "100 FL STD"),
            tag("speedLimit", 220, uom="KT") + tag("speedInterpretation", "BELOW_UPPER"),
            tag("course", 0.123456) + tag("courseType", "TRUE_BRG"),
            tag("length", 12, uom="NM"),
            tag("turnDirection", "LEFT"),
            note("CLEARANCE LIMIT"),
        ),
    )
    one = found.procedures["ALPHA 4B"]
    assert (one.native_id, one.kind, one.designator, one.airport) == ("p", "sid", "ALPHA4B", "XXAA")
    assert (one.runways, one.rnav, one.source_type) == (["05", "23"], True, "StandardInstrumentDeparture")
    assert one.description == "Climb on course 090° to BRAVO; LT to ALPHA."
    assert one.remarks == "for aircraft of categories A, B; WATCH OUT FOR BIRDS; RADAR REQUIRED"
    assert one.incomplete is None
    assert one.valid_from == dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert one.document.name == "part1.xml"
    (part,) = one.parts
    assert (part.name, part.role, part.runways) == ("ALPHA", "common", ["05", "23"])
    first, second = part.legs
    assert (first.type, first.start, first.end, first.height_rule) == ("CF", None, "BRAVO", "at_or_above")
    assert (second.type, second.start, second.end, second.fly_over) == ("TF", "BRAVO", "ALPHA", True)
    assert (second.height_rule, text(second.lower), text(second.upper)) == (
        "between",
        "4000 ft MSL",
        "FL 100",
    )
    assert (second.speed_kt, second.speed_rule, second.turn) == (220, "at_or_below", "left")
    assert (second.course, second.length_m, second.remarks) == (0.12, 22224, "CLEARANCE LIMIT")
    assert corners(first) == [A, B] and corners(second) == [B, C]
    assert found.match.contents == [("departure routes (SID)", 1)]
    assert not found.issues


@pytest.mark.parametrize(
    ("designator", "name"),
    [
        ("ALPHA4B", "ALPHA 4B"),
        ("ABC1Z", "ABC 1Z"),
        ("XXAA2C", "XXAA 2C"),
        ("WEST", "WEST"),
        ("ALPHA 4B", "ALPHA 4B"),
    ],
)
def test_names_of_departures_are_those_of_pilots(tmp_path, designator, name):
    assert procedure(tmp_path, departure("p", designator)).name == name


@pytest.mark.parametrize(
    ("given", "designator", "name"),
    [
        ("I105-Z: ILS-Z RWY05", "I105-Z", "ILS-Z RWY05"),
        ("HL05-- : XXAA RNP RWY 05  (LNAV) ", "HL05", "RNP RWY 05 (LNAV)"),
        ("I105: XXAA - ILS RWY05", "I105", "ILS RWY05"),
        ("ILS05", None, "ILS05"),
        ("XXAA", None, "XXAA"),
    ],
)
def test_names_of_approaches(tmp_path, given, designator, name):
    text = feature(
        "InstrumentApproachProcedure", "p", tag("name", given), link("airportHeliport", "x", "XXAA")
    )
    found = procedure(tmp_path, text)
    assert (found.kind, found.designator, found.name) == ("approach", designator, name)


def test_an_airport_without_a_code_beside_the_reference_is_looked_up(tmp_path):
    airport = feature("AirportHeliport", "airport", tag("designator", "XXAA"))
    assert procedure(tmp_path, departure("p", "WEST", airport=""), airport).airport == "XXAA"
    assert procedure(tmp_path, departure("p", "WEST", airport="Oldtown EDDH airport")).airport == "EDDH"
    assert procedure(tmp_path, departure("p", "WEST", airport="Oldtown")).airport is None


def test_runways_without_a_name_beside_the_reference_are_looked_up(tmp_path):
    text = feature("StandardInstrumentDeparture", "p", tag("designator", "WEST"))
    runway = area("takeoff", "23").replace(' xlink:title="23"', "")
    text = text.replace("<aixm:designator>", f"{runway}<aixm:designator>")
    named = feature("RunwayDirection", "rwy23", tag("designator", "23"))
    assert procedure(tmp_path, text, named).runways == ["23"]
    assert procedure(tmp_path, text).runways == []


# ---------------------------------------------------------------- parts


def test_the_parts_of_an_approach_are_in_the_order_of_flight(tmp_path):
    ends = {"m": "MISSED", "f": "FINAL", "a": "APPROACH"}
    parts = [transition(id, type=type, name=f"{type} 1", text=f"Do {id}.") for id, type in ends.items()]
    one = procedure(
        tmp_path,
        feature("InstrumentApproachProcedure", "p", tag("name", "ILS05"), *parts),
        leg("m", "TF", fix("end", "x", "XRAY"), flown(B, C), feature_name="MissedApproachLeg"),
        leg("f", "TF", fix("end", "r", "RW05", role="FAF"), flown(A, B), feature_name="FinalLeg"),
        leg("a", "IF", fix("start", "i", "INDIA", role="IAF"), feature_name="ArrivalFeederLeg"),
    )
    assert [(part.role, part.name) for part in one.parts] == [
        ("approach", "APPROACH 1"),
        ("final", None),
        ("missed", None),
    ]
    assert one.description == "Missed approach: Do m. FINAL 1: Do f. APPROACH 1: Do a."
    assert [part.legs[0].remarks for part in one.parts] == [
        "initial approach fix",
        "final approach fix",
        None,
    ]


def test_legs_are_in_the_order_of_their_numbers(tmp_path):
    turned = transition("l1", "l2").replace(">10<", ">1000<")
    found = legs(
        tmp_path,
        departure("p", "WEST", turned),
        leg("l1", "TF", fix("start", "c", "CHARLIE"), flown(B, C)),
        leg("l2", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
    )
    assert [one.end for one in found] == ["BRAVO", "CHARLIE"]


def test_a_procedure_in_words_only_is_kept(tmp_path):
    empty = [transition("l1", name="ALPHA"), note("Not at night.")]
    reason = note(
        "No detailed or complete SegmentLeg-Data for this procedure is yet available. Ask somebody."
    )
    one = procedure(tmp_path, departure("p", "WEST", *empty, reason), leg("l1", "TF"))
    assert (one.parts, one.remarks) == ([], "Not at night")
    assert one.incomplete == "The file only names this procedure and does not give its way."
    one = procedure(tmp_path, departure("p", "WEST", tag("instruction", "Fly west.")))
    assert (one.description, one.incomplete) == ("Fly west.", "The file gives its way only in words.")


def test_legs_that_are_there_but_cannot_be_drawn_are_not_called_missing(tmp_path):
    """The user can add the file with the waypoints or legs, if he knows that they are what is missing."""
    one = procedure(
        tmp_path,
        departure("p", "WEST", tag("instruction", "Fly west."), transition("l1", "l2", "gone")),
        leg("l1", "IF", fix("start", "b", "BRAVO")),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), height("ABOVE_LOWER", "5000 FT MSL")),
    )
    assert [leg.end for leg in one.parts[0].legs] == ["BRAVO", "CHARLIE"]
    assert one.incomplete == (
        "None of its 3 legs can be drawn, because the files give no line that can be read, and too little to know the"
        " way without it. 1 of them is missing in these files."
    )
    one = procedure(tmp_path, departure("p", "WEST", transition("l1")))
    assert one.incomplete == (
        "Its only leg is missing in these files. The publisher may have another file with the legs."
    )


def test_references_may_name_the_file(tmp_path):
    listed = transition("l1").replace("urn:uuid:", "XX_Leg.xml#uuid.")
    assert corners(legs(tmp_path, departure("p", "WEST", listed), leg("l1", "TF", flown(A, B)))[0]) == [A, B]


@pytest.mark.parametrize("type", ["APPROACH", "FINAL", "MISSED", "RWY", "EN_ROUTE", "ENGINE_OUT", "OTHER:X"])
@pytest.mark.parametrize("name", ["StandardInstrumentDeparture", "StandardInstrumentArrival"])
def test_every_procedure_can_have_every_phase(tmp_path, name, type):
    """The standard has one list of phases for all of them."""
    text = feature(
        name, "p", tag("designator", "WEST"), transition("l1", type="COMMON"), transition("l2", type=type)
    )
    lines = [leg("l1", "TF", flown(A, B)), leg("l2", "TF", flown(B, C))]
    assert len(procedure(tmp_path, text, *lines).parts) == 2


def test_a_mistake_in_one_procedure_does_not_stop_the_others(tmp_path, monkeypatch):
    make = Tracks.procedure

    def procedure_or_mistake(self, data):
        if data.name == "WEST":
            raise ValueError("oops")
        return make(self, data)

    monkeypatch.setattr(Tracks, "procedure", procedure_or_mistake)
    found = Read(tmp_path, departure("p", "WEST"), departure("q", "EAST"))
    assert list(found.procedures) == ["EAST"]
    (issue,) = found.issues
    assert (issue.severity, issue.code, issue.name) == ("rejected", "unreadable", "WEST")


def test_procedures_and_legs_may_be_in_different_files(tmp_path):
    first = message(departure("p", "WEST", transition("l1")))
    _, records = read_files(
        tmp_path, first, message(leg("l1", "TF", fix("end", "b", "B"), flown(A, B))), first
    )
    double, one = records
    assert corners(one.parts[0].legs[0]) == [A, B]
    assert isinstance(double, Issue) and double.detail.startswith("1 procedures are there more than once")


def test_references_by_the_id_in_the_file_may_lead_forward(tmp_path):
    here = lambda text: text.replace("urn:uuid:", "#id.")  # noqa: E731
    renamed = [
        here(text).replace('gml:id="uuid.', 'gml:id="id.')
        for text in (
            departure("p", "WEST", transition("l1")),
            leg("l1", "TF", fix("start", "b"), flown(A, B)),
            point("b", "BRAVO", B),
        )
    ]
    # The key is another one than the id.
    texts = [text.replace("</gml:identifier>", "-key</gml:identifier>") for text in renamed]
    assert legs(tmp_path, *texts)[0].end == "BRAVO"


# ---------------------------------------------------------------- which end of a leg a fix belongs to


def names(found: list[Leg]) -> list[tuple[str | None, str | None]]:
    return [(one.start, one.end) for one in found]


def test_the_only_fix_of_a_leg_is_its_end(tmp_path):
    """Germany: the start point is the fix of ARINC 424, where legs of most types end."""
    found = legs(
        tmp_path,
        departure("p", "WEST", transition("l1", "l2", "l3", "l4")),
        leg("l1", "IF", fix("start", "a", "ALPHA")),
        leg("l2", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l3", "FM", fix("start", "b", "BRAVO"), flown(B, C)),
        leg("l4", "CF", fix("start", "a", "ALPHA"), flown(C, A)),
    )
    assert names(found) == [(None, "ALPHA"), ("ALPHA", "BRAVO"), ("BRAVO", None), (None, "ALPHA")]
    # The place of ALPHA is in no file, but a line ends there.
    assert [one.position for one in found] == [A, B, None, A]


def test_the_same_fix_at_both_ends_is_the_end(tmp_path):
    """The last leg of a part names its fix twice, sometimes once as a navaid and once as a waypoint beside it."""
    found = legs(
        tmp_path,
        departure("p", "WEST", transition("l1", "l2")),
        leg("l1", "IF", fix("start", "a", "ALPHA")),
        leg("l2", "TF", fix("start", "b", "BRAVO"), fix("end", "nav1"), flown(A, B)),
        point("a", "ALPHA", A),
        point("b", "BRAVO", B),
        feature("Navaid", "nav1", tag("designator", "BVO"), tag("type", "NDB"), place(B[0] + 0.0003, B[1])),
    )
    assert names(found) == [(None, "ALPHA"), ("ALPHA", "BRAVO")]


def test_files_that_use_start_and_end_as_the_standard_says(tmp_path):
    found = legs(
        tmp_path,
        departure("p", "WEST", transition("l1", "l2", "l3")),
        leg("l1", "TF", fix("start", "a", "ALPHA"), fix("end", "b", "BRAVO"), flown(A, B)),
        leg("l2", "TF", fix("start", "b", "BRAVO"), fix("end", "c", "CHARLIE"), flown(B, C)),
        leg("l3", "CA", fix("start", "c", "CHARLIE"), flown(C, A)),
    )
    assert names(found) == [("ALPHA", "BRAVO"), ("BRAVO", "CHARLIE"), ("CHARLIE", None)]


def test_a_fix_without_a_name_gets_it_from_the_waypoints(tmp_path):
    texts = [departure("p", "WEST", transition("l1")), leg("l1", "TF", fix("end", "b"), flown(A, B))]
    assert legs(tmp_path, *texts)[0].end is None
    assert legs(tmp_path, *texts, point("b", "BRAVO", B))[0].end == "BRAVO"


def test_a_title_that_describes_the_feature(tmp_path):
    title = "urn:aixm:DesignatedPoint(aixm:type=ICAO;aixm:designator=BRAVO;name=FAF;location=urn:x(pos=1 2))"
    texts = [departure("p", "WEST", transition("l1")), leg("l1", "TF", fix("end", "b", title), flown(A, B))]
    assert legs(tmp_path, *texts)[0].end == "BRAVO"


# ---------------------------------------------------------------- lines without gaps


def two_legs(folder, first: str, second: str, *more: str) -> Procedure:
    return procedure(folder, departure("p", "WEST", transition("l1", "l2")), first, second, *more)


def test_a_line_that_begins_after_the_turn_is_made_longer(tmp_path):
    """The file leaves out the turn at a fix that is passed with a cut corner."""
    late = (10.2, 0.03)
    one = two_legs(
        tmp_path,
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown(late, C)),
    )
    longer = one.parts[0].legs[1]
    assert corners(longer) == [B, late, C]
    assert (longer.remarks, longer.calculated_m) == (None, pytest.approx(distance(B, late), abs=0.1))
    assert one.incomplete is None


def test_a_line_that_begins_before_the_fix_is_cut(tmp_path):
    one = two_legs(
        tmp_path,
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown((10.2, -0.05), C)),
    )
    assert corners(one.parts[0].legs[1]) == [B, C]
    assert one.parts[0].legs[1].calculated_m == 0


@pytest.mark.parametrize("published", ["LEFT", None])
def test_the_turn_between_two_lines_is_the_arc_that_touches_both(tmp_path, published):
    """From the east to the north with a radius of 5 km."""
    centre = WGS84.fwd(*B, 0, 5000)[:2]
    begin = WGS84.fwd(*centre, 90, 5000)[:2]
    goal = WGS84.fwd(*begin, 0, 20_000)[:2]
    one = two_legs(
        tmp_path,
        leg("l1", "CA", flown(A, B)),
        leg("l2", "DF", fix("start", "c", "CHARLIE"), flown(begin, goal), tag("turnDirection", published)),
    )
    first, second = one.parts[0].legs
    turn = list(second.path.coords)
    assert turn[0] == pytest.approx(first.path.coords[-1]) and turn[-1] == pytest.approx(goal)
    assert len(turn) > 10
    assert all(abs(distance(centre, place) - 5000) < 5 for place in turn[:-1])
    assert one.incomplete is None
    # The file does not have it, and that is said.
    assert (first.remarks, first.calculated_m) == (None, 0)
    assert second.remarks == "turn at its beginning calculated"
    assert second.calculated_m == pytest.approx(math.pi / 2 * 5000, rel=0.01)


def test_a_long_way_round_needs_no_published_side(tmp_path):
    """Three quarters of a circle to the right: only one of the two sides touches both lines."""
    centre = WGS84.fwd(*B, 180, 3000)[:2]
    begin = WGS84.fwd(*centre, 270, 3000)[:2]
    one = two_legs(
        tmp_path, leg("l1", "CA", flown(A, B)), leg("l2", "VM", flown(begin, WGS84.fwd(*begin, 0, 9000)[:2]))
    )
    turn = one.parts[0].legs[1].path
    assert WGS84.geometry_length(turn) == pytest.approx(1.5 * math.pi * 3000 + 9000, rel=0.01)


def test_a_gap_that_cannot_be_closed_stays_and_is_said(tmp_path):
    one = two_legs(
        tmp_path,
        leg("l1", "CA", flown(A, B)),
        leg("l2", "DF", fix("start", "c", "CHARLIE"), flown((10.5, 0.0), (10.5, 0.2))),
    )
    assert corners(one.parts[0].legs[1]) == [(10.5, 0.0), (10.5, 0.2)]
    assert one.incomplete == "Its line has a gap, because the file leaves out the way between two legs."


def test_corners_beside_each_other_give_no_direction(tmp_path):
    """The first two corners are one metre apart, so between them the line may go anywhere."""
    one = two_legs(
        tmp_path,
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown((10.23, 0.0), (10.23, -0.00001), (10.4, 0.0))),
    )
    assert WGS84.geometry_length(one.parts[0].legs[1].path) == pytest.approx(distance(B, (10.4, 0)), abs=5)


def test_a_gap_of_a_few_metres_is_no_turn(tmp_path):
    """The next line begins 60 m behind the fix, almost beside the first one: that would fit to a full circle."""
    behind = (B[0] - 0.00054, 0.0)
    one = two_legs(
        tmp_path,
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown(behind, (B[0] - 0.00004, 0.00001), (10.4, 0.0))),
    )
    assert WGS84.geometry_length(one.parts[0].legs[1].path) == pytest.approx(distance(B, (10.4, 0)), abs=150)
    assert one.incomplete is None


def test_a_line_of_the_first_fix_belongs_to_the_first_leg(tmp_path):
    one = two_legs(
        tmp_path,
        leg("l1", "IF", fix("start", "a", "ALPHA"), flown(A, B), height(None, "500 FT MSL")),
        leg("l2", "CA", flown(B, C)),
    )
    first, second = one.parts[0].legs
    assert (first.path, first.position, first.lower.value) == (None, None, 500)
    assert corners(second) == [A, B, C]


def approach(*missed: str) -> str:
    """Its final approach is the leg "f"."""
    parts = [transition(*missed, type="MISSED"), transition("f", type="FINAL")]
    return feature("InstrumentApproachProcedure", "p", tag("name", "ILS05"), *parts)


FINAL = leg("f", "TF", fix("end", "r", "RW05"), flown(A, B), feature_name="FinalLeg")


@pytest.mark.parametrize("names_the_runway", [True, False])
def test_a_missed_approach_turns_away_from_the_direction_of_the_final_one(tmp_path, names_the_runway):
    centre = WGS84.fwd(*B, 0, 4000)[:2]
    begin = WGS84.fwd(*centre, 90, 4000)[:2]
    goal = WGS84.fwd(*begin, 0, 20_000)[:2]
    one = procedure(
        tmp_path,
        approach("m1", "m2") if names_the_runway else approach("m2"),
        FINAL,
        leg("m1", "IF", fix("start", "r", "RW05"), feature_name="MissedApproachLeg"),
        leg("m2", "DF", fix("start", "c", "CHARLIE"), flown(begin, goal), feature_name="MissedApproachLeg"),
    )
    path = one.parts[1].legs[-1].path
    assert one.incomplete is None
    assert path.coords[0] == pytest.approx(B)
    assert WGS84.geometry_length(path) == pytest.approx(math.pi / 2 * 4000 + 20_000, rel=0.01)


def test_a_missed_approach_that_begins_above_the_runway_is_cut(tmp_path):
    missed = leg("m", "CA", flown((10.195, 0.0), (10.3, 0.0)), feature_name="MissedApproachLeg")
    one = procedure(tmp_path, approach("m"), FINAL, missed)
    assert corners(one.parts[1].legs[0]) == [B, (10.3, 0.0)]


def test_a_missed_approach_that_climbs_mostly_before_the_runway_keeps_its_line(tmp_path):
    """Otherwise its whole climb would be in the few metres that are left behind the runway."""
    missed = leg("m", "CA", flown((10.19, 0.0), (10.201, 0.0)), feature_name="MissedApproachLeg")
    one = procedure(tmp_path, approach("m"), FINAL, missed)
    assert corners(one.parts[1].legs[0]) == [(10.19, 0.0), (10.201, 0.0)]
    assert one.incomplete is None


def test_a_missed_approach_far_away_from_the_final_one_stays_where_it_is(tmp_path):
    """It may begin at the missed approach point, which is not always the end of the final approach."""
    missed = leg("m", "CA", flown((10.5, 0.0), (10.5, 0.2)), feature_name="MissedApproachLeg")
    one = procedure(tmp_path, approach("m"), FINAL, missed)
    assert corners(one.parts[1].legs[0]) == [(10.5, 0.0), (10.5, 0.2)]
    assert one.incomplete is None


def test_a_hold_keeps_its_line_and_the_way_goes_on_from_its_fix(tmp_path):
    use = f"""<aixm:holding><aixm:HoldingUse>{link("theHoldingPattern", "h")}</aixm:HoldingUse></aixm:holding>"""
    pattern = feature(
        "HoldingPattern",
        "h",
        tag("turnDirection", "LEFT"),
        tag("speedLimit", 230, uom="KT"),
        "<aixm:outboundLegSpan_endTime><aixm:HoldingPatternDuration><aixm:duration uom='SEC'>90</aixm:duration>"
        "</aixm:HoldingPatternDuration></aixm:outboundLegSpan_endTime>",
    )
    found = legs(
        tmp_path,
        departure("p", "WEST", transition("l1", "l2", "l3")),
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", "HM", fix("start", "b", "BRAVO"), flown((10.2, -0.08), B), use),
        leg("l3", "TF", fix("start", "c", "CHARLIE"), flown(B, C)),
        pattern,
    )
    assert names(found) == [(None, "BRAVO"), ("BRAVO", "BRAVO"), ("BRAVO", "CHARLIE")]
    assert found[1].remarks == "holding pattern: left turns, 1.5 min, max 230 kt"
    assert corners(found[1]) == [(10.2, -0.08), B] and corners(found[2]) == [B, C]
    assert found[1].hold == Hold("left", minutes=1.5, speed_kt=230)
    assert found[0].hold is None


def test_what_a_holding_pattern_says_for_drawing_it(tmp_path):
    use = f"""<aixm:holding><aixm:HoldingUse>{link("theHoldingPattern", "h")}</aixm:HoldingUse></aixm:holding>"""
    minutes = tag("duration", 1.5, uom="MIN")

    def hold(*content, of_leg=""):
        pattern = feature("HoldingPattern", "h", *content) if content else ""
        given = leg("l1", "HM", fix("start", "b", "BRAVO"), minutes, of_leg, use)
        (one,) = legs(tmp_path, departure("p", "WEST", transition("l1")), given, pattern)
        return one.hold

    span = """<aixm:outboundLegSpan_endDistance><aixm:HoldingPatternDistance><aixm:length uom="KM">9</aixm:length>
      </aixm:HoldingPatternDistance></aixm:outboundLegSpan_endDistance>"""
    found = hold(
        tag("outboundCourse", 30.5),
        tag("outboundCourseType", "TRUE_TRACK"),
        tag("lowerLimit", 90, uom="FL"),
        tag("lowerLimitReference", "STD"),
        span,
    )
    assert found == Hold(length_m=9000, course=210.5, lower=Limit(90, "FL", "STD"))
    # A magnetic course is not enough, and nobody knows what the inbound one is measured from.
    found = hold(tag("outboundCourse", 30), tag("outboundCourseType", "MAG_TRACK"), tag("inboundCourse", 210))
    assert found == Hold(minutes=1.5)
    # The course of the leg counts first, because some files mix up both directions of the hold.
    both = tag("outboundCourse", 210) + tag("outboundCourseType", "TRUE_BRG")
    assert hold(both, of_leg=course(210)).course is None
    # The leg says how long, also if the holding pattern is in another file.
    assert hold() == Hold(minutes=1.5)
    # A length counts before a time. The core takes it from the leg.
    assert hold(of_leg=tag("length", 5, uom="NM")) == Hold()
    assert hold(tag("speedLimit", 425, uom="KM_H")).speed_kt == 229.5


def test_an_arc_with_a_fixed_radius(tmp_path):
    segment = """<gml:ArcByCenterPoint numArc="1"><gml:pos>0.1 10</gml:pos><gml:radius uom="[nmi_i]">6</gml:radius>
      <gml:startAngle uom="deg">180</gml:startAngle><gml:endAngle uom="deg">90</gml:endAngle></gml:ArcByCenterPoint>"""
    (one,) = legs(
        tmp_path,
        departure("p", "WEST", transition("l1")),
        leg("l1", "RF", fix("start", "b", "BRAVO"), trajectory(segment)),
    )
    line = list(one.path.coords)
    assert line[0][0] == pytest.approx(10) and line[-1][1] == pytest.approx(0.1, abs=1e-4)
    assert all(distance((10, 0.1), place) == pytest.approx(6 * 1852, abs=1) for place in line)


# ---------------------------------------------------------------- legs without a line


def without_line(folder, type: str, *content: str) -> Procedure:
    """The second leg, from BRAVO in the east of ALPHA to CHARLIE in the north of BRAVO, has none."""
    return two_legs(
        folder,
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", type, fix("start", "c", "CHARLIE"), *content),
        point("c", "CHARLIE", C),
    )


def course(degrees: float, type: str = "TRUE_TRACK") -> str:
    return tag("course", degrees) + tag("courseType", type)


@pytest.mark.parametrize(
    ("type", "content", "drawn"),
    [
        ("TF", "", True),
        ("CF", course(1), True),
        ("CF", course(30), False),
        ("CF", "", False),
        # A turn by 90 degrees before it goes there directly: nobody knows how wide it is.
        ("DF", "", False),
        ("RF", "", False),
    ],
)
def test_a_missing_line_is_drawn_only_if_it_must_be_straight(tmp_path, type, content, drawn):
    one = without_line(tmp_path, type, content)
    first, second = one.parts[0].legs
    assert (second.end, second.position) == ("CHARLIE", C)
    if drawn:
        assert corners(second) == [B, C] and one.incomplete is None
        assert second.calculated_m == pytest.approx(distance(B, C), abs=0.1)
    else:
        assert second.path is None
        assert one.incomplete == "1 of its 2 legs is not drawn, because the file gives no line for it."


def test_references_that_lead_nowhere_are_counted(tmp_path):
    one = procedure(
        tmp_path,
        departure("p", "WEST", transition("l1", "gone", "lost")),
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
    )
    assert one.incomplete == "2 of its 3 legs are not drawn, because the file gives no line for them."


# ---------------------------------------------------------------- heights, speeds, courses


@pytest.mark.parametrize(
    ("given", "rule", "remarks"),
    [
        (height("AT_LOWER", "3000 FT MSL"), "at", None),
        (height("BELOW_UPPER", None, "100 FL STD"), "at_or_below", None),
        (height(None, "3000 FT MSL"), None, None),
        (height("BETWEEN", "3000 FT MSL"), "at_or_above", None),
        (height("ABOVE_LOWER"), None, None),
        (height("AS_ASSIGNED", "3000 FT MSL"), None, "height as assigned by air traffic control"),
        (height("RECOMMENDED", "3000 FT MSL"), None, "height recommended"),
        (height("OTHER:STRANGE", "3000 FT MSL"), None, None),
    ],
)
def test_rules_for_heights(tmp_path, given, rule, remarks):
    texts = [departure("p", "WEST", transition("l1")), leg("l1", "TF", flown(A, B), given)]
    (one,) = legs(tmp_path, *texts)
    assert (one.height_rule, one.remarks) == (rule, remarks)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (tag("speedLimit", 463, uom="KM_H") + tag("speedInterpretation", "AT_LOWER"), (250.0, "at", None)),
        (tag("speedLimit", 200, uom="KT"), (200, None, None)),
        (tag("speedLimit", 0.8, uom="MACH"), (None, None, "speed 0.8 MACH")),
        (tag("speedLimit", 200, uom="KT") + tag("speedReference", "TAS"), (200, None, "speed is TAS")),
        (tag("speedLimit", "fast", uom="KT"), (None, None, "speed fast KT")),
    ],
)
def test_speeds(tmp_path, given, expected):
    (one,) = legs(tmp_path, departure("p", "WEST", transition("l1")), leg("l1", "TF", flown(A, B), given))
    assert (one.speed_kt, one.speed_rule, one.remarks) == expected


def test_a_magnetic_course_is_not_taken_for_a_true_one(tmp_path):
    texts = [departure("p", "WEST", transition("l1")), leg("l1", "CA", flown(A, B), course(87, "MAG_TRACK"))]
    (one,) = legs(tmp_path, *texts)
    assert (one.course, one.remarks) == (None, "course 087.0° (magnetic)")


# ---------------------------------------------------------------- shapes that the standard also allows


def test_a_part_with_a_line_of_its_own(tmp_path):
    whole = transition(name="ALPHA").replace(
        "</aixm:ProcedureTransition>", f"{flown(A, B)}</aixm:ProcedureTransition>"
    )
    (one,) = legs(tmp_path, departure("p", "WEST", whole))
    assert (corners(one), one.type) == ([A, B], None)


def test_legs_that_know_their_procedure_which_does_not_list_them(tmp_path):
    one = procedure(
        tmp_path,
        departure("p", "WEST"),
        leg("l1", None, flown(A, B)),
        leg("l2", None, flown(B, C), of="other"),
    )
    assert [corners(leg) for part in one.parts for leg in part.legs] == [[A, B]]
    assert one.incomplete == "The file does not say in which order its legs follow each other."


@pytest.mark.parametrize(
    "line",
    [
        '<aixm:trajectory xlink:href="#somewhere"/>',
        trajectory("<gml:Clothoid><gml:pos>0 10</gml:pos></gml:Clothoid>"),
        trajectory("<gml:GeodesicString><gml:posList>0 10 0 10 0</gml:posList></gml:GeodesicString>"),
        trajectory("<gml:GeodesicString><gml:posList>0 10 95 10</gml:posList></gml:GeodesicString>"),
    ],
)
def test_a_line_that_cannot_be_read_costs_only_itself(tmp_path, line):
    found = Read(
        tmp_path,
        departure("p", "WEST", transition("l1", "l2")),
        leg("l1", "TF", fix("start", "b", "BRAVO"), line),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown(B, C)),
    )
    one = found.procedures["WEST"]
    assert [leg.path is None for leg in one.parts[0].legs] == [True, False]
    (issue,) = [issue for issue in found.issues if issue.code == "unreadable_line"]
    assert issue.severity == "warning" and "DepartureLeg" in issue.detail


@pytest.mark.parametrize("points", [[A], [A, A]])
def test_a_line_without_length_is_none(tmp_path, points):
    one = two_legs(
        tmp_path,
        leg("l1", "CA", flown(*points)),
        leg("l2", "TF", fix("start", "c", "CHARLIE"), flown(B, C)),
    )
    assert [corners(leg) for leg in one.parts[0].legs] == [[B, C]]
    assert one.incomplete == "1 of its 2 legs is not drawn, because the file gives no line for it."


@pytest.mark.parametrize("points", [[C], [C, C]])
@pytest.mark.parametrize("type", ["TF", "IF", "CA"])
def test_a_line_of_one_place_does_not_stop_the_file(tmp_path, type, points):
    """Also as the second leg, where the way before it leads somewhere."""
    texts = [
        leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)),
        leg("l2", type, fix("start", "c", "CHARLIE"), flown(*points)),
    ]
    first, second = two_legs(tmp_path, *texts, point("c", "CHARLIE", C)).parts[0].legs
    assert corners(first) == [A, B]
    assert (corners(second) == [B, C]) if type == "TF" else second.path is None


def test_positions_instead_of_references(tmp_path):
    place = "<aixm:pointChoice_position><aixm:Point><gml:pos>0.2 10.2</gml:pos></aixm:Point></aixm:pointChoice_position>"
    end = f"<aixm:endPoint><aixm:TerminalSegmentPoint>{place}</aixm:TerminalSegmentPoint></aixm:endPoint>"
    one = two_legs(tmp_path, leg("l1", "TF", fix("start", "b", "BRAVO"), flown(A, B)), leg("l2", "TF", end))
    assert corners(one.parts[0].legs[1]) == [B, C]


def test_nothing_is_said_not_to_be_read_that_is(tmp_path):
    found = Read(tmp_path, departure("p", "WEST", transition("l1")), leg("l1", "TF", flown(A, B)))
    assert not found.issues
    other = Read(
        tmp_path, departure("p", "WEST"), feature("SafeAltitudeArea", "s", tag("safeAreaType", "MSA"))
    )
    assert [issue.detail for issue in other.issues] == ["1 minimum sector altitudes"]


def test_only_holding_patterns_that_no_procedure_uses_are_not_read(tmp_path):
    use = f"""<aixm:holding><aixm:HoldingUse>{link("theHoldingPattern", "h")}</aixm:HoldingUse></aixm:holding>"""
    given = departure("p", "WEST", transition("l1")), leg("l1", "HM", fix("start", "b", "BRAVO"), use)
    found = Read(tmp_path, *given, feature("HoldingPattern", "h"))
    assert not [issue for issue in found.issues if issue.code == "not_read_yet"]
    assert not [label for label, _ in found.match.contents if "holding" in label]
    found = Read(tmp_path, *given, *(feature("HoldingPattern", name) for name in ("h", "i", "j")))
    label = "holding patterns that no procedure uses"
    assert [issue.detail for issue in found.issues if issue.code == "not_read_yet"] == [f"2 {label}"]
    assert (f"{label}, not read yet", 2) in found.match.contents


def test_what_is_odd_about_airports_is_not_reported(tmp_path):
    """The UK has points on runways without a position. They are only read for procedures that refer to them."""
    empty = tag("location", "<aixm:ElevatedPoint><aixm:elevation>5</aixm:elevation></aixm:ElevatedPoint>")
    found = Read(tmp_path, departure("p", "WEST"), feature("RunwayCentrelinePoint", "r", empty))
    assert [issue.code for issue in found.issues] == ["not_read_yet"]


# ---------------------------------------------------------------- points


def test_visual_reporting_points_know_their_airport(tmp_path):
    def visual(id: str, *notes: str) -> str:
        words = tag("name", "XXAA NOVEMBER 1") + link("airportHeliport", "airport", "XXAA")
        return point(id, "N1", A, words, *map(note, notes))

    found = Read(tmp_path, visual("a", "VRP", "Above the bridge."))
    one = found.points["NOVEMBER 1"]
    assert (one.kind, one.ident, one.airports, one.remarks) == ("vfr", "N1", ["XXAA"], "Above the bridge.")
    assert Read(tmp_path, visual("a", "VRPX")).points["NOVEMBER 1"].kind == "ifr"


def test_a_point_with_only_a_designator_has_no_second_name(tmp_path):
    one = Read(tmp_path, point("a", "ALPHA", A)).points["ALPHA"]
    assert (one.ident, one.airports, one.remarks) == (None, [], None)
