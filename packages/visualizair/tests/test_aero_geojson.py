"""Own GeoJSON files: what is proposed, what must be confirmed, and what becomes of it."""

import json
from pathlib import Path

import pytest

from visualizair import aero


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


SQUARE = {"type": "Polygon", "coordinates": [[[9, 53], [10, 53], [10, 54], [9, 54], [9, 53]]]}


def feature(geometry=SQUARE, **properties):
    return {"type": "Feature", "properties": properties, "geometry": geometry}


@pytest.fixture
def file(tmp_path):
    def make(*features, name="areas.geojson", **more):
        path = tmp_path / name
        path.write_text(
            json.dumps({"type": "FeatureCollection", "features": features, **more}), encoding="utf-8"
        )
        return path

    return make


def test_the_properties_are_proposed(file):
    path = file(
        feature(**{"Name": "A", "Lower Limit": "GND", "ceiling": "FL 100", "Class": "D", "colour": 1}),
        feature({"type": "Point", "coordinates": [9, 53]}, Name="P"),
    )
    seen = aero.inspect([path])
    assert (seen.reader, seen.confirm) == ("geojson", [])
    assert seen.contents == [("areas", 1), ("points", 1)]
    options = {name: option["default"] for name, option in seen.options["properties"].items()}
    assert (options["name"], options["lower"], options["upper"]) == ("Name", "Lower Limit", "ceiling")
    assert options["icao_class"] == "Class"
    assert "ceiling" in seen.options["properties"]["upper"]["enum"]
    assert any("colour" in note for note in seen.notes)
    found = aero.add([path])
    (volume,) = found.table("volumes").to_pylist()
    assert (volume["lower_text"], volume["upper_text"], volume["icao_class"]) == ("GND", "FL 100", "D")
    assert found.table("points")["name"].to_pylist() == ["P"]
    assert found.answer()["title"] == "areas"


def test_what_the_file_leaves_open_must_be_confirmed(file):
    path = file(feature(name="A", floor=1000, ceiling=2000))
    assert aero.inspect([path]).confirm == ["unit", "reference"]
    with pytest.raises(
        aero.AeroError, match=r"confirm first: unit \(.*--set unit=ft --set ['\"]reference=not known['\"]"
    ):
        aero.add([path])
    found = aero.add([path], {"unit": "m", "reference": "AGL"})
    (volume,) = found.table("volumes").to_pylist()
    assert (volume["lower_value"], volume["lower_unit"], volume["lower_ref"]) == (1000, "M", "SFC")
    assert volume["upper_basis"] == "above_ground"
    unknown = aero.add([path], {"unit": "ft", "reference": "not known"}).table("volumes").to_pylist()[0]
    assert unknown["upper_basis"] == "assumed_msl"
    assert aero.inspect([file(feature(name="A", ceiling="FL 100"), name="one.geojson")]).confirm == ["lower"]


def test_areas_without_heights_need_no_question(file):
    """A region of a study is an area and nothing else."""
    path = file(feature(), feature(id=5))
    assert aero.inspect([path]).confirm == []
    found = aero.add([path], {"default_kind": "sector"})
    rows = found.table("airspaces").to_pylist()
    assert [row["kind"] for row in rows] == ["sector", "sector"]
    assert "areas 1" in {row["name"] for row in rows}
    assert {row["upper_basis"] for row in found.table("volumes").to_pylist()} == {"missing"}


@pytest.mark.parametrize(
    ("value", "text", "metres"),
    [
        ("FL 100", "FL 100", 3048),
        ("fl95", "FL 95", 2895.6),
        ("2500 ft MSL", "2500 ft MSL", 762),
        ("2,500ft AMSL", "2500 ft MSL", 762),
        ("2500 AGL", "2500 ft AGL", 762),
        ("500 m", "500 m", 500),
        ("SFC", "GND", 0),
        ("UNL", "unlimited", None),
        ("", "not published", None),
        (None, "not published", None),
    ],
)
def test_heights_as_people_write_them(file, value, text, metres):
    path = file(feature(name="A", lower="GND", upper=value))
    found = aero.add([path], {"unit": "ft", "reference": "not known"})
    (volume,) = found.table("volumes").to_pylist()
    assert volume["upper_text"].startswith(text)
    assert volume["upper_m"] == (metres if metres is None else pytest.approx(metres))


