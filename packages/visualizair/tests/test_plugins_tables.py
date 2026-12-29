"""What tables of a result may hold, and what the page gets of it."""

import datetime as dt
import math

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import visualizair as vz
from visualizair.plugins import PluginError
from visualizair.plugins import page as page_module
from visualizair.plugins.page import page_table, write_arrow
from visualizair.plugins.tables import table_of, write_csv


@pytest.fixture
def con():
    with duckdb.connect() as con:
        con.execute("SET TimeZone = 'UTC'")
        yield con


def sent(table, tmp_path, cells=()):
    """What arrives in the page: the schema, and the only batch."""
    write_arrow(page_table(table, cells).arrow, tmp_path / "t.arrow")
    with pa.ipc.open_stream(tmp_path / "t.arrow") as stream:
        batches = list(stream)
    assert len(batches) == 1
    return batches[0]


def test_every_type_of_duckdb_arrives_as_the_page_reads_it(con, tmp_path):
    table = table_of(
        "all",
        con.sql("""
        SELECT 1::TINYINT AS small, 2::BIGINT AS big, 3::UBIGINT AS ubig, 4::HUGEINT AS huge, sum(5::BIGINT) AS total,
            1.25::DECIMAL(10, 2) AS money, 1.5::FLOAT AS f32, 2.5 ::DOUBLE AS f64, 'text' AS words, true AS yes,
            'b'::ENUM ('a', 'b') AS choice, uuid() AS id, '{"a": 1}'::JSON AS json, NULL AS nothing,
            TIMESTAMP '2026-05-01 10:00' AS local, TIMESTAMPTZ '2026-05-01 12:00+02' AS zoned,
            TIMESTAMP_NS '2026-05-01 10:00' AS nano, TIMESTAMP_S '2026-05-01 10:00' AS second, DATE '2026-05-01' AS day,
            [[8.5, 50], [9, 51]] AS ring, [1, 2]::BIGINT[] AS numbers, ['a', 'b'] AS names,
            [1.0, 2.0]::DOUBLE[2] AS pair"""),
    )
    batch = sent(table, tmp_path)
    row = batch.to_pylist()[0]
    ten = dt.datetime(2026, 5, 1, 10, tzinfo=dt.UTC).timestamp()
    assert row | {"id": 0} == {
        **{
            "small": 1.0,
            "big": 2.0,
            "ubig": 3.0,
            "huge": 4.0,
            "total": 5.0,
            "money": 1.25,
            "f32": 1.5,
            "f64": 2.5,
        },
        **{"words": "text", "yes": True, "choice": "b", "id": 0, "json": '{"a": 1}', "nothing": None},
        **{"local": ten, "zoned": ten, "nano": ten, "second": ten, "day": ten - 36_000},
        **{
            "ring": [[8.5, 50.0], [9.0, 51.0]],
            "numbers": [1.0, 2.0],
            "names": ["a", "b"],
            "pair": [1.0, 2.0],
        },
    }
    simple = {pa.float64(), pa.string(), pa.bool_(), pa.dictionary(pa.int32(), pa.string())}
    lists = {pa.list_(pa.float64()), pa.list_(pa.list_(pa.float64())), pa.list_(pa.string())}
    assert set(batch.schema.types) <= simple | lists
    kinds = {column["name"]: column["kind"] for column in page_table(table).info["columns"]}
    assert {name for name, kind in kinds.items() if kind == "time"} == {
        "local",
        "zoned",
        "nano",
        "second",
        "day",
    }
    assert kinds["yes"] == "boolean" and kinds["ring"] == "list" and kinds["total"] == "number"
    # In Python and exports, whole numbers stay whole.
    assert table.arrow.schema.field("total").type == pa.int64()


@pytest.mark.parametrize(
    ("expression", "advice"),
    [
        ("{'a': 1}", "column of each part"),
        ("MAP {'a': 1}", "column of each part"),
        ("[{'lon': 1, 'lat': 2}]", r"\[longitude, latitude\]"),
        ("INTERVAL 5 MINUTE", r"epoch\(column\)"),
        ("TIME '10:00'", r"CAST\(column AS VARCHAR\)"),
        ("'x'::BLOB", r"CAST\(column AS VARCHAR\)"),
    ],
)
def test_types_that_cannot_be_shown_are_refused_with_advice(con, expression, advice):
    with pytest.raises(PluginError, match=f'Table "t": the column "odd".*{advice}'):
        table_of("t", con.sql(f"SELECT 1 AS good, {expression} AS odd"))


