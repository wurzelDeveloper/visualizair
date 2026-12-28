"""How airspaces are put together from parts, limits and classes. All files are made up."""

from __future__ import annotations

import pytest
import shapely
from aixm.builder import Read, airspace, arc, box, circle, component, layer, levels, note, part, surface
from shapely.geometry import Point

from visualizair.aero.model import Limit

GERMAN_TITLE = "urn:aixm:Airspace(gml:timePosition=2026-01-01T00:00:00Z;aixm:designator=XX2;aixm:name=SOUTH)"


def bounds(volume) -> tuple[float, ...]:
    return tuple(round(value, 6) for value in volume.geometry.bounds)


# ---------------------------------------------------------------- parts


def test_a_union_of_parts_keeps_the_limits_of_each_part(tmp_path):
    found = Read(
        tmp_path,
        airspace("low", component(box(0, 0, 1, 1), "GND", "2500 FT MSL"), type="PART"),
        airspace("high", component(box(1, 0, 2, 1), "1500 FT MSL", "65 FL STD"), type="PART"),
        airspace(
            "whole",
            component(parts=[part("low")], lower=None, upper=None, operation="BASE", sequence=1),
            component(parts=[part("high")], lower=None, upper=None, operation="UNION", sequence=2),
            type="TMA",
        ),
    )
    assert levels(found["WHOLE"]) == [(None, "GND", "2500 ft MSL"), (None, "1500 ft MSL", "FL 65")]
    assert [bounds(volume) for volume in found["WHOLE"].volumes] == [(0, 0, 1, 1), (1, 0, 2, 1)]
    # The parts are there on their own, with the kind of the whole and a pointer to it.
    assert found["LOW"].kind == "tma"
    assert found["LOW"].source_type == "PART"
    assert found["LOW"].parts_of == ["whole"]
    assert found["WHOLE"].parts_of == []
    assert found["WHOLE"].incomplete is None


def test_parts_with_the_same_limits_become_one_shape_without_a_wall(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", component(box(0, 0, 1, 1)), type="CTR_P"),
        airspace("b", component(box(1, 0, 2, 1)), type="CTR_P"),
        airspace("whole", component(parts=[part("a")]), component(parts=[part("b")])),
    )
    (volume,) = found["WHOLE"].volumes
    assert volume.geometry.equals(shapely.box(0, 0, 2, 1))
    assert found["A"].kind == "ctr"


def test_a_chain_of_parts_without_an_end_costs_only_itself(tmp_path):
    chain = [airspace(f"a{n}", component(parts=[part(f"a{n + 1}")])) for n in range(700)]
    found = Read(
        tmp_path,
        *chain,
        airspace("a700", component(box(0, 0, 1, 1))),
        airspace("b", component(box(2, 0, 3, 1))),
    )
    assert len(found["B"].volumes) == 1 and len(found["A690"].volumes) == 1
    assert "A0" not in found.airspaces
    assert any("over more than 50 steps" in issue.detail for issue in found.issues)


def test_only_the_outline_of_another_airspace(tmp_path):
    """UK: the shape is that of the control zone, but the limits stand here."""
    found = Read(
        tmp_path,
        airspace("zone", component(box(0, 0, 1, 1), "GND", "2500 FT MSL")),
        airspace("radio", component(parts=[part("zone", outline=True)], upper="6000 FT MSL"), type="R"),
    )
    assert levels(found["RADIO"]) == [(None, "GND", "6000 ft MSL")]
    assert bounds(found["RADIO"].volumes[0]) == (0, 0, 1, 1)
    assert found["ZONE"].parts_of == []


def test_limits_beside_a_whole_reference_are_not_used_but_reported(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", component(box(0, 0, 1, 1), upper="2500 FT MSL"), type="PART"),
        airspace("whole", component(parts=[part("a")], lower=None, upper="9999 FT MSL")),
    )
    assert levels(found["WHOLE"]) == [(None, "GND", "2500 ft MSL")]
    assert "limits_of_part_used" in found.codes()


def test_a_missing_part_is_said_on_the_airspace_and_on_those_made_of_it(tmp_path):
    found = Read(
        tmp_path,
        airspace("north", component(box(0, 1, 1, 2)), type="PART"),
        airspace(
            "zone",
            component(parts=[part("north")]),
            component(parts=[part("gone", title=GERMAN_TITLE)]),
        ),
        airspace("around", component(parts=[part("zone", outline=True)]), type="R"),
    )
    assert found["ZONE"].incomplete == "the part XX2 SOUTH is not in the file"
    assert bounds(found["ZONE"].volumes[0]) == (0, 1, 1, 2)
    assert "XX2 SOUTH" in found["AROUND"].incomplete
    assert found["NORTH"].incomplete is None