def test_a_height_that_is_none_is_reported(file):
    path = file(feature(name="A", lower="GND", upper="see NOTAM"))
    found = aero.add([path])
    issue = found.issues()[0]
    assert (issue["severity"], issue["code"]) == ("warning", "unreadable_limit")
    assert "see NOTAM" in issue["detail"]
    assert found.table("volumes")["upper_text"].to_pylist() == ['not published, "see NOTAM"']
    assert found.table("volumes")["upper_basis"].to_pylist() == ["missing"]


def test_kinds_are_recognised_and_others_named_once(file):
    path = file(
        *(
            feature(name=str(n), type=kind)
            for n, kind in enumerate(("CTR", "r", "Class", "castle", "castle"))
        ),
    )
    found = aero.add([path])
    kinds = {row["name"]: row["kind"] for row in found.table("airspaces").to_pylist()}
    assert kinds == {"0": "ctr", "1": "restricted", "2": "class_area", "3": "other", "4": "other"}
    (issue,) = found.issues()
    assert (issue["code"], issue["detail"].endswith(": castle")) == ("unknown_kind", True)


def test_records_that_are_no_areas(file):
    several = {"type": "GeometryCollection", "geometries": []}
    path = file(feature(name="A"), feature(several, name="B"), feature(None, name="C"), "nothing")
    found = aero.add([path])
    assert found.answer()["counts"]["airspaces"] == 1
    assert found.answer()["counts"]["rejected"] == 3


def test_another_coordinate_system_is_refused(file):
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}}
    with pytest.raises(aero.AeroError, match="another coordinate system"):
        aero.inspect([file(feature(), crs=crs)])
    crs["properties"]["name"] = "urn:ogc:def:crs:OGC:1.3:CRS84"
    assert aero.inspect([file(feature(), crs=crs)]).reader == "geojson"
    metres = {"type": "Polygon", "coordinates": [[[5e5, 5e6], [6e5, 5e6], [6e5, 6e6], [5e5, 5e6]]]}
    # Without a word about it: the numbers say it.
    with pytest.raises(aero.AeroError, match="another coordinate system: 500000, 5000000 is no place"):
        aero.inspect([file(feature(metres), feature(None), "nothing")])
    assert aero.inspect([file(feature(metres), feature())]).reader == "geojson"


def test_a_file_can_be_a_single_shape(tmp_path):
    path = tmp_path / "My region.json"
    path.write_text(json.dumps(SQUARE))
    found = aero.add([path])
    assert found.table("airspaces")["name"].to_pylist() == ["My region 1"]


def test_the_id_of_an_area_does_not_depend_on_its_place(file):
    first, second = feature(name="A"), feature(name="B")
    one = aero.add([file(first, second, name="one.geojson")]).table("airspaces").to_pylist()
    two = aero.add([file(second, first, name="two.geojson")]).table("airspaces").to_pylist()
    assert {(row["name"], row["uid"]) for row in one} == {(row["name"], row["uid"]) for row in two}


def test_wrong_options_are_explained(file):
    with pytest.raises(Exception, match="unit"):
        aero.add([file(feature(name="A", lower=1, upper=2))], {"unit": "miles", "reference": "MSL"})


# --- Lines and points --------------------------------------------------------------------------------------------


def line(*corners, **properties):
    kind = "MultiLineString" if isinstance(corners[0][0], list | tuple) else "LineString"
    return feature({"type": kind, "coordinates": corners}, **properties)


def point(x, y, **properties):
    return feature({"type": "Point", "coordinates": [x, y]}, **properties)


def legs_of(found):
    return [
        (row["part"], row["start_fix"], row["end_fix"]) for row in found.table("procedure_legs").to_pylist()
    ]


def test_a_line_becomes_a_procedure(file):
    path = file(
        line(
            *((9, 53), (9.1, 53.1), (9.3, 53.1)),
            **{"Name": "Route West", "Art": "VFR-Route", "Flugplatz": "xxmf", "Piste": "RWY 5/23"},
            **{"upper": "2000 ft MSL", "Bemerkung": "not at night"},
        )
    )
    seen = aero.inspect([path])
    assert (seen.contents, seen.confirm, seen.notes) == ([("routes and other lines", 1)], [], [])
    found = aero.add([path])
    (row,) = found.table("procedures").to_pylist()
    assert (row["name"], row["kind"], row["airport"]) == ("Route West", "vfr_route", "XXMF")
    assert (row["runways"], row["remarks"], row["source_type"]) == (["05", "23"], "not at night", "VFR-Route")
    # One leg for the whole line, however many corners it has.
    (leg,) = found.table("procedure_legs").to_pylist()
    assert (leg["height_rule"], leg["upper_text"], leg["end_height_m"]) == (
        *("at_or_below", "2000 ft MSL"),
        pytest.approx(609.6),
    )
    assert found.issues() == []