def test_missing_and_impossible_numbers_are_missing_in_the_page_and_kept_in_exports(tmp_path):
    values = [1.0, math.nan, None, math.inf, -math.inf]
    table = table_of("t", pa.table({"x": values}))
    assert sent(table, tmp_path).column(0).to_pylist() == [1.0, None, None, None, None]
    assert str(table.arrow["x"].to_pylist()) == str(values)


def test_whole_numbers_that_a_float_would_round_are_texts(tmp_path):
    exact = pa.table(
        {
            "exact": [2**53, -(2**53)],
            "large": [2**53 + 1, None],
            "ubig": pa.array([2**64 - 1, 1], pa.uint64()),
        }
    )
    table = table_of("t", exact)
    assert sent(table, tmp_path).to_pylist() == [
        {"exact": 2.0**53, "large": "9007199254740993", "ubig": "18446744073709551615"},
        {"exact": -(2.0**53), "large": None, "ubig": "1"},
    ]
    assert [c["kind"] for c in page_table(table).info["columns"]] == ["number", "text", "text"]
    lowest = table_of("t", pa.table({"x": pa.array([-(2**63)], pa.int64())}))
    assert sent(lowest, tmp_path).column(0).to_pylist() == [str(-(2**63))]


def test_repeated_texts_are_sent_once(tmp_path):
    table = table_of(
        "t", pa.table({"often": ["Frankfurt", "Munich"] * 500, "once": [f"flight {i}" for i in range(1000)]})
    )
    often, once = sent(table, tmp_path).schema.types
    assert often == pa.dictionary(pa.int32(), pa.string()) and once == pa.string()


def test_an_empty_table_keeps_its_columns(con, tmp_path):
    table = table_of("t", con.sql("SELECT 1 AS a, 'x' AS b, now() AS c, [1.0] AS d WHERE false"))
    batch = sent(table, tmp_path)
    assert (batch.num_rows, batch.schema.names) == (0, ["a", "b", "c", "d"])
    assert page_table(table).info["rows"] == 0


def test_several_chunks_become_one_batch(tmp_path):
    parts = [pa.table({"n": [i], "s": [str(i % 2)], "l": [[float(i)]]}) for i in range(50)]
    batch = sent(table_of("t", pa.concat_tables(parts)), tmp_path)
    assert batch.column("n").to_pylist() == [float(i) for i in range(50)]
    assert batch.column("s").to_pylist() == [str(i % 2) for i in range(50)]


def test_thousands_of_columns(tmp_path):
    table = table_of("t", pa.table({f"c{i}": [i] for i in range(3000)}))
    assert sent(table, tmp_path).num_columns == 3000
    assert len(vz.Result(tables=[table])._repr_html_()) < 5000


def test_the_page_gets_a_limited_number_of_rows(monkeypatch, tmp_path):
    monkeypatch.setattr(page_module, "MAX_ROWS", 5)
    table = table_of("t", pa.table({"x": range(8)}))
    page = page_table(table)
    assert (page.arrow.num_rows, page.info["rows"], page.info["truncated"]) == (5, 8, True)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (pa.table([[1], [2]], names=["a", "a"]), 'two columns "a"'),
        (pa.table([[1]], names=[""]), "no name"),
        (pa.table({}), "no columns"),
        ([], "empty list"),
        (5, "not int"),
        ({"a": [1]}, "not dict"),
        (None, "not NoneType"),
    ],
)
def test_wrong_data_is_refused_with_the_name_of_the_table(data, message):
    with pytest.raises(PluginError, match=f'Table "mine": .*{message}'):
        table_of("mine", data)


def test_duplicate_names_from_sql(con):
    with pytest.raises(PluginError, match='two columns "a"'):
        table_of("t", con.sql("SELECT 1 AS a, 2 AS a"))


@pytest.mark.parametrize("name", ["", "../up", "a b", "1st", "x" * 65, None, "ä"])
def test_names_that_make_no_file_are_refused(name):
    with pytest.raises(PluginError, match="name of a table"):
        table_of(name, pa.table({"a": [1]}))


def test_lists_of_dictionaries():
    table = table_of("t", [{"airport": "EDDF", "n": 3}, {"airport": "EDDM", "n": None}])
    assert table.head(5) == [{"airport": "EDDF", "n": 3}, {"airport": "EDDM", "n": None}]


