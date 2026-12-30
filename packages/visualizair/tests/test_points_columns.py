"""Attributes that belong to no plugin: "points.squawk" and the other columns whose values change during a flight."""

import datetime as dt

import pyarrow.parquet as pq
import pytest
from conftest import T0, track

import visualizair as vz
from visualizair.cli import main
from visualizair.plugins import PluginError, points
from visualizair.plugins.flight_attributes import execute_attributes


def values(ds, column):
    """The rows, with the flights counted from 1, and the whole result."""
    result = execute_attributes(points.attributes_for(column, ds), ds)
    ids = [id for (id,) in ds.sql("SELECT flight_id FROM flights ORDER BY flight_id").fetchall()]
    rows = result.tables[0].arrow.to_pylist()
    return [row | {"flight_id": ids.index(row["flight_id"]) + 1} for row in rows], result


def limit(monkeypatch, **limits):
    """What was stored with another limit does not count."""
    for name, value in (limits | {"VERSION": points.VERSION + 1}).items():
        monkeypatch.setattr(points, name, value)


def shares(ds, column):
    rows, _ = values(ds, column)
    return [(row["flight_id"], row["value"], round(row["share"], 2)) for row in rows]


@pytest.fixture
def ds(load):
    """Flight 1 has two squawks and one position without; flight 2 has none; flight 3 has one."""
    first = track("aa", seconds=99, callsign="DLH1", alert=False, sector=7, note=" low ", height=1.5)
    for i, row in enumerate(first):
        row["squawk"] = "1000" if i < 60 else None if i == 60 else "7000"
        row["alert"] = i >= 90
        row["sector"] = 7 if i < 25 else 8
        row["height"] = float("nan") if i == 0 else float("inf") if i == 1 else 100.0 - i
        row["seen"] = T0 + dt.timedelta(hours=5 - i / 100)
        row["day"] = dt.date(2026, 5, 1 + i // 50)
        row["note"] = " low " if i < 50 else "" if i < 75 else "low"
        row["tags"] = ["a"] if i < 50 else ["b"]
        row["odd . name"] = "x" if i else "y"
    first[50]["callsign"] = "DLH2"
    second = track("bb", 50, seconds=100, lat=50, callsign="BAW1", tags=["a"], rules="IFR")
    third = track("cc", 60, seconds=100, lat=47, squawk="7000", tags=["a"], rules="VFR", sector=9)
    return load(first + second + third)


def test_every_value_of_a_flight_with_its_share_of_the_plausible_positions(ds):
    assert shares(ds, "squawk") == [(1, "1000", 60), (1, "7000", 39), (3, "7000", 100)]
    assert shares(ds, "callsign") == [(1, "DLH1", 99), (1, "DLH2", 1), (2, "BAW1", 100)]
    _, result = values(ds, "squawk")
    assert result.tables[0].title == "Squawk" and result.tables[0].column("share").unit == "%"
    assert "marked as implausible" in result.notes[0]


def test_yes_no_and_whole_numbers_with_few_values_are_like_texts(ds):
    assert shares(ds, "alert") == [(1, False, 90), (1, True, 10)]
    assert shares(ds, "sector") == [(1, 8, 75), (1, 7, 25), (3, 9, 100)]
    # Blanks around a text say nothing, and an empty one is no value.
    assert shares(ds, "note") == [(1, "low", 75)]
    assert shares(ds, "odd . name") == [(1, "x", 99), (1, "y", 1)]


def test_measurements_and_times_have_limits(ds):
    rows, result = values(ds, "height")
    assert rows == [{"flight_id": 1, "lowest": 1.0, "highest": 98.0, "first": 98.0, "last": 1.0}]
    (row,), result = values(ds, "seen")
    assert (row["first"], row["last"]) == (row["highest"], row["lowest"])
    assert row["highest"] == T0 + dt.timedelta(hours=5)
    assert result.tables[0].kind("first") == "time" and result.tables[0].column("lowest").title == "Earliest"
    # "day" is a name of the engine, so the column got another one.
    (row,), result = values(ds, "day_source")
    assert (row["lowest"], row["highest"]) == (dt.date(2026, 5, 1), dt.date(2026, 5, 2))


def test_whole_numbers_with_many_values_are_measurements(load, monkeypatch):
    rows = track(seconds=9)
    for i, row in enumerate(rows):
        row["counter"] = i * i
    ds = load(rows)
    limit(monkeypatch, MOST_VALUES=10)
    assert len(values(ds, "counter")[0]) == 10
    limit(monkeypatch, MOST_VALUES=9)
    assert values(ds, "counter")[0] == [{"flight_id": 1, "lowest": 0, "highest": 81, "first": 0, "last": 81}]


def test_positions_that_are_marked_as_implausible_do_not_count(load):
    rows = track(seconds=100, squawk="1000")
    rows[50] |= {"latitude": rows[50]["latitude"] + 5, "squawk": "7700"}
    ds = load(rows)
    assert ds.sql("SELECT count(*) FROM points WHERE NOT plausible").fetchall() == [(1,)]
    assert shares(ds, "squawk") == [(1, "1000", 100)]


def test_too_many_rows_are_refused_in_words(ds, monkeypatch):
    limit(monkeypatch, MAX_ROWS=3)
    assert len(shares(ds, "callsign")) == 3
    limit(monkeypatch, MAX_ROWS=2)
    with pytest.raises(PluginError, match="more than 2 different values in the column callsign"):
        shares(ds, "callsign")


def test_a_recording_without_the_values_has_an_empty_table(load):
    rows, result = values(load(track()), "squawk")
    assert rows == [] and result.facts["Flights with a row"] == 0


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ("squawl", '"points.squawl", did you mean "squawk"'),
        ("latitude", 'no attributes "points.latitude"'),
        ("tags", "holds lists, by which nobody can filter"),
        ("rules", "one value for each flight, so it belongs to the table of flights"),
        ("", "no attributes"),
    ],
)
def test_other_columns_are_refused_with_the_reason(ds, column, message):
    with pytest.raises(PluginError, match=message):
        points.attributes_for(column, ds)


