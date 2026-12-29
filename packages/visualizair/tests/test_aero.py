"""From files to a set: what is stored, what is reported, and what the page and SQL get of it."""

import contextlib
import datetime as dt
import gzip
import json
import os
import re
import threading
import zipfile
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
import shapely
from aero_files import GROUND, airspace, limit, navaid, reporting_point, square, write
from pydantic import BaseModel
from shapely.geometry import box

import visualizair as vz
from visualizair import aero, patient
from visualizair.aero import registry, store
from visualizair.aero.checks import Checked
from visualizair.aero.model import (
    Activation,
    Airspace,
    Document,
    Issue,
    Licence,
    Limit,
    Navaid,
    NoOptions,
    Period,
    Point,
    Volume,
    as_reader,
    as_source,
)
from visualizair.plugins import Cancel, Cancelled


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


def area(native_id="a", kind="tma", **changes):
    volume = Volume(box(9, 53, 10, 54), Limit(1000, "FT", "MSL"), Limit(100, "FL", "STD"), "D")
    return Airspace(
        **{"native_id": native_id, "name": native_id.upper(), "kind": kind}
        | {"source_type": "X", "volumes": [volume]}
        | changes
    )


def found_issues(found):
    return [(issue["severity"], issue["code"]) for issue in found.issues()]


def rows(found, table="airspaces"):
    return found.table(table).to_pylist()


# --- Records ------------------------------------------------------------------------------------------------------


def test_everything_of_a_record_is_kept(records):
    periods = [Period("MON", "FRI", start="07:00", end="15:00")]
    found = records(
        area(
            designator="EDXX1",
            country="de",
            activity="military",
            military=True,
            activation=[Activation("notam", periods)],
            remarks="two\n lines",
            incomplete="the Dutch part",
            valid_from=dt.datetime(2026, 5, 1, 12),
        )
    )
    (row,) = rows(found)
    assert row["set"] == found.id
    assert (row["uid"], row["name"], row["designator"], row["country"]) == ("a", "A", "EDXX1", "DE")
    assert (row["kind"], row["kind_group"], row["activity"], row["military"]) == (
        "tma",
        "controlled",
        "military",
        True,
    )
    assert row["activation"] == "by NOTAM; Mon to Fri, 07:00 to 15:00 UTC"
    assert (row["times"][0]["condition"], row["times"][0]["day_til"], row["times"][0]["end"]) == (
        "notam",
        "FRI",
        "15:00",
    )
    assert row["remarks"] == "two lines"
    assert row["valid_from"] == dt.datetime(2026, 5, 1, 12, tzinfo=dt.UTC)
    assert row["document"] == "file0.made-up"
    (volume,) = rows(found, "volumes")
    assert (volume["lower_value"], volume["lower_unit"], volume["lower_ref"]) == (1000, "FT", "MSL")
    assert (volume["lower_text"], volume["upper_text"]) == ("1000 ft MSL", "FL 100")
    assert volume["upper_m"] == pytest.approx(3048)
    assert shapely.from_wkb(volume["geometry"]).equals(box(9, 53, 10, 54))
    # What is missing from the shape is said where somebody sees it.
    assert found_issues(found) == [("warning", "incomplete")]
    assert (
        aero.page_table(found, "airspaces")["remarks"][0].as_py() == "Incomplete: the Dutch part. two lines"
    )


def test_odd_values_are_reported_and_stop_nothing(records):
    odd_limit = Volume(box(9, 53, 10, 54), Limit(5, "OTHER:MILE", "MSL"), Limit(5, "FT", "OTHER:X"), "Z")
    found = records(
        area("good"),
        area("kind", kind="castle", activity="jousting", country="Atlantis"),
        area("limits", volumes=[odd_limit]),
        area("empty", volumes=[]),
        area("line", volumes=[Volume(shapely.LineString([(0, 0), (1, 1)]))]),
        area("broken", name=["not", "a", "text"]),
        area("", name="without an id"),
        Navaid("n", "FAR", None, "vor", "VOR", 200, 0),
        Navaid("m", "NOWHERE", None, "vor", "VOR", None, None),
        Navaid("o", "LOUD", "LD", "vor", "VOR", 9, 53, frequency_khz=-1),
        Issue("info", "own_reason", "said by the reader", "somebody"),
    )
    assert {row["uid"] for row in rows(found)} == {"good", "kind", "limits"}
    issues = {(i["severity"], i["code"], i["name"]) for i in found.issues()}
    assert issues == {
        ("warning", "unknown_kind", "KIND"),
        ("warning", "unknown_activity", "KIND"),
        ("warning", "unknown_country", "KIND"),
        ("warning", "unknown_unit", "LIMITS"),
        ("warning", "unknown_reference", "LIMITS"),
        ("warning", "unknown_class", "LIMITS"),
        ("rejected", "no_shape", "EMPTY"),
        ("rejected", "no_area", "LINE"),
        ("rejected", "unreadable", "['not', 'a', 'text']"),
        ("rejected", "no_id", "without an id"),
        ("rejected", "impossible_position", "FAR"),
        ("rejected", "no_position", "NOWHERE"),
        ("warning", "unknown_frequency", "LOUD"),
        ("info", "own_reason", "somebody"),
    }
    counts = found.answer()["counts"]
    assert counts == {
        **{"airspaces": 3, "navaids": 1, "points": 0, "procedures": 0},
        **{"rejected": 6, "warnings": 7},
    }
    # The rejected ones first.
    assert [issue["severity"] for issue in found.issues()][:6] == ["rejected"] * 6
    odd = next(row for row in rows(found, "volumes") if row["uid"] == "limits")
    assert (odd["lower_m"], odd["lower_value"], odd["lower_unit"]) == (None, 5, "OTHER:MILE")
    assert (odd["lower_basis"], odd["upper_basis"], odd["icao_class"]) == ("missing", "assumed_msl", None)