def test_describe(con):
    table = table_of("t", con.sql("SELECT 1.5 AS minutes, 1777680000 AS seen, 'x' AS title"))
    same = table.describe(
        "Cells",
        minutes=vz.Column("Time", unit="min", decimals=1),
        seen=vz.Column("Seen", kind="time"),
        title=vz.Column("Title", hidden=True),
    )
    assert same is table and table.title == "Cells"
    columns = {column["name"]: column for column in page_table(table).info["columns"]}
    assert columns["minutes"] == {
        **{
            "name": "minutes",
            "title": "Time",
            "unit": "min",
            "decimals": 1,
            "hidden": False,
            "event": False,
            "kind": "number",
        }
    }
    assert columns["seen"]["kind"] == "time" and columns["title"]["hidden"]
    with pytest.raises(PluginError, match='did you mean "minutes"'):
        table.describe(minuts=vz.Column("Time"))
    with pytest.raises(PluginError, match="vz.Column"):
        table.describe(minutes="Time")
    with pytest.raises(PluginError, match="cannot be a time"):
        table.describe(title=vz.Column("Title", kind="time"))
    with pytest.raises(PluginError, match="decimals"):
        vz.Column("Time", decimals=-1)


def test_a_table_linked_with_flights():
    airports = table_of("airports", pa.table({"airport": ["EDDF"], "n": [2]}))
    movements = table_of(
        "movements", pa.table({"airport": ["EDDF", "EDDF"], "flight_id": [1, 2], "kind": ["a", "d"]})
    )
    assert airports.flights_from(movements, on="airport") is airports
    assert page_table(airports).info["flights"] == {
        "table": "movements",
        "on": "airport",
        "flight": "flight_id",
    }
    # The result adds the table that nobody listed.
    assert [table.name for table in vz.Result(tables=[airports]).tables] == ["airports", "movements"]
    for wrong, message in (
        ({"on": "airprt"}, 'did you mean "airport"'),
        ({"on": "n"}, 'table "movements" has no column "n"'),
        ({"on": "airport", "flight": "kind"}, "whole numbers"),
    ):
        with pytest.raises(PluginError, match=message):
            airports.flights_from(movements, **wrong)


def test_export_as_csv(con, tmp_path):
    table = table_of(
        "t",
        con.sql(
            """SELECT TIMESTAMPTZ '2026-05-01 12:00+02' AS seen, 'a, "b"' AS text, [[8.5, 50]] AS ring, NULL AS no"""
        ),
    )
    write_csv(table.arrow, tmp_path / "direct.csv")
    pq.write_table(table.arrow, tmp_path / "it's.parquet")
    write_csv(tmp_path / "it's.parquet", tmp_path / "stored.csv")
    text = (tmp_path / "direct.csv").read_text()
    assert text == 'seen,text,ring,no\n2026-05-01 10:00:00+00,"a, ""b""","[[8.5, 50.0]]",\n'
    assert (tmp_path / "stored.csv").read_text() == text


def test_frames_of_pandas_and_polars():
    pd = pytest.importorskip("pandas")
    pl = pytest.importorskip("polars")
    frame = pd.DataFrame(
        {"airport": ["EDDF", "EDDF", "EDDM"], "n": [1, 2, 3], "when": pd.Timestamp("2026-05-01", tz="UTC")}
    )
    assert table_of("t", frame).head(1)[0]["when"] == dt.datetime(2026, 5, 1, tzinfo=dt.UTC)
    assert table_of("t", frame).arrow.column_names == ["airport", "n", "when"]
    grouped = table_of("t", frame.groupby("airport")[["n"]].sum())
    assert grouped.head(5) == [{"airport": "EDDF", "n": 3}, {"airport": "EDDM", "n": 3}]
    assert table_of("t", frame[frame.n > 1]).arrow.column_names == ["airport", "n", "when"]
    for wrong, message in (
        (frame["n"], "Series"),
        (frame.set_axis(["a", "a", "b"], axis=1), 'two columns "a"'),
        (pd.DataFrame({"odd": [1, "x", {}]}), "different types"),
    ):
        with pytest.raises(PluginError, match=message):
            table_of("t", wrong)
    lazy = pl.from_arrow(pa.table({"s": ["x", None], "n": [1, 2]})).lazy()
    assert table_of("t", lazy.collect()).head(2) == [{"s": "x", "n": 1}, {"s": None, "n": 2}]
    with pytest.raises(PluginError, match="collect"):
        table_of("t", lazy)


def test_a_table_named_like_a_device_of_windows():
    with pytest.raises(PluginError, match="Windows allows no file with this name"):
        table_of("Aux", pa.table({"n": [1]}))
