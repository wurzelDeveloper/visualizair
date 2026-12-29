"""Procedures: what is stored of them, the heights that they are drawn at, and what the page and SQL get."""

import json

import duckdb
import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely
from shapely.geometry import LineString, MultiLineString, box

from visualizair import aero
from visualizair.aero import geometry, page, profile
from visualizair.aero.model import Airspace, Leg, Limit, Point, Procedure, ProcedurePart, Volume

FT = 0.3048
#: Frankfurt, from the list of airports that comes with the program.
EDDF = (8.5706, 50.0333)


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


def feet(value):
    return Limit(value, "FT", "MSL")


def leg(*corners, **fields):
    return Leg(LineString(corners) if corners else None, **fields)


def procedure(*parts, native_id="p", name="TEST 1A", kind="star", **fields):
    """Each part is a list of legs, or a ``ProcedurePart``."""
    made = [part if isinstance(part, ProcedurePart) else ProcedurePart(part) for part in parts]
    return Procedure(native_id, name, kind, "made up", made, **fields)


def heights_of(found):
    return [
        one and [round(height, 1) for height in one]
        for one in aero.page_table(found, "procedure_legs")["heights"].to_pylist()
    ]


def codes(found):
    return [(issue["severity"], issue["code"]) for issue in found.issues()]


# --- Records ------------------------------------------------------------------------------------------------------


def test_everything_of_a_procedure_is_kept(records):
    legs = [
        Leg(type="IF", end="ALPHA", position=(9, 53)),
        leg(
            *((9, 53), (9, 54)),
            type="TF",
            start="ALPHA",
            end="BRAVO",
            lower=feet(5000),
            upper=Limit(110, "FL", "STD"),
            height_rule="between",
            speed_kt=220,
            speed_rule="at_or_below",
            course=360,
            turn="left",
            fly_over=True,
            remarks="by  ATC only",
            calculated_m=250,
        ),
    ]
    found = records(
        procedure(
            ProcedurePart(legs, "RW25C", "runway", ["25c", "25L"]),
            designator="TEST1A",
            airport="eddf",
            runways="25C/25L",
            country="DE",
            rnav=True,
            description="Climb\n  straight ahead",
            remarks="noise",
        )
    )
    (row,) = found.table("procedures").to_pylist()
    assert (row["set"], row["uid"], row["name"], row["designator"]) == (found.id, "p", "TEST 1A", "TEST1A")
    assert (row["kind"], row["airport"], row["runways"], row["rnav"]) == (
        "star",
        "EDDF",
        ["25C", "25L"],
        True,
    )
    assert (row["country"], row["description"], row["remarks"]) == ("DE", "Climb straight ahead", "noise")
    assert (row["west"], row["south"], row["east"], row["north"]) == (9, 53, 9, 54)
    # One degree of latitude there, on the ellipsoid.
    assert row["has_path"] and row["length_m"] == pytest.approx(111_300, abs=50)
    first, second = found.table("procedure_legs").to_pylist()
    assert (first["leg"], first["type"], first["end_fix"], first["geometry"]) == (0, "IF", "ALPHA", None)
    assert (second["part"], second["leg"], second["part_role"], second["part_runways"]) == (
        *(0, 1, "runway"),
        ["25C", "25L"],
    )
    assert (second["start_fix"], second["end_fix"]) == ("ALPHA", "BRAVO")
    assert (second["longitude"], second["latitude"]) == (9, 54)
    assert (second["lower_text"], second["upper_text"]) == ("5000 ft MSL", "FL 110")
    assert (second["height_rule"], second["speed_kt"], second["speed_rule"]) == (
        "between",
        220,
        "at_or_below",
    )
    assert (second["course"], second["turn"], second["fly_over"]) == (360, "left", True)
    assert (second["remarks"], second["length_m"]) == ("by ATC only", row["length_m"])
    assert (first["calculated_m"], second["calculated_m"]) == (0, 250)
    assert aero.page_table(found, "procedure_legs")["calculated_m"].to_pylist() == [0, 250]
    shape = shapely.from_wkb(second["geometry"])
    assert (shape.geom_type, shape.has_z) == ("LineString", True)
    assert found.issues() == []
    assert "1 procedures" in str(found)