def test_nothing_but_missing_parts_is_rejected(tmp_path):
    found = Read(
        tmp_path,
        airspace("zone", component(parts=[part("gone")])),
        airspace("ok", component(box(0, 0, 1, 1))),
    )
    assert list(found.airspaces) == ["OK"]
    (issue,) = [issue for issue in found.issues if issue.severity == "rejected"]
    assert (issue.code, issue.name, issue.native_id) == ("no_shape", "ZONE", "zone")
    assert "gone is not in the file" in issue.detail


def test_airspaces_that_are_made_of_each_other_do_not_hang(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", component(parts=[part("b")])),
        airspace("b", component(parts=[part("a")]), component(box(0, 0, 1, 1))),
        airspace("self", component(parts=[part("self")])),
    )
    assert "SELF" not in found.airspaces
    assert "made of itself" in found["B"].incomplete


def test_an_airspace_without_any_shape_is_rejected_with_a_reason(tmp_path):
    found = Read(tmp_path, airspace("a"), airspace("b", component()))
    assert not found.airspaces
    assert sorted(issue.name for issue in found.issues if issue.severity == "rejected") == ["A", "B"]


# ---------------------------------------------------------------- operations


def minus(*holes: str, lower="GND", upper="5000 FT MSL") -> str:
    steps = [
        component(parts=[part(hole)], lower=None, upper=None, operation="SUBTR", sequence=number)
        for number, hole in enumerate(holes, 2)
    ]
    return airspace("a", component(box(0, 0, 10, 10), lower, upper, operation="BASE", sequence=1), *steps)


def test_a_subtracted_part_with_all_levels_is_a_hole(tmp_path):
    found = Read(tmp_path, airspace("hole", component(box(4, 4, 6, 6), "GND", "UNL")), minus("hole"))
    (volume,) = found["A"].volumes
    assert not volume.geometry.intersects(Point(5, 5))
    assert volume.geometry.area == pytest.approx(96)
    # What is cut out is no part.
    assert found["HOLE"].parts_of == []


def test_a_subtracted_part_only_counts_between_its_limits(tmp_path):
    """The levels below and above the hole stay whole."""
    found = Read(
        tmp_path, airspace("hole", component(box(4, 4, 6, 6), "1000 FT MSL", "2000 FT MSL")), minus("hole")
    )
    by_levels = {
        (lower, upper): volume.geometry.area
        for (_, lower, upper), volume in zip(levels(found["A"]), found["A"].volumes, strict=True)
    }
    assert by_levels == {
        ("GND", "1000 ft MSL"): pytest.approx(100),
        ("1000 ft MSL", "2000 ft MSL"): pytest.approx(96),
        ("2000 ft MSL", "5000 ft MSL"): pytest.approx(100),
    }


def test_a_subtracted_part_outside_changes_nothing(tmp_path):
    found = Read(
        tmp_path,
        airspace("above", component(box(4, 4, 6, 6), "60 FL STD", "100 FL STD")),
        airspace("beside", component(box(20, 4, 22, 6))),
        minus("above", "beside"),
    )
    assert levels(found["A"]) == [(None, "GND", "5000 ft MSL")]
    assert found["A"].volumes[0].geometry.equals(shapely.box(0, 0, 10, 10))


def test_the_order_of_operations_is_that_of_their_numbers(tmp_path):
    """First without the hole, then the island in it: 100 - 36 + 4."""
    found = Read(
        tmp_path,
        airspace("hole", component(box(2, 2, 8, 8))),
        airspace("island", component(box(4, 4, 6, 6))),
        airspace(
            "a",
            component(parts=[part("island")], operation="UNION", sequence=3),
            component(parts=[part("hole")], operation="SUBTR", sequence=2),
            component(box(0, 0, 10, 10), operation="BASE", sequence=1),
        ),
    )
    assert sum(volume.geometry.area for volume in found["A"].volumes) == pytest.approx(68)