@pytest.mark.parametrize(
    ("limits", "rule", "metres"),
    [
        ({"lower": "1000 ft MSL"}, "at_or_above", 304.8),
        ({"upper": "1000 ft MSL"}, "at_or_below", 304.8),
        ({"lower": "1000 ft MSL", "upper": "1000 ft MSL"}, "at", 304.8),
        ({"lower": "1000 ft MSL", "upper": "2000 ft MSL"}, "between", 304.8),
        # From the ground up to a height is no lowest height, so it is not drawn on the ground.
        ({"lower": "GND", "upper": "2000 ft MSL"}, "at_or_below", 609.6),
        ({"lower": "1000 ft MSL", "upper": "UNL"}, "at_or_above", 304.8),
        ({}, None, None),
    ],
)
def test_the_limits_of_a_line(file, limits, rule, metres):
    path = file(line((9, 53), (9, 54), name="A", **limits))
    assert aero.inspect([path]).confirm == []
    (leg,) = aero.add([path]).table("procedure_legs").to_pylist()
    assert leg["height_rule"] == rule
    assert leg["start_height_m"] == leg["end_height_m"] == (metres and pytest.approx(metres))


def test_units_of_lines_must_be_confirmed_but_no_second_limit(file):
    assert aero.inspect([file(line((9, 53), (9, 54), name="A", upper=2000))]).confirm == ["unit", "reference"]


def test_heights_in_the_line(file):
    """Metres above the sea. Zero everywhere is what map programs write if they know none."""
    path = file(
        line((9, 53, 100), (9, 54, 700), name="high", upper="2000 ft MSL"),
        line((9, 53, 0), (9, 54, 0), name="flat", upper="1000 ft MSL"),
    )
    rows = aero.add([path]).table("procedure_legs").to_pylist()
    assert [(row["start_height_m"], row["end_height_m"]) for row in rows] == [
        (100, 700),
        (pytest.approx(304.8), pytest.approx(304.8)),
    ]


def test_points_on_corners_divide_the_line(file):
    west, middle, east = (9, 53), (9.2, 53.0005), (9.4, 53)
    path = file(
        line(west, (9.1, 53), (9.2, 53), (9.2005, 53), (9.3, 53), east, name="A"),
        line([west, east], [east, (9.5, 53)], name="B"),
        point(*west, name="WHISKEY"),
        point(9.301, 53.01, name="FAR"),
        point(9.1, 53),  # without a name
        name="lines.geojson",
    )
    points = file(point(*middle, name="MIKE"), point(*east, name="ECHO"), name="points.geojson")
    found = aero.add([path, points])
    assert legs_of(found) == [
        (0, "WHISKEY", "MIKE"),
        (0, "MIKE", "ECHO"),
        (0, "WHISKEY", "ECHO"),
        (1, "ECHO", None),
    ]
    assert sum(row["length_m"] for row in found.table("procedure_legs").to_pylist()[:2]) == pytest.approx(
        found.table("procedures")["length_m"][0].as_py(), abs=1
    )


def test_a_circuit_can_come_back_to_its_point(file):
    round_trip = line((9, 53), (9.1, 53), (9.1, 53.1), (9, 53), name="Platzrunde", kind="Platzrunde")
    found = aero.add([file(round_trip, point(9, 53, name="N"))])
    assert legs_of(found) == [(0, "N", "N")]
    assert found.table("procedures")["kind"].to_pylist() == ["other"]


def test_kinds_of_lines_and_points(file):
    path = file(
        *(line((9, 53), (9, 54), name=kind, kind=kind) for kind in ("SID", "star", "Approach", "towpath")),
        *(point(9, 53, name=kind, kind=kind) for kind in ("VRP", "Waypoint", "compulsory", "on request")),
        point(9, 53, name="none"),
        feature(name="area", kind="CTR"),
    )
    found = aero.add([path], {"default_line_kind": "other", "default_point_kind": "other"})
    assert found.table("procedures")["kind"].to_pylist() == ["sid", "star", "approach", "other"]
    points = [(row["kind"], row["compulsory"]) for row in found.table("points").to_pylist()]
    assert points == [("vfr", None), ("ifr", None), ("vfr", True), ("vfr", False), ("other", None)]
    assert found.table("airspaces")["kind"].to_pylist() == ["ctr"]
    (issue,) = found.issues()
    assert issue["detail"].endswith('no kinds of route or procedure, stored as "other": towpath')