def test_what_the_set_says(records):
    path = [leg((9, 53), (10, 54))]
    found = records(
        procedure(path, native_id="a"),
        procedure(path, native_id="b", kind="sid"),
        procedure(native_id="c", kind="sid", description="Climb to 2000 ft."),
        procedure([Leg()], native_id="d", kind="sid"),
        Point("v", "NOVEMBER", "vfr", "x", 11, 53, ident="N", airports=["eddf", "EDFE"], remarks="tower"),
    )
    info = found.answer()
    assert info["counts"]["procedures"] == 4
    assert info["procedures"] == [
        {"kind": "sid", "procedures": 3, "drawn": 1},
        {"kind": "star", "procedures": 1, "drawn": 1},
    ]
    assert info["pointKinds"] == [{"kind": "vfr", "points": 1}]
    assert info["box"] == [9, 53, 11, 54]
    # Said once for the file and not once for each.
    (issue,) = found.issues()
    assert (issue["severity"], issue["code"]) == ("info", "no_path")
    assert issue["detail"].startswith("2 procedures are published without a path")
    (point,) = found.table("points").to_pylist()
    assert (point["ident"], point["airports"], point["remarks"]) == ("N", ["EDDF", "EDFE"], "tower")


def test_a_set_of_procedures_in_words_only(records):
    found = records(procedure(description="Follow the river."))
    assert found.answer()["box"] is None
    table = aero.page_table(found, "procedures").to_pylist()
    assert (table[0]["has_path"], table[0]["description"]) == (False, "Follow the river.")
    legs = aero.page_table(found, "procedure_legs")
    assert (len(legs), legs.schema) == (0, page.PROCEDURE_LEGS)


def test_odd_values_cost_only_themselves(records):
    good = leg((9, 53), (9, 54))
    with np.errstate(invalid="ignore"):
        no_number = leg((9, 53), (float("nan"), 54))
    odd = [
        leg((9, 53), (9, 95)),
        leg((9, 53), (9, 53)),
        Leg(box(9, 53, 10, 54)),
        Leg(LineString()),
        no_number,
        Leg(position=(500, 0)),
        leg((9, 54), (9, 55), height_rule="maybe", speed_kt=-3, speed_rule="between", course=float("nan")),
        leg((9, 55), (9, 56), length_m="far", turn="up"),
    ]
    found = records(
        procedure(ProcedurePart([good, *odd], role="castle"), kind="joust"),
        procedure([good], native_id="p"),
        procedure([good], native_id="list", name=["a"]),
    )
    rows = found.table("procedures").to_pylist()
    assert [(row["uid"], row["kind"]) for row in rows] == [("p", "other"), ("p-2", "star")]
    shapes = [row["geometry"] is not None for row in found.table("procedure_legs").to_pylist()]
    assert shapes == [True, *[False] * 6, True, True, True]
    # Two legs with the same mistake are said together.
    counted = {code: codes(found).count(("warning", code)) for _, code in codes(found)}
    assert counted == {
        **{"impossible_position": 2, "no_path": 3, "unknown_rule": 3, "impossible_number": 3},
        **{"unknown_role": 1, "unknown_kind": 1, "duplicate_id": 1, "unreadable": 0},
    }


def test_a_path_over_180_degrees_is_cut(records):
    way = leg((178, 0), (-178, 4), (-177, 4), lower=feet(1000))
    found = records(procedure([way, leg((-177, 4), (179, 4))]))
    first, second = found.table("procedure_legs").to_pylist()
    shape = shapely.from_wkb(first["geometry"])
    assert [list(map(tuple, np.round(shapely.get_coordinates(part), 6))) for part in shape.geoms] == [
        [(178, 0), (180, 2)],
        [(-180, 2), (-178, 4), (-177, 4)],
    ]
    assert shapely.from_wkb(second["geometry"]).geom_type == "MultiLineString"
    assert (second["longitude"], second["latitude"]) == (179, 4)
    table = aero.page_table(found, "procedure_legs").to_pylist()
    assert (table[0]["path_starts"], len(table[0]["path"]), len(table[0]["heights"])) == ([0, 2], 5, 5)
    assert found.answer()["box"] == [178, 0, -177, 4]