def test_an_intersection_is_what_both_have(tmp_path):
    found = Read(
        tmp_path,
        airspace("other", component(box(5, 5, 15, 15), "1000 FT MSL", "UNL")),
        airspace(
            "a",
            component(box(0, 0, 10, 10), "GND", "5000 FT MSL", operation="BASE", sequence=1),
            component(parts=[part("other")], lower=None, upper=None, operation="INTERS", sequence=2),
        ),
    )
    assert levels(found["A"]) == [(None, "1000 ft MSL", "5000 ft MSL")]
    assert bounds(found["A"].volumes[0]) == (5, 5, 10, 10)


def test_an_operation_that_is_not_known_is_never_ignored(tmp_path):
    found = Read(
        tmp_path,
        airspace(
            "a",
            component(box(0, 0, 1, 1), sequence=1),
            component(box(5, 0, 6, 1), sequence=2, operation="OTHER:XOR"),
        ),
    )
    assert 'operation "OTHER:XOR" is not known' in found["A"].incomplete


# ---------------------------------------------------------------- classes


def test_classes_by_level(tmp_path):
    """Spain: three classes above each other. The part of the volume without a class stays, without a class."""
    found = Read(
        tmp_path,
        airspace(
            "a",
            layer("E", "1000 FT MSL", "2000 FT MSL"),
            layer("D", "2000 FT MSL", "4000 FT MSL"),
            layer("A", "4000 FT MSL", "8000 FT MSL"),
            component(box(0, 0, 1, 1), "GND", "8000 FT MSL"),
            type="TMA",
        ),
    )
    assert sorted(levels(found["A"]), key=str) == [
        ("A", "4000 ft MSL", "8000 ft MSL"),
        ("D", "2000 ft MSL", "4000 ft MSL"),
        ("E", "1000 ft MSL", "2000 ft MSL"),
        (None, "GND", "1000 ft MSL"),
    ]


def test_a_class_without_levels_counts_for_everything(tmp_path):
    found = Read(tmp_path, airspace("a", layer("C"), component(box(0, 0, 1, 1))))
    assert levels(found["A"]) == [("C", "GND", "3000 ft MSL")]


def test_a_class_is_cut_at_the_limits_of_the_airspace(tmp_path):
    found = Read(
        tmp_path,
        airspace(
            "a",
            layer("D", "GND", "4000 FT MSL"),
            layer("C", "4000 FT MSL", "245 FL STD"),
            layer("A", "245 FL STD", "460 FL STD"),
            component(box(0, 0, 1, 1), "1000 FT MSL", "100 FL STD"),
        ),
    )
    assert levels(found["A"]) == [("D", "1000 ft MSL", "4000 ft MSL"), ("C", "4000 ft MSL", "FL 100")]
    (issue,) = [issue for issue in found.issues if issue.code == "class_outside"]
    assert issue.detail.startswith("class A from FL 245 to FL 460 is outside")


def test_a_class_without_a_limit_ends_with_the_airspace(tmp_path):
    """Spain, CTR BARCELONA: "D up to FL 75" and "E from the ground", and in both the other limit is only a sentence. Without
    any limit, flights at every height above would count as inside."""
    found = Read(
        tmp_path,
        airspace(
            "a",
            layer("D", None, "75 FL STD"),
            layer("E", "GND", None),
            component(box(0, 0, 1, 1), "GND", "75 FL STD"),
        ),
    )
    assert levels(found["A"]) == [
        ("D", "GND, limit of class D not published", "FL 75"),
        ("E", "GND", "FL 75, limit of class E not published"),
    ]


def test_levels_above_the_classes_stay_also_beside_a_missing_limit(tmp_path):
    """Spain, TMA ASTURIAS: published up to FL 245, the classes up to FL 155, the lower limit "that of each sector"."""
    found = Read(
        tmp_path,
        airspace(
            "a",
            layer("D", None, "145 FL STD"),
            layer("C", "145 FL STD", "155 FL STD"),
            component(box(0, 0, 1, 1), None, "245 FL STD"),
        ),
    )
    assert levels(found["A"]) == [
        ("D", "not published", "FL 145"),
        ("C", "FL 145", "FL 155"),
        (None, "FL 155", "FL 245"),
    ]


def test_an_airspace_does_not_disappear_if_no_class_fits(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", layer("C", "100 FL STD", "200 FL STD"), component(box(0, 0, 1, 1), None, "50 FL STD")),
    )
    assert levels(found["A"]) == [(None, "not published", "FL 50")]