def test_values_that_no_computer_can_store_cost_only_themselves(records):
    """JSON can hold numbers with 400 digits and halves of characters."""
    half = "\ud83d"
    huge = Volume(box(9, 53, 10, 54), Limit(10**400, "FT", "MSL"), Limit(100, "FL", "STD"))
    found = records(
        area("huge limit", volumes=[huge]),
        area("half", name=f"A{half}", remarks=half, activation=[Activation(note=half)]),
        Navaid("n", "N", None, "vor", "x", 10**400, 53),
        Navaid("f", "F", None, "vor", "x", 9, 53, frequency_khz=10**400),
        Issue("info", "odd", half),
        title=f"Mine {half}",
    )
    limits = {row["uid"]: row["lower_basis"] for row in rows(found, "volumes")}
    assert limits == {"huge limit": "missing", "half": "msl"}
    assert {row["name"] for row in rows(found)} == {"HUGE LIMIT", "A?"}
    assert [row["uid"] for row in rows(found, "navaids")] == ["f"]
    codes = {(issue["severity"], issue["code"]) for issue in found.issues()}
    assert {
        ("warning", "unreadable_limit"),
        ("rejected", "unreadable"),
        ("warning", "unknown_frequency"),
    } <= codes
    assert aero.open_set(found.id).title == "Mine ?"


def test_many_records_with_one_id(records):
    found = records(*(area("a") for _ in range(4)), area("a-2"), area("a"))
    assert [row["uid"] for row in rows(found)] == ["a", "a-2", "a-3", "a-4", "a-2-2", "a-5"]


def test_records_with_the_same_id_are_both_kept(records):
    found = records(area("a"), area("a", name="OTHER"), Navaid("a", "N", None, "vor", "VOR", 9, 53))
    assert [(row["uid"], row["name"]) for row in rows(found)] == [("a", "A"), ("a-2", "OTHER")]
    assert found_issues(found) == [("warning", "duplicate_id")]


def test_licence_publisher_and_dates_belong_to_each_file(records, monkeypatch):
    """Two countries with different terms, read together."""
    first, second = area("first", document=0), area("second", document=1)
    lost = area("lost")

    def with_terms(original):
        def init(self, documents):
            documents[0].licence = Licence("CC BY 4.0", "Office A", noncommercial=False)
            documents[0].publisher, documents[0].effective_from = "Office A", dt.date(2026, 12, 24)
            documents[1].licence = Licence("House rules", "Office B", noncommercial=True)
            documents[1].publisher, documents[1].country = "Office B", "AT"
            original(self, documents)

        return init

    monkeypatch.setattr(Checked, "__init__", with_terms(Checked.__init__))
    found = records(first, second, lost, documents=2)
    assert {row["uid"]: row["document"] for row in rows(found)} == {
        "first": "file0.made-up",
        "second": "file1.made-up",
    }
    assert {row["uid"]: row["country"] for row in rows(found)} == {"first": None, "second": "AT"}
    assert found_issues(found) == [("rejected", "no_document")]
    kept = {document["name"]: document for document in found.facts["documents"]}
    assert (kept["file0.made-up"]["licence"], kept["file0.made-up"]["noncommercial"]) == ("CC BY 4.0", False)
    assert (kept["file1.made-up"]["licence"], kept["file1.made-up"]["noncommercial"]) == ("House rules", True)
    info = found.answer()
    # The strictest terms hold for the whole.
    assert (info["noncommercial"], info["licence"]) == (True, "CC BY 4.0; House rules")
    assert (info["publisher"], info["effectiveFrom"]) == ("Office A; Office B", "2026-12-24")


def test_an_unknown_licence_is_not_a_free_one(records):
    assert records(area()).answer()["noncommercial"] is None
    assert records(area(), licence="CC BY-NC 4.0").answer()["noncommercial"] is True
    assert records(area(), licence="CC BY 4.0").answer()["noncommercial"] is False
    assert records(area(), licence="Terms of the office").answer()["noncommercial"] is None


def test_classes_f_and_g_are_not_controlled(records):
    def with_classes(uid, kind, *classes):
        return area(uid, kind, volumes=[Volume(box(9, 53, 10, 54), icao_class=one) for one in classes])

    found = records(
        with_classes("glider", "class_area", "G"),
        with_classes("both", "tma", "D", "G"),
        with_classes("atz", "atz", "G"),
        with_classes("none", "ctr", None),
    )
    groups = {row["uid"]: row["kind_group"] for row in rows(found)}
    assert groups == {
        "glider": "uncontrolled",
        "both": "controlled",
        "atz": "aerodrome",
        "none": "controlled",
    }


def test_covered_parts_are_found_and_named(records):
    part = area("part", parts_of=["whole"])
    other_class = area("other", parts_of=["whole"], volumes=[Volume(box(9, 53, 10, 54), icao_class="C")])
    found = records(part, other_class, area("whole"))
    assert {row["uid"]: row["covered_by"] for row in rows(found)} == {
        "part": "whole",
        "other": None,
        "whole": None,
    }


def test_a_lower_limit_above_the_upper_one_is_reported(records):
    def between(uid, lower, upper):
        return area(uid, volumes=[Volume(box(9, 53, 10, 54), lower, upper)])

    found = records(
        between("wrong", Limit(5000, "FT", "MSL"), Limit(3000, "FT", "MSL")),
        between("unknown", Limit(5000, "FT", "MSL"), Limit(3000, "FT", "SFC")),  # depends on the terrain
        between("ground", Limit(0, "FT", "SFC"), Limit(3000, "FT", "SFC")),
    )
    assert [(i["code"], i["name"]) for i in found.issues()] == [("upper_not_above_lower", "WRONG")]


# --- Files of openAIP -----------------------------------------------------------------------------------------------


def test_openaip_files_become_one_set(tmp_path):
    files = [
        write(tmp_path, "de_asp.geojson", airspace("a1"), airspace("a2", type=7, icaoClass=2)),
        write(tmp_path, "de_nav.geojson", navaid()),
        write(tmp_path, "de_rpp.geojson", reporting_point()),
        write(tmp_path, "de_apt.geojson", {"properties": {"_id": "x", "trafficType": []}, "geometry": None}),
    ]
    seen = aero.inspect(files)
    assert seen.reader == "openaip"
    assert seen.contents == [("airspaces", 2), ("navaids", 1), ("reporting points", 1)]
    assert seen.confirm == [] and "de_apt.geojson" in seen.notes[0]
    assert seen.answer()["proposed"] == {
        "title": "openAIP Germany",
        "country": "DE",
        "publisher": "openAIP",
        "licence": "CC BY-NC 4.0",
        "attribution": "Aeronautical data: openAIP (CC BY-NC 4.0)",
        "effectiveFrom": None,
    }
    found = aero.add(files)
    info = found.answer()
    assert info["id"] == f"files/openAIP-Germany/{dt.datetime.now(dt.UTC).date()}"
    assert (info["added"], info["noncommercial"], info["country"]) == (True, True, "DE")
    assert info["kinds"] == [
        {"kind": "tma", "group": "controlled", "airspaces": 1},
        {"kind": "ctr", "group": "controlled", "airspaces": 1},
    ]
    assert info["classes"] == [{"icaoClass": "C", "airspaces": 1}, {"icaoClass": "D", "airspaces": 1}]
    assert info["box"] == [9, 53, 9.6, 53.6]
    assert rows(found, "navaids")[0]["frequency_khz"] == pytest.approx(113_600)
    assert rows(found, "points")[0]["compulsory"] is True
    assert found.issues() == []