@pytest.mark.parametrize(
    ("corners", "expected"),
    [
        ([(170, 0), (180, 0), (190, 0)], [[(170, 0), (180, 0)], [(-180, 0), (-170, 0)]]),
        ([(170, 0), (180, 0), (170, 1)], [[(170, 0), (180, 0), (170, 1)]]),
        ([(180, 0), (180, 1), (-179, 1)], [[(-180, 0), (-180, 1), (-179, 1)]]),
        ([(-179, 0), (179, 2)], [[(-179, 0), (-180, 1)], [(180, 1), (179, 2)]]),
    ],
)
def test_corners_that_lie_on_180_degrees(corners, expected):
    shape = geometry.drawn(geometry.line(LineString(corners)), False)
    assert [list(part.coords) for part in shapely.get_parts(shape)] == expected


# --- Heights for drawing --------------------------------------------------------------------------------------------


def test_between_two_heights_the_way_is_even(records):
    legs = [
        Leg(end="A", lower=feet(3000), height_rule="at_or_above"),
        leg((9, 53), (9, 53.5)),
        leg((9, 53.5), (9, 53.75), (9, 54), lower=feet(5000), upper=feet(6000)),
        leg((9, 54), (9, 55), lower=feet(7000), upper=feet(9000), height_rule="between"),
        leg((9, 55), (9, 56)),
    ]
    found = records(procedure(legs))
    fix, *drawn = heights_of(found)
    assert fix is None
    assert [height / FT for one in drawn for height in one] == pytest.approx(
        [3000, 4000, 4000, 4500, 5000, 5000, 7000, 7000, 7000], abs=1
    )
    first = aero.page_table(found, "procedure_legs").to_pylist()[0]
    assert first["end_height_m"] == pytest.approx(3000 * FT)
    assert (first["longitude"], first["latitude"]) == (9, 53)


def test_at_or_below_is_no_height_that_is_flown(records):
    """A missed approach must not climb like a wall to the height that it may not exceed."""
    up_to = lambda high, low=None: {  # noqa: E731
        **{"upper": feet(high), "height_rule": "at_or_below"},
        **({"lower": feet(low)} if low else {}),
    }

    def ends(*fields):
        legs = [leg((9, 50 + n), (9, 51 + n), **one) for n, one in enumerate(fields)]
        found = records(procedure([Leg(end="A", position=(9, 50), lower=feet(0)), *legs]))
        rows = found.table("procedure_legs").to_pylist()[1:]
        return [round(row["end_height_m"] / FT, -1) for row in rows]

    top = {"lower": feet(4000)}
    # Between other heights the way only stays below it, and not lower than its own lower one.
    assert ends(up_to(3000), top) == [2000, 4000]
    assert ends(up_to(1000), top) == [1000, 4000]
    assert ends(up_to(3500, 2500), top) == [2500, 4000]
    assert ends(up_to(3500, 500), top) == [2000, 4000]
    # Where nothing follows it is the only height there is, and only the last one of several.
    assert ends(up_to(3000)) == [3000]
    assert ends(up_to(3000, 1200)) == [1200]
    assert ends(up_to(2900), up_to(4000)) == [2000, 4000]