def test_everything_of_a_point(file):
    path = file(
        point(
            *(9, 53),
            **{"name": "NOVEMBER 1", "ident": "N1", "airport": ["XXMF", "xxab"], "Pflicht": "ja"},
            description="bridge over the river",
        ),
        point(9, 53, name="S", Pflicht=False),
    )
    first, second = aero.add([path]).table("points").to_pylist()
    assert (first["name"], first["ident"], first["airports"]) == ("NOVEMBER 1", "N1", ["XXMF", "XXAB"])
    assert (first["compulsory"], first["remarks"], first["kind"]) == (True, "bridge over the river", "vfr")
    assert second["compulsory"] is False


def test_several_points_in_one_shape(file):
    """Map programs write layers of points like this, mostly with one position each."""
    one = feature({"type": "MultiPoint", "coordinates": [[9, 53]]}, name="WHISKEY", Pflicht="ja")
    more = feature({"type": "MultiPoint", "coordinates": [[9.2, 53], [9.4, 53], ["x"]]}, name="E", id=5)
    more["id"] = "east"
    empty = feature({"type": "MultiPoint", "coordinates": []}, name="none")
    path = file(one, more, empty, line((9, 53), (9.2, 53), name="A"))
    assert aero.inspect([path]).contents == [
        *(("routes and other lines", 1), ("points", 4)),
        ("others, not read", 1),
    ]
    found = aero.add([path])
    points = found.table("points").to_pylist()
    assert [(row["name"], row["longitude"], row["compulsory"]) for row in points] == [
        *(("WHISKEY", 9, True), ("E", 9.2, None), ("E", 9.4, None)),
    ]
    assert [row["uid"] for row in points][1:] == ["east", "east-2"]
    assert legs_of(found) == [(0, "WHISKEY", "E")]
    assert [(issue["code"], issue["name"]) for issue in found.issues()] == [
        ("no_position", "E"),
        ("no_shape", "none"),
    ]


def test_a_file_can_be_several_points_only(tmp_path):
    path = tmp_path / "VRP.json"
    path.write_text(json.dumps({"type": "MultiPoint", "coordinates": [[9, 53], [9, 54]]}))
    assert aero.add([path]).table("points")["latitude"].to_pylist() == [53, 54]


@pytest.mark.parametrize(
    ("given", "runways"),
    [
        (23.0, ["23"]),
        ("23.0", ["23"]),
        ("05.0/23.0", ["05", "23"]),
        ([5.0, "RWY 23L"], ["05", "23L"]),
        (0, []),
        ("00", []),
        ("36", ["36"]),
        ("N/S", ["N", "S"]),
        ("alle", []),
    ],
)
def test_runways_as_programs_write_them(file, given, runways):
    path = file(line((9, 53), (9, 54), name=5.0, runways=given))
    (row,) = aero.add([path]).table("procedures").to_pylist()
    assert (row["runways"], row["name"]) == (runways, "5")


@pytest.mark.parametrize(
    ("option", "name"),
    [
        *(("ident", name) for name in ("Kürzel", "K\u0075\u0308rzel")),  # the second one as macOS writes it
        *(("lower", name) for name in ("Mindesthöhe", "min_hoehe", "Unterkante", "Höhe min")),
        *(("upper", name) for name in ("Höchsthöhe", "Höhe max", "Oberkante", "max. Höhe")),
        *(("remarks", "Kommentar"), ("airport", "Flugplatz_ICAO")),
    ],
)
def test_german_names_of_properties(file, option, name):
    seen = aero.inspect([file(line((9, 53), (9, 54), **{name: "x"}))])
    assert seen.options["properties"][option]["default"] == name


def test_small_faults_of_a_line_cost_only_themselves(file):
    path = file(
        line([[9, 53], [9, 54]], [[9, 55]], [[9, 55], [None, 56]], name="pieces"),
        line((9, 53), (9, 54, 600), (9, 55, 800), name="heights"),
        line((9, 53, 100, 7), (9, 54, 200, 8), name="measured"),
    )
    found = aero.add([path])
    rows = aero.page_table(found, "procedure_legs").to_pylist()
    assert [row["heights"] for row in rows] == [None, [600, 600, 800], [100, 200]]
    assert [(issue["severity"], issue["detail"]) for issue in found.issues()] == [
        ("warning", "line 2 of it has fewer than two corners and is left out"),
        ("warning", "line 3 of it has a corner without a position and is left out"),
    ]