def test_odd_values_of_openaip(tmp_path):
    """Each of these ended the import of the prototype, or was changed without a word."""
    file = write(
        tmp_path,
        "de_asp.geojson",
        airspace("unit", upperLimit=limit(3, 2)),
        airspace("reference", upperLimit=limit(3000, 1, 7)),
        airspace("class", icaoClass=7),
        airspace("type", type=99),
        airspace("countries", country=["AT", "DE"]),
        airspace("country", country="ZZ"),
        airspace("activity", activity=12),
        airspace(
            "frequency", frequencies=[{"0": "{"}, {"value": "123.450", "name": "TEST RADAR", "unit": 2}]
        ),
        {**airspace("bare"), "geometry": None},
        airspace("no-limits", upperLimit=None),
        "not a record",
        airspace("good"),
    )
    found = aero.add([file])
    stored = {row["uid"]: row for row in rows(found)}
    volumes = {row["uid"]: row for row in rows(found, "volumes")}
    wanted = {
        "unit",
        "reference",
        "class",
        "type",
        "countries",
        "country",
        "activity",
        "frequency",
        "no-limits",
        "good",
    }
    assert set(stored) == wanted
    issues = {(i["severity"], i["code"], i["name"]) for i in found.issues()}
    assert issues == {
        ("warning", "unknown_unit", "TEST UNIT"),
        ("warning", "unknown_reference", "TEST REFERENCE"),
        ("warning", "unknown_class", "TEST CLASS"),
        ("warning", "unknown_kind", "TEST TYPE"),
        ("warning", "unknown_country", "TEST COUNTRY"),
        ("warning", "unknown_activity", "TEST ACTIVITY"),
        ("warning", "unreadable_frequency", "TEST FREQUENCY"),
        ("rejected", "no_shape", "TEST BARE"),
        ("info", "limit_not_published", "TEST NO-LIMITS"),
    } | {("rejected", "unreadable", "")}
    assert volumes["unit"]["upper_text"] == "3 code 2 (unit not known)"
    assert volumes["no-limits"]["upper_basis"] == "missing"
    assert stored["countries"]["country"] == "AT, DE"
    assert stored["type"]["source_type"] == "99 UNKNOWN"
    assert stored["frequency"]["remarks"] == "TEST RADAR 123.450 MHz"


def test_only_all_nines_are_unlimited(tmp_path):
    levels = {f"fl{level}": level for level in (660, 950, 980, 999, 1000, 9999)}
    features = [airspace(id, upperLimit=limit(level, 6, 2)) for id, level in levels.items()]
    found = aero.add([write(tmp_path, "x.geojson", *features, airspace("missing", upperLimit=None))])
    basis = {row["uid"]: row["upper_basis"] for row in rows(found, "volumes")}
    assert basis == {
        **{"fl660": "pressure", "fl950": "pressure", "fl980": "pressure", "fl1000": "pressure"},
        **{"fl999": "unlimited", "fl9999": "unlimited", "missing": "missing"},
    }
    # The number that was published is still there.
    assert {row["upper_value"] for row in rows(found, "volumes")} == {*levels.values(), None}


def test_opening_hours(tmp_path):
    def day(number, start="07:00", end="15:00", **more):
        return {"dayOfWeek": number, "startTime": start, "endTime": end, **more}

    whole_week = [day(number, "00:00", "00:00") for number in range(7)]
    sun = {"dayOfWeek": 5, "sunrise": True, "sunset": True}
    from_nine = {"dayOfWeek": 6, "startTime": "09:00", "sunset": True}
    found = aero.add(
        [
            write(
                tmp_path,
                "x.geojson",
                airspace("default", hoursOfOperation={"operatingHours": whole_week}),
                airspace("work", hoursOfOperation={"operatingHours": [day(n) for n in range(5)]}),
                airspace("half", hoursOfOperation={"operatingHours": [day(0), day(1), *whole_week[2:]]}),
                airspace("sun", hoursOfOperation={"operatingHours": [sun, from_nine]}),
                airspace(
                    "holidays", hoursOfOperation={"operatingHours": [day(0, publicHolidaysExcluded=True)]}
                ),
                airspace(
                    "text", byNotam=True, hoursOfOperation={"operatingHours": whole_week, "remarks": "Ask"}
                ),
            )
        ]
    )
    texts = {row["uid"]: row["activation"] for row in rows(found)}
    unknown = "(time zone not stated)"
    assert texts == {
        "default": None,
        "work": f"Mon to Fri, 07:00 to 15:00 {unknown}",
        "half": f"Mon to Tue, 07:00 to 15:00 {unknown}, Wed, Thu, Fri, Sat, Sun: 00:00 to 00:00 in the source, which can mean"
        " all day or never",
        "sun": f"Sat, sunrise to sunset; Sun, 09:00 to sunset {unknown}",
        "holidays": f"Mon, 07:00 to 15:00 {unknown}, not on public holidays",
        "text": "by NOTAM; Ask",
    }
    assert [(i["code"], i["name"]) for i in found.issues()] == [("unclear_hours", "TEST HALF")]


def test_holes_and_180_degrees_reach_the_page(tmp_path):
    hole = square(9.1, 53.1, 0.1)
    over_180 = [[179, 0], [-179, 0], [-179, 1], [179, 1], [179, 0]]
    file = write(
        tmp_path,
        "x.geojson",
        airspace("hole", rings=[square(9, 53), hole]),
        airspace("far", rings=[over_180]),
    )
    found = aero.add([file])
    table = aero.page_table(found, "airspaces")
    with_hole, cut = table.to_pylist()
    assert [len(ring) for ring in with_hole["rings"]] == [4, 4]  # the last corner is not repeated
    assert with_hole["ring_polygon"] == [0, 0]
    assert cut["ring_polygon"] == [0, 1]
    assert sorted(max(corner[0] for corner in ring) for ring in cut["rings"]) == [-179, 180]
    assert [turning(ring) for ring in with_hole["rings"]] == [1, -1]
    # The box goes over 180 degrees the short way, not around the earth.
    assert aero.add([write(tmp_path, "y.geojson", airspace("far", rings=[over_180]))]).answer()["box"] == [
        179,
        0,
        -179,
        1,
    ]