def test_a_height_that_nobody_could_fly_is_left_out_and_said(records):
    """Typing errors of the publisher: 90 ft instead of FL 90, and a zero too much."""
    climb = [
        leg((9, 50 + n / 10), (9, 50.1 + n / 10), end=f"P{n}", lower=feet(3000 * (n + 1))) for n in range(4)
    ]
    climb[2].lower, climb[2].height_rule, climb[2].remarks = feet(90), "at_or_above", "by day"
    found = records(procedure(climb))
    rows = found.table("procedure_legs").to_pylist()
    assert [round(row["end_height_m"] / FT, -1) for row in rows] == [3000, 6000, 9000, 12000]
    # What is published stays as it is.
    assert (rows[2]["lower_text"], rows[2]["lower_m"]) == ("90 ft MSL", pytest.approx(90 * FT))
    note = "the height does not fit those before and after it and is not used for drawing"
    assert [row["remarks"] for row in rows] == [None, None, f"by day; {note}", None]
    (issue,) = found.issues()
    assert (issue["severity"], issue["code"]) == ("warning", "doubtful_height")
    assert issue["detail"].startswith("the height at P2 (at or above 90 ft MSL) does not fit")


@pytest.mark.parametrize(
    ("heights", "doubtful"),
    [
        ([500, 1000, 12_000], [False, False, True]),  # the last one, with only one beside it
        ([12_000, 1000, 500], [True, False, False]),
        ([500, 12_000, 1000], [False, True, False]),
        ([500, 1000, 4500], [False] * 3),  # steep, but real departures are like that
        ([500, 3000, 500], [False] * 3),  # 11 %
        ([500, 12_000], [False] * 2),  # one of the two is wrong, but nobody knows which
    ],
)
def test_which_heights_are_doubtful(heights, doubtful):
    """Heights in metres, at the ends of ways of 22 km each."""
    ways = [
        profile.Way(np.array([[9 + n / 5, 0, np.nan], [9.2 + n / 5, 0, np.nan]]), height)
        for n, height in enumerate(heights)
    ]
    profile.draw([ways], {})
    assert [way.doubtful for way in ways] == doubtful
    assert [way.end == height for way, height in zip(ways, heights, strict=True)] == [
        not one for one in doubtful
    ]


def test_what_is_wrong_with_many_legs_is_said_once(records):
    without = Limit(1500, "FT", None)
    legs = [leg((9, 50 + n), (9, 51 + n), lower=without, turn="up") for n in range(5)]
    issues = records(procedure(legs)).issues()
    assert sorted(issue["detail"] for issue in issues) == [
        "part 1, leg 1 and 4 more: lower limit 1500 ft (reference not published): compared as if it were above sea"
        " level",
        'part 1, leg 1 and 4 more: the turn "up" is left out',
    ]


def test_heights_of_the_path_come_first(records):
    own = leg((9, 53, 100), (9, 54, 300), lower=feet(9000))
    without = leg((9, 54), (9, 55))
    after = leg((9, 55, 500), (9, 56, 600))
    drawn = heights_of(records(procedure([own, without, after])))
    assert drawn == [[100, 300], [300, 500], [500, 600]]


def test_nothing_is_invented_if_no_height_is_known(records):
    found = records(procedure([leg((9, 53), (9, 54))]))
    assert heights_of(found) == [None]
    shape = shapely.from_wkb(found.table("procedure_legs")["geometry"][0].as_py())
    assert not shape.has_z


def test_a_part_begins_with_the_height_of_the_one_before(records):
    """Whatever their order, and also if they go round in a circle."""
    common = [leg((9, 54.001), (9, 55))]
    runway = [leg((9, 53), (9, 54), lower=feet(4000))]
    assert heights_of(records(procedure(common, runway)))[0] == pytest.approx([4000 * FT] * 2, abs=0.1)
    there, back = [leg((9, 53), (9, 54))], [leg((9, 54), (9, 53))]
    assert heights_of(records(procedure(there, back))) == [None, None]


def test_many_parts_in_a_row(records):
    """More than Python can go into, the last one first."""
    chain = [[leg((9, n / 100), (9, (n + 1) / 100))] for n in range(1500)]
    chain[0][0].lower = feet(1000)
    assert set(map(tuple, heights_of(records(procedure(*chain[::-1]))))) == {(304.8, 304.8)}