def test_two_classes_without_levels_are_not_guessed(tmp_path):
    """UK: class D while the tower is open, and G at other times."""
    found = Read(tmp_path, airspace("a", layer("D"), layer("G"), component(box(0, 0, 1, 1))))
    assert levels(found["A"]) == [(None, "GND", "3000 ft MSL")]
    assert "classes_without_levels" in found.codes()
    assert "classes D, G" in found["A"].remarks


def test_each_part_brings_its_own_class(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", layer("C"), component(box(0, 0, 1, 1)), type="PART"),
        airspace("b", layer("D"), component(box(1, 0, 2, 1)), type="PART"),
        airspace("whole", component(parts=[part("a")]), component(parts=[part("b")])),
    )
    assert [icao_class for icao_class, *_ in levels(found["WHOLE"])] == ["C", "D"]


def test_the_reference_of_a_limit_may_stand_in_the_layer_of_the_class_only(tmp_path):
    """Spain: 1000 FT without a reference on the volume, "above ground, over the sea above mean sea level" in the class."""
    found = Read(
        tmp_path,
        airspace(
            "a",
            layer("E", "1000 FT OTHER:AGL_AMSL", "145 FL STD"),
            component(box(0, 0, 1, 1), "1000 FT", "145 FL STD"),
        ),
    )
    assert levels(found["A"]) == [("E", "1000 ft AGL, over the sea: AMSL", "FL 145")]


# ---------------------------------------------------------------- limits


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("GND", Limit(0, "FT", "SFC")),
        ("0 FT SFC", Limit(0, "FT", "SFC")),
        ("UNL", Limit(unlimited=True)),
        ("999 FL STD", Limit(999, "FL", "STD", unlimited=True)),
        ("660 FL STD", Limit(660, "FL", "STD")),
        ("65 FL", Limit(65, "FL", "STD")),
        ("2500 FT SFC", Limit(2500, "FT", "SFC")),
        ("2500 FT MSL", Limit(2500, "FT", "MSL")),
        ("900 M MSL", Limit(900, "M", "MSL")),
        ("300 SM STD", Limit(300, "M", "STD")),
        ("2500 FT", Limit(2500, "FT")),
        ("1000 FT OTHER:AGL_AMSL", Limit(1000, "FT", "SFC", "over the sea: AMSL")),
        ("1000 FT OTHER:QFE", Limit(1000, "FT", "OTHER:QFE")),
        ("CEILING", Limit(note="ceiling")),
        (None, Limit()),
    ],
)
def test_limits(tmp_path, given, expected):
    """What is not published stays so, and is never taken for unlimited or for the ground."""
    found = Read(tmp_path, airspace("a", component(box(0, 0, 1, 1), upper=given)))
    assert found["A"].volumes[0].upper == expected


def test_second_limits_and_notes_on_limits_are_kept_in_words(tmp_path):
    second = (
        '<aixm:minimumLimit uom="FT">1000</aixm:minimumLimit>'
        "<aixm:minimumLimitReference>SFC</aixm:minimumLimitReference>"
    )
    shape = component(
        box(0, 0, 1, 1),
        "2000 FT MSL",
        None,
        notes=second + note("; <p>lower limit&nbsp;of the TMA</p> ; ", "distvertUpper"),
    )
    found = Read(
        tmp_path,
        airspace(
            "a",
            shape.replace("&nbsp;", "&amp;nbsp;").replace("<p>", "&lt;p&gt;").replace("</p>", "&lt;/p&gt;"),
        ),
    )
    (volume,) = found["A"].volumes
    assert volume.lower.note == "at least 1000 FT SFC"
    assert volume.upper == Limit(note="lower limit of the TMA")
    assert found["A"].remarks is None


def test_hair_thin_holes_between_arcs_of_two_parts_disappear(tmp_path):
    """Two parts that share an arc have it with corners at different places."""
    inner = surface(arc((10, 50), 10, 33.3, 393.3))
    ring = surface(circle((10, 50), 30), holes=[circle((10, 50), 10)])
    found = Read(
        tmp_path,
        airspace("inner", component(inner), type="PART"),
        airspace("ring", component(ring), type="PART"),
        airspace("all", component(parts=[part("ring")]), component(parts=[part("inner")])),
    )
    assert len(found["RING"].volumes[0].geometry.interiors) == 1
    (volume,) = found["ALL"].volumes
    assert volume.geometry.geom_type == "Polygon" and not volume.geometry.interiors