def turning(ring):
    closed = [*ring, ring[0]]
    twice = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(closed, closed[1:], strict=False))
    return 1 if twice > 0 else -1


# --- Tables, search and SQL -----------------------------------------------------------------------------------------


def test_the_table_of_the_page(records):
    volumes = [
        Volume(box(9, 53, 10, 54), Limit(0, "FT", "SFC"), Limit(2000, "FT", "MSL"), "D"),
        Volume(box(9, 53, 11, 54), Limit(2000, "FT", "MSL"), Limit(unlimited=True), "C"),
    ]
    places = (
        Navaid("n1", "TESTDORF", "TDF", "vor_dme", "4", 9, 53, frequency_khz=113_600, channel="83X"),
        Navaid("n2", "NDB", "ND", "ndb", "2", 9, 53, frequency_khz=427),
        Navaid("n3", "TAC", "TAC", "tacan", "1", 9, 53, channel="17X"),
        Navaid("n4", "FINE", "FI", "vor", "3", 9, 53, frequency_khz=113_625),
        Point("p", "NOVEMBER", "vfr", "x", 9.5, 53.5),
    )
    found = records(area("one", "ctr"), area("two", volumes=volumes), *places)
    table = aero.page_table(found.id, "airspaces")
    assert table.schema.names == [
        *("airspace", "uid", "match_key", "name", "designator", "kind", "group", "activity", "icao_class"),
        *(
            "source_type",
            "activation",
            "remarks",
            "covered_by",
            "lower_m",
            "upper_m",
            "lower_text",
            "upper_text",
        ),
        *("lower_basis", "upper_basis", "label_longitude", "label_latitude", "rings", "ring_polygon"),
    ]
    assert table.schema.field("rings").type == pa.list_(pa.list_(pa.list_(pa.float64(), 2)))
    assert table["airspace"].type == pa.int32()
    assert all(column.num_chunks == 1 for column in table.columns)
    assert table["airspace"].to_pylist() == [0, 1, 1]
    assert table["icao_class"].to_pylist() == ["D", "D", "C"]
    assert table["upper_text"].to_pylist() == ["FL 100", "2000 ft MSL", "unlimited"]
    assert table["upper_m"].to_pylist()[2] is None
    assert sum(map(len, table["rings"].to_pylist()[2])) == 4
    navaids = aero.page_table(found, "navaids")
    assert navaids.schema.names == ["uid", "name", "ident", "kind", "frequency", "longitude", "latitude"]
    assert navaids["frequency"].to_pylist() == [
        "113.60 MHz, channel 83X",
        "427 kHz",
        "channel 17X",
        "113.625 MHz",
    ]
    points = aero.page_table(found, "points")
    assert points.to_pylist() == [
        {
            "uid": "p",
            "name": "NOVEMBER",
            "kind": "vfr",
            "compulsory": None,
            "longitude": 9.5,
            "latitude": 53.5,
            **{"ident": None, "airports": None, "remarks": None},
        }
    ]
    # An empty table has the same columns.
    empty = aero.page_table(records(Point("p", "P", "vfr", "x", 1, 1)), "airspaces")
    assert (empty.num_rows, empty.schema) == (0, table.schema)
    with pytest.raises(aero.AeroError, match="no table"):
        aero.page_table(found, "issues")


def test_the_volumes_of_an_airspace_for_the_search(records):
    shape = box(9, 53, 10, 54).difference(box(9.2, 53.2, 9.4, 53.4)).union(box(20, 50, 21, 51))
    found = records(area(volumes=[Volume(shape, Limit(0, "FT", "SFC"), Limit()), *area().volumes]))
    first, second = aero.volumes_of(found, "a")
    assert sorted(len(polygon) for polygon in first.polygons) == [1, 2]
    assert all(len(ring) == 4 for polygon in first.polygons for ring in polygon)
    assert (first.lower_m, first.lower_basis, first.upper_m, first.upper_basis) == (
        0,
        "surface",
        None,
        "missing",
    )
    assert second.upper_m == pytest.approx(3048)
    with pytest.raises(aero.AeroMissing):
        aero.volumes_of(found, "gone")


def test_an_airspace_is_found_again_in_newer_data(records):
    old = records(area("old id", name="SECTOR"), title="Mine", effective_from="2026-11-26")
    key = rows(old)[0]["match_key"]
    new = records(area("new id", name="SECTOR"), title="Mine", effective_from="2026-12-24")
    assert old.id.rsplit("/", 1)[0] == new.id.rsplit("/", 1)[0]
    aero.remove(old.id)
    with pytest.raises(aero.AeroMissing):
        aero.open_set(old.id)
    with pytest.raises(aero.AeroMissing):
        aero.volumes_of(old.id, "old id")
    assert len(aero.volumes_of(old.id, "old id", key)) == 1
    with pytest.raises(aero.AeroMissing):
        aero.volumes_of("files/Nothing/2026-11-26", "old id", key)


def test_sql_sees_the_newest_date_of_each_source(records):
    records(area("a", name="OLD"), title="Mine", effective_from="2026-11-26")
    new = records(
        area("a", name="NEW"),
        Navaid("n", "N", None, "vor", "x", 9, 53),
        title="Mine",
        effective_from="2026-12-24",
    )
    other = records(area("b", activation=[Activation(periods=[Period("MON")])]), title="Other")
    con = duckdb.connect()
    aero.views(con)
    found = con.execute('SELECT "set", name FROM airspaces ORDER BY name').fetchall()
    assert found == [(other.id, "B"), (new.id, "NEW")]
    joined = con.execute(
        "SELECT name, upper_text, upper_m FROM airspaces JOIN airspace_volumes USING (set, uid) WHERE name = 'NEW'"
    ).fetchall()
    assert joined == [("NEW", "FL 100", pytest.approx(3048))]
    assert con.execute("SELECT count(*) FROM navaids").fetchall() == [(1,)]
    assert con.execute("SELECT times[1].day FROM airspaces WHERE name = 'B'").fetchall() == [("MON",)]


def test_sql_works_without_any_data():
    con = duckdb.connect()
    aero.views(con)
    for view, table in store.VIEWS.items():
        found = con.sql(f"SELECT * FROM {view}")
        assert found.columns == store.SCHEMAS[table].names
        assert found.fetchall() == []