def test_a_departure_begins_at_the_elevation_of_its_airport(records):
    x, y = EDDF
    ground = profile.elevation("EDDF", EDDF)
    assert 90 < ground < 130
    up = [leg((x, y), (x + 0.2, y), lower=feet(5000))]
    far = [leg((x + 1, y), (x + 2, y), lower=feet(5000))]
    level = pytest.approx([5000 * FT] * 2, abs=0.1)

    def drawn(*parts, **fields):
        return heights_of(records(procedure(*parts, **{"kind": "sid", "airport": "EDDF", **fields})))

    assert drawn(up) == [pytest.approx([ground, 5000 * FT], abs=0.1)]
    assert drawn(up, ProcedurePart(up, role="runway"))[1][0] == pytest.approx(ground, abs=0.1)
    # Not if it begins elsewhere, is no departure, or the airport is not known.
    assert drawn(far) == drawn(up, kind="star") == drawn(up, airport="XXXX") == [level]


def test_a_hold_does_not_let_the_way_go_down_and_up_again(records):
    hold = leg((9.1, 54), (9, 54), type="HM", lower=feet(3000), height_rule="at_or_above")
    to, on = leg((9, 53), (9, 54), lower=feet(8000)), leg((9, 54), (9, 55), lower=feet(6000))
    assert heights_of(records(procedure([to, hold, on]))) == [
        *[pytest.approx([8000 * FT] * 2, abs=0.1)] * 2,
        pytest.approx([8000 * FT, 6000 * FT], abs=0.1),
    ]
    # Its height counts if it is the only one there.
    to.lower = Limit()
    assert heights_of(records(procedure([to, hold, on])))[1] == pytest.approx([3000 * FT] * 2, abs=0.1)
    assert heights_of(records(procedure([hold]))) == [pytest.approx([3000 * FT] * 2, abs=0.1)]
    assert heights_of(records(procedure([Leg(type="HM"), leg((9, 53), (9, 54), type="HM")]))) == [None, None]
    # Nor after a height that must not be exceeded.
    to.upper, to.height_rule = feet(8000), "at_or_below"
    assert heights_of(records(procedure([to, hold, on])))[1] == pytest.approx([8000 * FT] * 2, abs=0.1)


def test_steps_of_no_length_and_single_places_break_nothing():
    corners = np.array([[9, 53, np.nan]] * 2)
    ways = [
        [profile.Way(corners, 100.0), profile.Way(np.empty((0, 3)), 200.0, (9, 53))],
        [profile.Way(np.empty((0, 3)), 300.0)],
        [],
    ]
    profile.draw(ways, {0: 5.0})
    # Several heights at one place: each corner keeps its own.
    assert ways[0][0].end == 100 and ways[0][1].end == 200
    assert np.isfinite(ways[0][0].heights).all()
    assert ways[1][0].end is None


# --- What leaves the store ------------------------------------------------------------------------------------------


def test_the_tables_of_the_page(records):
    pieces = MultiLineString([[(9, 53), (9, 54)], [(9, 54.5), (9, 55), (9, 56)]])
    words = [
        Leg(end="A", position=(1, 2), speed_kt=210, speed_rule="at_or_above"),
        Leg(pieces, lower=feet(5000), height_rule="at_or_above", speed_kt=220, speed_rule="at_or_below"),
        leg((9, 56), (9, 57), upper=feet(6000), lower=feet(6000), height_rule="at"),
        leg((9, 57), (9, 58), upper=Limit(70, "FL", "STD"), lower=feet(6000)),
    ]
    found = records(
        procedure([leg((1, 1), (2, 2))], native_id="a"),
        procedure(ProcedurePart(words, runways=["05", "23"]), native_id="b", runways=["05", "23"]),
    )
    procedures = aero.page_table(found, "procedures")
    assert procedures.schema == page.PROCEDURES
    assert procedures["number"].to_pylist() == [0, 1]
    assert procedures["runways"].to_pylist() == [None, "05/23"]
    legs = aero.page_table(found, "procedure_legs")
    assert legs.schema == page.PROCEDURE_LEGS
    assert all(column.num_chunks == 1 for column in legs.columns)
    rows = legs.to_pylist()
    assert [row["procedure"] for row in rows] == [0, 1, 1, 1, 1]
    assert rows[1]["part_runways"] == "05/23"
    assert [row["height_text"] for row in rows[1:]] == [
        None,
        "at or above 5000 ft MSL",
        "at 6000 ft MSL",
        "6000 ft MSL to FL 70",
    ]
    assert [(row["lower_text"], row["upper_text"]) for row in rows[2:4]] == [
        ("5000 ft MSL", None),
        ("6000 ft MSL", "6000 ft MSL"),
    ]
    assert [row["speed_text"] for row in rows[:3]] == [None, "min 210 kt", "max 220 kt"]
    assert [row["path_starts"] for row in rows] == [[0], [], [0, 2], [0], [0]]
    assert rows[2]["path"] == [[9, 53], [9, 54], [9, 54.5], [9, 55], [9, 56]]
    assert [row["heights"] and len(row["heights"]) for row in rows] == [None, None, 5, 2, 2]


