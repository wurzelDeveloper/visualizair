"""Own GeoJSON files: what is proposed, what must be confirmed, and what becomes of it."""

import json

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
        feature(**{"Name": "A", "Lower Limit": "GND", "ceiling": "FL 100", "Class": "D", "note": 1}),
        feature({"type": "Point", "coordinates": [9, 53]}, Name="P"),
    )
    seen = aero.inspect([path])
    assert (seen.reader, seen.confirm) == ("geojson", [])
    assert seen.contents == [("areas", 1), ("points", 1)]
    options = {name: option["default"] for name, option in seen.options["properties"].items()}
    assert (options["name"], options["lower"], options["upper"]) == ("Name", "Lower Limit", "ceiling")
    assert options["icao_class"] == "Class"
    assert "ceiling" in seen.options["properties"]["upper"]["enum"]
    assert any("note" in note for note in seen.notes)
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
    line = {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}
    path = file(feature(name="A"), feature(line, name="B"), feature(None, name="C"), "nothing")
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
    with pytest.raises(aero.AeroError, match="nothing in these files"):
        aero.add([file(feature(metres))])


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