def test_the_views_open_no_file(records):
    """Every dataset gets them, and most queries never use them."""
    found = records(area())
    (found.folder / "airspaces.parquet").write_bytes(b"PAR1 damaged PAR1")
    con = duckdb.connect()
    aero.views(con)
    assert con.execute("SELECT count(*) FROM navaids").fetchall() == [(0,)]
    with pytest.raises(duckdb.Error):
        con.execute("SELECT count(*) FROM airspaces").fetchall()


# --- Store --------------------------------------------------------------------------------------------------------


def test_reporting_points_get_the_codes_of_their_airports(tmp_path):
    """openAIP names them by its own ids, which only its file of airports explains."""
    airport = {"type": 5, "trafficType": [0], "country": "DE"}
    points = write(
        tmp_path,
        "de_rpp.geojson",
        reporting_point("p1", airports=["x1", "x2", "gone"], remarks="over the bridge"),
        reporting_point("p2", airports=None),
    )
    airports = write(
        tmp_path,
        "de_apt.geojson",
        {"properties": {"_id": "x1", "icaoCode": "XXMF", **airport}, "geometry": None},
        {"properties": {"_id": "x2", **airport}, "geometry": None},  # small ones have no code
    )
    seen = aero.inspect([airports, points])
    assert seen.contents == [("reporting points", 2)]
    assert "Only the ICAO codes for the reporting points are read" in seen.notes[0]
    found = aero.add([airports, points])
    first, second = found.table("points").to_pylist()
    assert (first["airports"], first["remarks"], second["airports"]) == (["XXMF"], "over the bridge", [])
    assert found.issues() == []
    with pytest.raises(aero.AeroError, match="holds airports. They are not read"):
        aero.inspect([airports])


# --- Replacing a set ------------------------------------------------------------------------------------------------


@pytest.fixture
def old(tmp_path):
    """A set of own files whose facts the user has typed."""
    file = write(tmp_path / "old", "routes.geojson", airspace(name="OLD"))
    fields = {"title": "VFR Hamburg", "country": "AT", "licence": "Own work", "effective_from": "2026-11-26"}
    return aero.add([file], fields=fields)


@pytest.fixture
def new_file(tmp_path):
    return write(tmp_path / "new", "routes-2.geojson", airspace(name="NEW"))


def test_a_new_file_takes_the_place_of_a_set(old, new_file, tmp_path):
    found = aero.add([new_file], replace=old.id)
    info = found.answer()
    assert [one.id for one in aero.sets()] == [found.id]
    assert found.id == f"files/VFR-Hamburg/{dt.datetime.now(dt.UTC).date()}"
    assert (info["title"], info["country"], info["licence"]) == ("VFR Hamburg", "AT", "Own work")
    assert info["effectiveFrom"] is None
    assert rows(found)[0]["name"] == "NEW"
    # On the same day it even keeps its id, though the content is another one.
    fields = {"title": "VFR Hamburg", "licence": "CC0"}
    again = aero.add([tmp_path / "old" / "routes.geojson"], fields=fields, replace=found.id)
    assert (again.id, again.answer()["licence"]) == (found.id, "CC0")
    assert [rows(one)[0]["name"] for one in aero.sets()] == ["OLD"]
    renamed = aero.add([new_file], fields={"title": "Other"}, replace=again.id)
    assert [one.id for one in aero.sets()] == [renamed.id] and "/Other/" in renamed.id


def test_the_old_set_stays_if_the_new_file_is_useless(old, new_file, tmp_path, monkeypatch):
    useless = write(tmp_path, "useless.geojson", airspace(rings=[[]]))
    with pytest.raises(aero.AeroError, match="nothing in these files"):
        aero.add([useless], replace=old.id)
    cancel = Cancel()
    cancel.cancel()
    with pytest.raises(Cancelled):
        aero.add([new_file], replace=old.id, cancel=cancel)

    def busy(folder, aside, id):
        if id == old.id:
            raise aero.AeroError("Another program is reading it.")
        return put_aside(folder, aside, id)

    put_aside = store._put_aside
    monkeypatch.setattr(store, "_put_aside", busy)
    with pytest.raises(aero.AeroError, match="Another program"):
        aero.add([new_file], replace=old.id)
    assert [one.id for one in aero.sets()] == [old.id]


@pytest.mark.parametrize("same_day", [True, False])
@pytest.mark.parametrize("name", ["rename", "remove_folder"])
def test_a_cancel_at_any_moment_leaves_either_the_old_or_the_new_set(
    old, new_file, monkeypatch, name, same_day
):
    """The server cancels with a signal, which can come before or after every step."""
    work = getattr(patient, name)
    fields = {"title": "VFR Hamburg", "effective_from": "2026-11-26" if same_day else "2026-12-24"}
    results = []
    for moment in range(12):
        calls = []

        def cancelled(*given, moment=moment, calls=calls):
            calls.append(given)
            if len(calls) == moment // 2 + 1 and moment % 2 == 0:
                raise Cancelled
            done = work(*given)
            if len(calls) == moment // 2 + 1:
                raise Cancelled
            return done

        for one in aero.sets():
            aero.remove(one.id)
        first = aero.add([new_file.parents[1] / "old" / "routes.geojson"], fields=fields | {"title": "Old"})
        with monkeypatch.context() as patched:
            patched.setattr(patient, name, cancelled)
            with contextlib.suppress(Cancelled):
                aero.add([new_file], fields=fields, replace=first.id)
        (left,) = aero.sets()
        results.append(rows(left)[0]["name"])
    assert set(results) == ({"OLD", "NEW"} if name == "rename" else {"NEW"})


def test_only_own_sets_that_exist_can_be_replaced(old, new_file):
    with pytest.raises(aero.AeroError, match="is a download"):
        aero.add([new_file], replace="openaip/DE/2026-12-28")
    for id in ("files/Gone/2026-12-24", "files/../x"):
        with pytest.raises(aero.AeroMissing):
            aero.add([new_file], replace=id)
    assert [one.id for one in aero.sets()] == [old.id]


def test_sets_are_listed_the_newest_first(records):
    assert aero.sets() == []
    for title, date in (("B", "2026-11-26"), ("A", "2026-10-29"), ("B", "2026-12-24")):
        records(area(), title=title, effective_from=date)
    assert [found.id for found in aero.sets()] == [
        "files/A/2026-10-29",
        "files/B/2026-12-24",
        "files/B/2026-11-26",
    ]