@pytest.fixture
def old_set(records):
    """A set as version 0.1 wrote it: without procedures, and with fewer columns of the points."""
    volume = Volume(box(9, 53, 10, 54), feet(1000), feet(2000), "D")
    found = records(
        Airspace("a", "A", "tma", "x", [volume]),
        Point("v", "NOVEMBER", "vfr", "x", 9, 53),
        Point("w", "WAYPT", "ifr", "x", 9, 53),
    )
    for table in ("procedures", "procedure_legs"):
        (found.folder / f"{table}.parquet").unlink()
    points = pq.read_table(found.folder / "points.parquet", partitioning=None)
    pq.write_table(points.drop_columns(["ident", "airports", "remarks"]), found.folder / "points.parquet")
    file = found.folder / "set.json"
    facts = json.loads(file.read_text(encoding="utf-8"))
    facts["format"] = 1
    del facts["info"]["procedures"], facts["info"]["pointKinds"], facts["info"]["counts"]["procedures"]
    file.write_text(json.dumps(facts), encoding="utf-8")
    return aero.open_set(found.id)


def test_a_set_of_the_first_format_stays_usable(old_set):
    info = old_set.answer()
    assert (info["counts"]["procedures"], info["procedures"]) == (0, [])
    assert info["pointKinds"] == [{"kind": "ifr", "points": 1}, {"kind": "vfr", "points": 1}]
    assert "0 procedures" in str(old_set)
    points = aero.page_table(old_set, "points").to_pylist()
    assert (points[0]["name"], points[0]["ident"], points[0]["airports"]) == ("NOVEMBER", None, None)
    assert len(aero.page_table(old_set, "airspaces")) == 1
    for name, schema in (("procedures", page.PROCEDURES), ("procedure_legs", page.PROCEDURE_LEGS)):
        assert aero.page_table(old_set, name).equals(schema.empty_table())
    con = duckdb.connect()
    aero.views(con)
    assert con.sql("SELECT name, airports FROM aero_points ORDER BY name").fetchall() == [
        ("NOVEMBER", None),
        ("WAYPT", None),
    ]
    assert con.sql("SELECT count(*) FROM procedures").fetchall() == [(0,)]


def test_old_and_new_sets_together_in_sql(old_set, records):
    records(procedure([leg((9, 53), (9, 54), end="BRAVO")], airport="EDDF", runways=["05"]), title="New")
    con = duckdb.connect()
    aero.views(con)
    assert con.sql("SELECT name, airport, runways FROM procedures").fetchall() == [
        ("TEST 1A", "EDDF", ["05"])
    ]
    assert con.sql("SELECT end_fix, start_height_m FROM procedure_legs").fetchall() == [("BRAVO", None)]
    assert con.sql("SELECT count(*) FROM airspaces").fetchall() == [(1,)]


def test_a_missing_table_of_a_new_set_is_a_damage(records):
    found = records(procedure([leg((9, 53), (9, 54))]))
    (found.folder / "procedure_legs.parquet").unlink()
    assert aero.sets() == []
    assert "procedure_legs.parquet" in aero.damaged()[0]["reason"]