def test_only_the_columns_that_change_are_offered(ds):
    assert list(points.columns_of(ds)) == [
        *("squawk", "callsign", "alert", "day_source", "height", "note", "odd . name", "sector", "seen"),
    ]


@pytest.mark.parametrize(
    ("type_", "expected"),
    [
        ("BIGINT", 7),
        ("UTINYINT", 7),
        ("DECIMAL(18,0)", 7),
        ("DECIMAL(9,2)", None),
        ("TIME", "03:04:05"),
        ("UUID", "00000000-0000-0000-0000-000000000007"),
    ],
)
def test_every_type_of_duckdb_has_its_place(ds, monkeypatch, type_, expected):
    """A file can bring types of which the reader of the tests knows nothing."""
    made = {
        "TIME": "TIME '03:04:05'",
        "UUID": "'00000000-0000-0000-0000-000000000007'::UUID",
    }.get(type_, f"7::{type_}")
    monkeypatch.setitem(ds.manifest["extra_columns"]["points"], "made", type_)
    ds._con.execute(f"CREATE OR REPLACE VIEW points AS SELECT *, {made} AS made FROM ({_view(ds)})")
    row = values(ds, "made")[0][0]
    assert row["lowest" if expected is None else "value"] == (expected or 7)


def _view(ds) -> str:
    ((sql,),) = ds.sql("SELECT sql FROM duckdb_views() WHERE view_name = 'points'").fetchall()
    return sql.partition(" AS ")[2].rstrip(";")


def test_the_table_is_calculated_once_and_stored(ds, monkeypatch):
    first = vz.attributes("points.squawk", ds)
    monkeypatch.setattr(points, "_calculate", None)
    assert vz.attributes("points.squawk", ds).arrow.equals(first.arrow)
    monkeypatch.setattr(points, "VERSION", points.VERSION + 1)
    with pytest.raises(TypeError):  # another version calculates again, and here it cannot
        vz.attributes("points.squawk", ds)


@pytest.mark.parametrize(
    ("conditions", "expected"),
    [
        ({"points.squawk": "value = '7000' AND share > 50"}, [3]),
        ({"points.squawk": "value = '7000'"}, [1, 3]),
        ({"points.squawk": "value = '7000'", "points.sector": "value = 7"}, [1]),
        ({"points.squawk": None}, [2]),  # without any row
        ({"points.alert": "value AND share BETWEEN 5 AND 15"}, [1]),
        ({"points.odd . name": "value = 'y'"}, [1]),
        # Each column of the tables without quotes: none is a reserved word.
        ({"points.squawk": "flight_id > 0 AND value IS NOT NULL AND share >= 0"}, [1, 3]),
        ({"points.height": "flight_id > 0 AND lowest < 2 AND highest > 97 AND first > last"}, [1]),
        ({"points.seen": "lowest < highest AND first > '2020-01-01'::TIMESTAMPTZ AND last IS NOT NULL"}, [1]),
    ],
)
def test_a_scope_filters_by_them(ds, tmp_path, conditions, expected):
    ids = [id for (id,) in ds.sql("SELECT flight_id FROM flights ORDER BY flight_id").fetchall()]
    scope = vz.Scope(attributes=conditions)
    plugin = vz.Plugin(id="mine", api=1, title="Mine")

    @plugin.analysis(id="which", title="Which flights")
    def which(ctx: vz.Context) -> vz.Result:
        return vz.Result(tables=[ctx.table("flights", "SELECT flight_id FROM scoped_flights ORDER BY 1")])

    found = vz.run(which, ds, scope=scope).tables[0].arrow.column("flight_id").to_pylist()
    assert [ids.index(id) + 1 for id in found] == expected
    vz.export(ds, tmp_path / "out", scope=scope)
    assert pq.read_metadata(tmp_path / "out" / "flights.parquet").num_rows == len(expected)


def test_an_analysis_asks_for_them(ds):
    plugin = vz.Plugin(id="mine", api=1, title="Mine")

    @plugin.analysis(id="most", title="The squawk of most of the flight")
    def most(ctx: vz.Context) -> vz.Result:
        ctx.attributes("points.squawk")
        return vz.Result(
            tables=[ctx.table("most", "SELECT value FROM points_squawk WHERE share > 50 ORDER BY 1")]
        )

    assert vz.run(most, ds).tables[0].arrow.column("value").to_pylist() == ["1000", "7000"]


def test_the_command_line(ds, tmp_path, capsys):
    assert main(["attributes", "points.squawk", str(ds.path), "--out", str(tmp_path / "table")]) == 0
    assert "Squawk" in capsys.readouterr().out
    assert any(file.suffix == ".csv" for file in (tmp_path / "table").iterdir())
    filtered = ["--attributes", "points.squawk", "value = '7000' AND share > 50"]
    assert main(["run", "density.map", str(ds.path), *filtered]) == 0
    assert main(["attributes", "points.squawl", str(ds.path)]) != 0
    assert 'did you mean "squawk"' in capsys.readouterr().err