def test_other_files_of_the_same_name_do_not_replace_a_set(tmp_path):
    """A country is often published as several files, and people add them one after the other."""
    asp = write(tmp_path, "asp.geojson", airspace())
    nav = write(tmp_path, "nav.geojson", navaid())
    first = aero.add([asp])
    second = aero.add([nav])
    assert second.id != first.id
    again = aero.add([asp])
    assert again.id == first.id
    assert len(aero.sets()) == 2


def test_only_the_same_files_with_the_same_title_replace_a_set(tmp_path):
    """The name of a file says nothing: every folder can have its own region.geojson."""
    files = [
        write(tmp_path / place, "region.geojson", airspace(name=place.upper())) for place in ("one", "two")
    ]
    fields = {"title": "region", "effective_from": "2026-12-24"}
    first, second = (aero.add([file], fields=fields) for file in files)
    assert (first.id, first.title) == ("files/region/2026-12-24", "region")
    assert (second.id, second.title) == ("files/region-2/2026-12-24", "region (2)")
    # Again, for example with other options: each in its own place.
    assert [aero.add([file], fields=fields).id for file in files] == [first.id, second.id]
    hidden = aero.add([files[0]], fields=fields | {"title": ".region"})
    assert hidden.id == "files/region-3/2026-12-24"
    assert [rows(one)[0]["name"] for one in aero.sets()] == ["ONE", "TWO", "ONE"]
    other_day = aero.add([files[1]], fields=fields | {"effective_from": "2027-01-21"})
    assert other_day.id == "files/region/2027-01-21"


def test_the_same_content_has_the_same_version(records):
    first = records(area(), title="Same").answer()["version"]
    assert records(area(), title="Same").answer()["version"] == first
    assert records(area(name="OTHER"), title="Same").answer()["version"] != first


def test_the_fingerprint_follows_every_change(records):
    empty = aero.fingerprint()
    found = records(area())
    one = aero.fingerprint()
    assert one != empty and aero.fingerprint() == one
    records(area(name="CHANGED"))
    assert aero.fingerprint() not in (empty, one)
    aero.remove(found.id)
    assert aero.fingerprint() == empty


def test_nothing_is_left_behind_when_a_file_is_useless(records):
    folder = store.aero_folder()
    with pytest.raises(aero.AeroError, match="nothing in these files.*no_shape"):
        records(area(volumes=[]))
    assert list(folder.iterdir()) == []


def test_nothing_is_left_behind_after_a_cancel(tmp_path):
    folder, cancel = store.aero_folder(), Cancel()

    def progress(share, text):
        if text.startswith("Reading"):
            cancel.cancel()

    with pytest.raises(Cancelled):
        aero.add([write(tmp_path, "x.geojson", airspace())], progress=progress, cancel=cancel)
    assert list(folder.iterdir()) == []


def test_a_cancel_in_the_last_moment_keeps_the_old_set(records, monkeypatch):
    found = records(area(name="OLD"))
    rename = Path.rename

    def interrupted(self, target):
        if self.name == "set":  # the old one has just been put aside
            raise Cancelled
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", interrupted)
    with pytest.raises(Cancelled):
        records(area(name="NEW"))
    assert [rows(one)[0]["name"] for one in aero.sets()] == ["OLD"] and aero.sets()[0].id == found.id
    assert [path.name for path in store.aero_folder().iterdir()] == ["files"]


def test_what_a_killed_process_left_is_removed(records):
    found = records(area())
    left = store.new_folder()
    running = store.aero_folder() / ".new-1-abc"
    running.mkdir()
    aero.clean()
    assert left.exists()  # not old enough
    aero.clean(process=int(left.name.split("-")[1]))
    assert not left.exists() and running.exists()
    aero.clean(older_than_s=-1)
    assert not running.exists()
    assert [one.id for one in aero.sets()] == [found.id]


@pytest.mark.parametrize(
    "id", ["", "a/b", "../../etc", "files/../x", "files/A/..", ".x/a/b", "files/A/2026/more", "a\\b/c/d"]
)
def test_ids_lead_nowhere_else(id):
    for use in (aero.open_set, aero.remove, aero.issues):
        with pytest.raises(aero.AeroMissing):
            use(id)


def test_damaged_sets_are_named_and_do_not_disturb_the_others(records):
    found = records(area("a", name="GOOD"), title="Mine", effective_from="2026-11-26")
    beside = found.folder.parent
    (beside / "empty").mkdir()
    facts = json.loads((found.folder / "set.json").read_text())
    contents = {
        "not-json": "{",
        "format-as-text": json.dumps({**facts, "format": str(facts["format"])}),
        "list": "[]",
        "newer": json.dumps({**facts, "format": 99}),
        "no-counts": json.dumps({**facts, "info": {**facts["info"], "counts": None}}),
        "no-documents": json.dumps({name: value for name, value in facts.items() if name != "documents"}),
        "no-tables": json.dumps(facts),
    }
    for name, content in contents.items():
        (beside / name).mkdir()
        (beside / name / "set.json").write_text(content)
    cut_off = records(area("a", name="NEWER"), title="Mine", effective_from="2026-12-24")
    file = cut_off.folder / "volumes.parquet"
    file.write_bytes(file.read_bytes()[:-100])

    assert [one.id for one in aero.sets()] == [found.id]
    reasons = {one["id"].split("/")[2]: one["reason"] for one in aero.damaged()}
    assert set(reasons) == {*contents, "2026-12-24"}
    assert "newer version" in reasons["newer"] and "set.json is damaged" in reasons["no-counts"]
    assert reasons["2026-12-24"] == "volumes.parquet is missing or damaged."
    # SQL sees the same sets as the list.
    con = duckdb.connect()
    aero.views(con)
    assert con.execute("SELECT name FROM airspaces JOIN airspace_volumes USING (set, uid)").fetchall() == [
        ("GOOD",)
    ]
    with pytest.raises(aero.AeroMissing, match="volumes.parquet is missing or damaged"):
        aero.open_set(cut_off.id)
    for one in aero.damaged():
        aero.remove(one["id"])
    assert aero.damaged() == [] and len(aero.sets()) == 1


def test_a_table_that_is_damaged_inside_is_explained(records):
    found = records(area())
    file = found.folder / "airspaces.parquet"
    file.write_bytes(b"PAR1" + bytes(200) + b"PAR1")
    with pytest.raises(aero.AeroError, match="is damaged. Remove it"):
        aero.page_table(found, "airspaces")


def test_a_set_that_vanishes_while_it_is_read(records):
    found = records(area())
    aero.remove(found.id)
    with pytest.raises(aero.AeroMissing, match="not there any more"):
        aero.page_table(found, "airspaces")