def test_a_missing_reference_is_said_once_for_a_line(file):
    points = [point(9 + n / 10, 53, name=f"P{n}") for n in range(6)]
    route = line(*((9 + n / 10, 53) for n in range(6)), name="A", lower=1500)
    found = aero.add([file(route, *points)], {"unit": "ft", "reference": "not known"})
    assert len(legs_of(found)) == 5
    (issue,) = found.issues()
    assert issue["code"] == "reference_not_published"
    assert issue["detail"].startswith("part 1, leg 1 and 4 more: lower limit 1500 ft")


def test_a_file_that_replaces_another_one_gets_its_options_proposed(file):
    def route(**properties):
        return line((9, 53), (9, 54), **properties)

    chosen = {"name": "Spur", "ident": "Kennz", "lower": "von", "unit": "m", "reference": "AGL"}
    old = aero.add([file(route(Spur="A", Kennz="B", von=300))], chosen | {"default_line_kind": "star"})
    new = file(route(Spur="A", name="long text", von=300, Kurzname="C"), name="new.geojson")

    def proposed(seen):
        return {name: option["default"] for name, option in seen.options["properties"].items()}

    assert proposed(aero.inspect([new]))["name"] == "name"
    seen = aero.inspect([new], replace=old.id)
    options = proposed(seen)
    assert [options[name] for name in ("name", "lower", "unit", "reference", "default_line_kind")] == [
        *("Spur", "von", "m", "AGL", "star")
    ]
    # It has no property with this name, so there is a new proposal.
    assert options["ident"] == "Kurzname"
    assert seen.confirm == ["unit", "reference"]
    assert seen.notes == ["Properties that are not used: name"]
    # What is chosen now counts more, and a set that is not there proposes nothing.
    assert proposed(aero.inspect([new], {"name": "name"}, old.id))["name"] == "name"
    assert proposed(aero.inspect([new], replace="files/Gone/2026-12-24"))["name"] == "name"


def test_lines_that_cannot_be_drawn(file):
    path = file(
        line((9, 53), (9, 54), name="good", airport="XXMF, XXAB"),
        feature({"type": "LineString", "coordinates": [[9, 53]]}, name="one corner"),
        line((9, 53), (9, 153), name="nowhere"),
    )
    found = aero.add([path])
    drawn = {row["name"]: row["has_path"] for row in found.table("procedures").to_pylist()}
    assert drawn == {"good": True, "nowhere": False}
    assert {(issue["severity"], issue["code"]) for issue in found.issues()} == {
        ("rejected", "no_path"),
        ("warning", "several_airports"),
        ("warning", "impossible_position"),
        ("info", "no_path"),
    }


def test_the_example_of_the_documentation():
    """Everything in it is understood without a question, and nothing is left out or repaired."""
    path = Path(__file__).parents[3] / "docs" / "examples" / "vfr-procedures.geojson"
    seen = aero.inspect([path])
    assert (seen.confirm, seen.notes) == ([], [])
    assert seen.contents == [("areas", 1), ("routes and other lines", 3), ("points", 4)]
    found = aero.add([path])
    assert found.issues() == []
    assert [
        (row["name"][11:], row["kind"], row["airport"]) for row in found.table("procedures").to_pylist()
    ] == [
        ("route north", "vfr_route", "XXMF"),
        ("route south", "vfr_route", "XXMF"),
        ("traffic circuit", "other", "XXMF"),
    ]
    legs = aero.page_table(found, "procedure_legs").to_pylist()
    assert [(leg["start_fix"], leg["end_fix"], leg["height_text"]) for leg in legs] == [
        ("WHISKEY", "NOVEMBER", "at or below 2000 ft MSL"),
        ("NOVEMBER", None, "at or below 2000 ft MSL"),
        ("ECHO", "SIERRA", "between 1500 ft MSL and 2500 ft MSL"),
        ("SIERRA", None, "between 1500 ft MSL and 2500 ft MSL"),
        (None, None, "at 1200 ft MSL"),
    ]
    points = aero.page_table(found, "points").to_pylist()
    assert {(row["kind"], row["airports"]) for row in points} == {("vfr", "XXMF")}
    assert [(row["ident"], row["compulsory"]) for row in points] == [
        ("N", True),
        ("S", True),
        ("E", False),
        ("W", False),
    ]
    assert found.table("airspaces")["kind"].to_pylist() == ["rmz"]


def test_the_file_can_be_a_single_line(tmp_path):
    path = tmp_path / "Route.json"
    path.write_text(json.dumps({"type": "LineString", "coordinates": [[9, 53], [9, 54]]}))
    assert aero.add([path]).table("procedures")["name"].to_pylist() == ["Route 1"]