def test_imports_at_the_same_time_do_not_disturb_each_other(tmp_path):
    files = [write(tmp_path, f"{code}.geojson", airspace(country=code)) for code in ("DE", "AT", "CH", "FR")]
    threads = [threading.Thread(target=aero.add, args=([file],)) for file in files]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert {found.title for found in aero.sets()} == {
        *("openAIP Germany", "openAIP Austria", "openAIP Switzerland", "openAIP France")
    }


def test_listing_never_looks_into_the_folders_of_a_running_import(records, monkeypatch):
    records(area())
    unfinished = store.aero_folder() / ".new-1-abc" / "set"
    unfinished.mkdir(parents=True)
    seen, scandir, listdir = [], os.scandir, os.listdir
    monkeypatch.setattr(os, "scandir", lambda path=".": (seen.append(str(path)), scandir(path))[1])
    monkeypatch.setattr(os, "listdir", lambda path=".": (seen.append(str(path)), listdir(path))[1])
    assert len(aero.sets()) == 1
    assert seen and not [path for path in seen if ".new-" in path]


def test_the_files_are_kept_as_they_came(tmp_path):
    file = write(tmp_path, "x.geojson", airspace())
    found = aero.add([file])
    (kept,) = found.facts["documents"]
    assert gzip.decompress((found.folder / kept["file"]).read_bytes()) == file.read_bytes()


# --- Fields and options -----------------------------------------------------------------------------------------------


def test_the_user_can_change_what_the_files_say(records):
    found = records(
        area(country=None),
        title=" Sectors in März ",
        country="de",
        publisher="",
        licence="CC0",
        effective_from="2026-12-24",
    )
    info = found.answer()
    assert found.id == "files/Sectors-in-Marz/2026-12-24"
    assert (info["title"], info["country"], info["publisher"]) == ("Sectors in März", "DE", None)
    assert rows(found)[0]["country"] == "DE"


def test_fields_with_the_names_of_the_page(tmp_path):
    file = write(tmp_path, "x.geojson", airspace())
    proposed = aero.inspect([file]).answer()["proposed"]
    found = aero.add([file], fields={**proposed, "title": "Mine", "effectiveFrom": "2026-12-24"})
    assert found.id == "files/Mine/2026-12-24"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"country": "Germany"}, "two letters"),
        ({"effective_from": "Christmas"}, "not a date"),
        ({"colour": "red"}, "no field"),
    ],
)
def test_wrong_fields_are_explained(records, fields, message):
    with pytest.raises(aero.AeroError, match=message):
        records(area(), **fields)


# --- Files --------------------------------------------------------------------------------------------------------


def pack(file, members):
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return file


def test_zip_files_and_folders_are_looked_into(tmp_path):
    content = json.dumps({"type": "FeatureCollection", "features": [airspace()]})
    archive = pack(
        tmp_path / "x.zip",
        {
            "inside/de_asp.geojson": content,
            "__MACOSX/._x": "x",
            ".hidden": "x",
            "readme.txt": "Hello",
            "more.zip": "x",
        },
    )
    seen = aero.inspect([archive])
    assert seen.contents == [("airspaces", 1)]
    assert any("more.zip" in note for note in seen.notes) and any("readme.txt" in note for note in seen.notes)
    found = aero.add([archive])
    assert rows(found)[0]["document"] == "x.zip/inside/de_asp.geojson"
    folder = tmp_path / "folder"
    write(folder, "de_asp.geojson", airspace())
    write(folder, ".hidden.geojson", airspace())
    assert aero.inspect([folder]).contents == [("airspaces", 1)]


@pytest.mark.parametrize(
    "name", ["../outside.geojson", "/etc/outside", "a/../../b", "..\\outside", "C:\\outside"]
)
def test_a_zip_with_a_path_outside_is_refused(tmp_path, name):
    archive = pack(tmp_path / "bad.zip", {"good.geojson": "{}", name: "x"})
    with pytest.raises(aero.AeroError, match="points outside"):
        aero.inspect([archive])
    assert not (tmp_path / "outside.geojson").exists()
    assert list(store.aero_folder().iterdir()) == []


def test_a_zip_that_grows_too_large_is_stopped(tmp_path, monkeypatch):
    from visualizair.aero import files

    monkeypatch.setattr(files, "MAX_ZIP_BYTES", 100_000)
    archive = pack(tmp_path / "bomb.zip", {f"{n}.geojson": "0" * 60_000 for n in range(2)})
    with pytest.raises(aero.AeroError, match="too large"):
        aero.inspect([archive])
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 1000)
    with pytest.raises(aero.AeroError, match="larger than"):
        aero.inspect([write(tmp_path, "x.geojson", *[airspace()] * 3)])
    monkeypatch.setattr(files, "MAX_FILES", 1)
    with pytest.raises(aero.AeroError, match="more than 1"):
        aero.inspect([archive])


def test_damaged_zip_files_are_explained(tmp_path):
    archive = pack(tmp_path / "x.zip", {"x.geojson": "0123456789" * 10_000})
    content = bytearray(archive.read_bytes())
    content[60:80] = b"\0" * 20
    archive.write_bytes(content)
    with pytest.raises(aero.AeroError, match="damaged"):
        aero.inspect([archive])


def test_a_zip_that_only_holds_air_is_stopped(tmp_path, monkeypatch):
    from visualizair.aero import files

    monkeypatch.setattr(files, "_SMALL_BYTES", 1000)
    archive = pack(tmp_path / "bomb.zip", {"x.geojson": "0" * 5_000_000})
    with pytest.raises(aero.AeroError, match="too large"):
        aero.inspect([archive])


def test_a_member_without_a_name(tmp_path):
    archive = pack(
        tmp_path / "x.zip",
        {".": "x", "x.geojson": json.dumps({"type": "FeatureCollection", "features": [airspace()]})},
    )
    assert aero.inspect([archive]).contents == [("airspaces", 1)]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b'{"type": "FeatureCollection", "features": [{"type": "Fea', "x.geojson ends in the middle"),
        (b'{"type": "FeatureCollection", "features": [12.', "x.geojson ends in the middle"),
        (b'{"type": "FeatureCollection", "features": [}, {}, {}, {}, {}, {}]}', "damaged: .* in line 1"),
        ('{"name": "K\xf6ln"}'.encode("latin-1"), "x.geojson is not in UTF-8"),
        (b"\n<!DOCTYPE html><html><body>Sign in</body></html>", "x.geojson is a web page"),
        (b"", "x.geojson is empty"),
    ],
)
def test_damaged_files_are_explained(tmp_path, content, message):
    (tmp_path / "x.geojson").write_bytes(content)
    with pytest.raises(aero.AeroError, match=message):
        aero.inspect([tmp_path / "x.geojson"])
    # Beside a good file it is a note.
    notes = aero.inspect([tmp_path / "x.geojson", write(tmp_path, "good.geojson", airspace())]).notes
    assert [note for note in notes if re.search(message, note)]


def test_a_json_file_that_would_fill_the_memory(tmp_path, monkeypatch):
    from visualizair.aero import model

    monkeypatch.setattr(model, "MAX_JSON_BYTES", 300)
    with pytest.raises(aero.AeroError, match="Divide it into several files"):
        aero.inspect([write(tmp_path, "x.geojson", airspace())])


def test_files_that_nobody_knows(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.7")
    with pytest.raises(aero.AeroError, match="No reader knows a.pdf"):
        aero.inspect([tmp_path / "a.pdf"])
    with pytest.raises(aero.AeroError, match="does not exist"):
        aero.inspect([tmp_path / "b.pdf"])
    with pytest.raises(aero.AeroError, match="no files"):
        aero.inspect([])
    with pytest.raises(aero.AeroError, match="airports"):
        aero.inspect(
            [write(tmp_path, "x.geojson", {"properties": {"_id": "x", "trafficType": []}, "geometry": None})]
        )


# --- Plugins -------------------------------------------------------------------------------------------------------


def test_sources_and_readers_are_checked_when_they_are_added():
    class Reader:
        id, title = "mine", "Mine"

        class Options(BaseModel):
            wanted: int

        def detect(self, probe): ...
        def read(self, documents, options): ...

    with pytest.raises(aero.AeroError, match="need a default: wanted"):
        as_reader(Reader)
    Reader.Options = NoOptions
    assert as_reader(Reader).id == "mine"
    del Reader.read
    with pytest.raises(aero.AeroError, match="it has no read"):
        as_reader(Reader)

    class Source:
        id, title, licence, url, note = "mine", "Mine", Licence("CC0"), "https://example.org", ""
        hosts = "example.org"

        def countries(self): ...
        def fetch(self, ctx, country): ...

    with pytest.raises(aero.AeroError, match="list of server names"):
        as_source(Source)
    Source.hosts = ("example.org",)
    assert as_source(Source()).title == "Mine"
    Source.id = "with space"
    with pytest.raises(aero.AeroError, match="cannot be the id"):
        as_source(Source)


def test_a_reader_that_fails_does_not_stop_the_others(tmp_path, monkeypatch):
    class Broken:
        id, title, Options = "broken", "Broken", NoOptions

        def detect(self, probe):
            raise KeyError("oops")

        def read(self, documents, options): ...

    bundled = registry.readers()
    monkeypatch.setattr(registry, "readers", lambda: {"broken": Broken(), **bundled})
    with pytest.warns(UserWarning, match="broken.*oops"):
        assert aero.inspect([write(tmp_path, "x.geojson", airspace())]).reader == "openaip"
    # If nobody else knows the file, its mistake is a better reason than that no reader knows it.
    (tmp_path / "y.txt").write_text("something")
    with (
        pytest.warns(UserWarning, match="broken.*oops"),
        pytest.raises(
            aero.AeroError, match=r"y.txt cannot be read. The reader 'broken' failed \(KeyError: 'oops'"
        ),
    ):
        aero.inspect([tmp_path / "y.txt"])


def test_a_plugin_adds_a_source_and_a_reader():
    plugin = vz.Plugin(id="office", api=1)

    @plugin.aero_reader
    class Reader:
        id, title, Options = "office-csv", "Office", NoOptions

        def detect(self, probe): ...
        def read(self, documents, options): ...

    assert plugin.aero_readers["office-csv"].title == "Office"
    with pytest.raises(vz.plugins.PluginError, match="it has no"):
        plugin.aero_source(Reader)


def test_the_answers_have_the_form_of_the_page():
    answer = aero.source_answer(aero.sources()["openaip"])
    assert answer["licence"] == "CC BY-NC 4.0: not for commercial use"
    assert {"code": "DE", "name": "Germany"} in answer["countries"]
    assert set(answer) == {"id", "title", "licence", "url", "note", "countries"}


def test_opening_visualizair_loads_no_library_for_shapes():
    import subprocess
    import sys

    code = (
        "import sys, visualizair.aero; print([m for m in ('shapely', 'pyproj', 'lxml') if m in sys.modules])"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"


def test_ground_is_a_limit_like_any_other():
    assert GROUND == limit(0, 1, 0)
    assert Document  # part of the public interface


def test_names_that_differ_only_in_capitals(tmp_path):
    """One folder for Windows and macOS, two for Linux. Every set is found under the id that it was given."""
    file = write(tmp_path, "x.geojson", airspace())
    ids = [
        aero.add([file], fields={"title": title, "effective_from": date}).id
        for title, date in (("Study", "2026-01-01"), ("study", "2026-06-01"), ("STUDY", "2026-01-01"))
    ]
    assert sorted(found.id for found in aero.sets()) == sorted(ids) and len(set(ids)) == 3
    for id in ids:
        assert set(aero.open_set(id).table("airspaces")["set"].to_pylist()) == {id}
        aero.remove(id)
    assert aero.sets() == []


def test_names_that_windows_does_not_allow(tmp_path):
    assert (store.part("Aux"), store.part("Com1"), store.part("Auxiliary")) == ("Aux_", "Com1_", "Auxiliary")
    archive = tmp_path / "all.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        packed.writestr("areas.geojson?v=2", write(tmp_path, "x.geojson", airspace()).read_bytes())
    found = aero.add([archive], fields={"title": "Aux", "effective_from": "2026-01-01"})
    assert found.id == "files/Aux_/2026-01-01"
    assert found.facts["documents"][0]["file"].endswith("areas.geojsonv2.gz")


def test_a_set_that_another_program_reads(records, monkeypatch):
    found = records(area())

    def refuse(self, target):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(store.patient, "PATIENCE_S", 0.05)
    monkeypatch.setattr(store.sys, "platform", "win32")
    with monkeypatch.context() as held:
        held.setattr(Path, "rename", refuse)
        with pytest.raises(aero.AeroError, match="Another program is reading"):
            aero.remove(found.id)
    assert aero.open_set(found.id)
