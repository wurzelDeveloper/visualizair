"""Layers, colours, charts, and results on the disk, in a notebook and in the page."""

import json
import math
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import track

import visualizair as vz
from visualizair.exports.terms import Terms
from visualizair.plugins import PluginError, Result, results_folder, servers_folder
from visualizair.plugins.export import export
from visualizair.plugins.tables import table_of

LAYERS = vz.layers


@pytest.fixture
def cells():
    with duckdb.connect() as con:
        for macro in vz.hexagons.MACROS:
            con.execute(macro)
        rows = con.sql("""
            SELECT hex_cell(8 + range / 10, 50, 12) AS cell, range::DOUBLE AS minutes, 'k' || range % 12 AS kind,
                range % 2 = 0 AS even, range + 1000 AS flight_id, [[8, 50], [9, 50], [9, 51]] AS ring,
                8 + range / 10 AS longitude, 50.0::DOUBLE AS latitude
            FROM range(200)""")
        return table_of("cells", rows)


def spec(*layers):
    result = Result(layers=list(layers))
    result.prepare()
    return result._layer_specs[0]


# --- Layers -----------------------------------------------------------------------------------------------------


def test_the_specification_of_every_layer(cells):
    fill = {"by": "minutes", "scale": "density", "type": None, "domain": [2.0, 197.0], "values": None}
    fill["domain"] = spec(LAYERS.Hexagons(cells, fill="minutes"))["fill"]["domain"]  # tested below
    common = {"title": "cells", "table": "cells", "opacity": None, "visible": True}
    visible = ["minutes", "kind", "even", "flight_id", "longitude", "latitude"]
    assert spec(LAYERS.Hexagons(cells, fill="minutes")) == {
        **common,
        **{
            "kind": "hexagons",
            "id": "cells-hexagons",
            "tooltip": visible,
            "cell": "cell",
            "level": 12,
            "fill": fill,
        },
    }
    points = LAYERS.Points(
        cells, radius="minutes", label="kind", tooltip=["kind"], title="Places", opacity=0.5
    )
    assert spec(points) == {
        **{"kind": "points", "id": "cells-points", "title": "Places", "table": "cells", "tooltip": ["kind"]},
        **{
            "opacity": 0.5,
            "visible": True,
            "longitude": "longitude",
            "latitude": "latitude",
            "label": "kind",
        },
        **{"radius": {"by": "minutes", "max": 199.0, "range": [4, 30]}, "fill": {"color": "blue"}},
    }
    line = LAYERS.Lines(
        cells, start=("longitude", "latitude"), end=("latitude", "longitude"), color="#F00", width=1
    )
    assert spec(line) == {
        **common,
        **{
            "kind": "lines",
            "id": "cells-lines",
            "tooltip": visible,
            "width": 1,
            "color": {"color": "#ff0000"},
        },
        **{"start": ["longitude", "latitude"], "end": ["latitude", "longitude"]},
    }
    polygons = spec(LAYERS.Polygons(cells, fill="orange", line="red", visible=False))
    assert (polygons["ring"], polygons["line"], polygons["visible"]) == ("ring", "#ff0000", False)
    flights = spec(LAYERS.Flights(cells, color="minutes"))
    assert (flights["kind"], flights["flight"], flights["color"]) == ("flights", "flight_id", fill)
    custom = spec(LAYERS.Custom("rings", cells, width=3, colors=["a"], title="Mine"))
    assert (custom["kind"], custom["layer"], custom["options"]) == (
        "custom",
        "rings",
        {"width": 3, "colors": ["a"]},
    )


def test_ids_of_layers_differ_and_stay(cells):
    result = Result(layers=[LAYERS.Points(cells), LAYERS.Points(cells), LAYERS.Custom("points", cells)])
    result.prepare()
    assert [entry["id"] for entry in result._layer_specs] == [
        "cells-points",
        "cells-points-2",
        "cells-points-3",
    ]


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (
            lambda t: LAYERS.Hexagons(t, fill="minuts"),
            'neither a column of the table "cells" nor a colour, did you mean "minutes"',
        ),
        (lambda t: LAYERS.Hexagons(t, "cel", fill="minutes"), 'no column "cel", did you mean "cell"'),
        (lambda t: LAYERS.Hexagons(t, "minutes", fill="minutes"), "must hold cells of hex_cell"),
        (lambda t: LAYERS.Points(t, latitude="kind"), "must hold numbers"),
        (lambda t: LAYERS.Points(t, radius=-1), "radius must be a number of pixels"),
        (lambda t: LAYERS.Points(t, radius="kind"), "must hold numbers"),
        (lambda t: LAYERS.Points(t, label="labl"), 'no column "labl"'),
        (lambda t: LAYERS.Points(t, tooltip="kind"), "tooltip must be a list"),
        (lambda t: LAYERS.Points(t, tooltip=["knd"]), 'did you mean "kind"'),
        (lambda t: LAYERS.Points(t, opacity=50), "from 0 to 1"),
        (lambda t: LAYERS.Points(t, fill=5), "A colour must be"),
        (lambda t: LAYERS.Points(t, fill="ring"), "holds lists, which have no colour"),
        (lambda t: LAYERS.Points(t, fill="#12"), "not a colour"),
        (lambda t: LAYERS.Points(t, fill=LAYERS.Color("minuts")), 'did you mean "minutes"'),
        (
            lambda t: LAYERS.Lines(t, start="longitude", end=("longitude", "latitude")),
            "start must be two columns",
        ),
        (lambda t: LAYERS.Polygons(t, ring="minutes"), r"must hold a list of \[longitude, latitude\]"),
        (lambda t: LAYERS.Polygons(t, line="blu"), 'did you mean "blue"'),
        (lambda t: LAYERS.Flights(t, "kind", color="minutes"), "must hold flight ids"),
        (lambda t: LAYERS.Custom(None, t), "name of the layer in web/index.js"),
        (lambda t: LAYERS.Points(t.arrow), "made by ctx.table"),
        (lambda t: LAYERS.Color("a", domain=(5, 1)), "smaller one first"),
        (lambda t: LAYERS.Color("a", domain=(0, math.inf)), "two numbers"),
        (lambda t: LAYERS.Color("a", type="log", domain=(0, 1)), "above 0"),
        (lambda t: LAYERS.Color("a", type="sqrt"), '"linear" or "log"'),
    ],
)
def test_mistakes_in_layers_are_found_where_they_are_made(cells, make, message):
    with pytest.raises(PluginError, match=message):
        make(cells)


def test_mistakes_that_only_the_data_show(cells):
    two = pa.table({"cell": [12 << 41, 13 << 41], "n": [1, 2]})
    for data, message in (
        (two, "several levels"),
        (pa.table({"cell": [5], "n": [1]}), "does not hold cells"),
    ):
        with pytest.raises(PluginError, match=message):
            spec(LAYERS.Hexagons(table_of("t", data), fill="n"))
    for type_ in (None, "log"):
        with pytest.raises(PluginError, match='no colour scale "densty", did you mean "density"'):
            spec(LAYERS.Points(cells, fill=LAYERS.Color("minutes", scale="densty", type=type_)))


def placed(**column):
    ((name, values),) = column.items()
    nowhere = [0.0] * len(values)
    return table_of("t", pa.table({"longitude": nowhere, "latitude": nowhere, name: values}))


def domain_of(values, **color):
    table = placed(v=values)
    return spec(LAYERS.Points(table, fill=LAYERS.Color("v", **color)))["fill"]["domain"]


def test_the_range_of_colours():
    usual = [float(value) for value in range(1, 1001)]
    # A few wrong values do not use up the scale: 1st to 99th percentile.
    assert domain_of([*usual, 1e12], scale="number") == [0.0, 1000.0]
    low, high = domain_of(usual, scale="density")  # logarithmic
    assert (low, high) == (pytest.approx(10.99), pytest.approx(990.01))
    # Zeros have no place on a log scale and do not move its beginning.
    odd = [*usual, *[0.0] * 5000, math.nan, math.inf, None]
    assert domain_of(odd, scale="density") == [low, high]
    assert domain_of([*odd, -3.0], scale="density", type="log") == [low, high]
    assert domain_of(usual, scale="density", type="linear")[0] == 0.0
    assert domain_of(usual, scale="viridis", type="log") == [low, high]
    assert domain_of(usual, domain=(5, 10)) == [5.0, 10.0]
    for nothing in ([], [None], [math.nan], [0.0]):
        low, high = domain_of(pa.array(nothing, pa.float64()), scale="density")
        assert 0 < low < high
    for same in ([7.0], [7.0, 7.0]):
        for scale in ("density", "number"):
            low, high = domain_of(same, scale=scale)
            assert low < high


def test_a_log_scale_is_not_chosen_for_values_below_zero():
    """All of them would get the colour of the smallest value above zero."""
    climbs = placed(rate=[-900.0, -20.0, 0.0, 30.0, 1200.0])
    fill = spec(LAYERS.Points(climbs, fill="rate"))["fill"]
    assert fill["type"] == "linear" and fill["domain"][0] < -800 and fill["domain"][1] > 1000
    asked = spec(LAYERS.Points(climbs, fill=LAYERS.Color("rate", type="log")))["fill"]
    assert asked["type"] == "log" and asked["domain"][0] > 0
    assert spec(LAYERS.Points(placed(n=[0, 1, 5]), fill="n"))["fill"]["type"] is None


def test_times_whole_numbers_and_decimals_have_a_range():
    with duckdb.connect() as con:
        con.execute("SET TimeZone = 'UTC'")
        table = table_of(
            "t",
            con.sql("""
            SELECT 0 AS longitude, 0 AS latitude, TIMESTAMPTZ '2026-05-01 00:00+00' + INTERVAL 1 HOUR * range AS moment,
                range AS whole, (range / 2)::DECIMAL(10, 1) AS half FROM range(25)"""),
        )
    low, high = spec(LAYERS.Points(table, fill=LAYERS.Color("moment", scale="time")))["fill"]["domain"]
    assert 1777593600 <= low < high <= 1777593600 + 24 * 3600
    assert spec(LAYERS.Points(table, fill="whole"))["fill"]["domain"] == pytest.approx([1.23, 23.77])
    assert spec(LAYERS.Points(table, fill="half", radius="half"))["radius"]["max"] == 12.0


def test_texts_get_colours_by_how_often_they_occur():
    kinds = [f"k{number}" for number in range(12) for _ in range(number + 1)] + [None] * 50
    table = placed(kind=kinds)
    fill = spec(LAYERS.Points(table, fill="kind"))["fill"]
    values = ["k11", "k10", "k9", "k8", "k7"]
    assert fill == {"by": "kind", "scale": None, "type": None, "domain": None, "values": values}
    yes = placed(yes=[True, False, True])
    assert spec(LAYERS.Points(yes, fill="yes"))["fill"]["values"] == ["true", "false"]


# --- Charts -----------------------------------------------------------------------------------------------------


def bar(name):
    return {
        "data": {"name": name},
        "mark": "bar",
        "encoding": {"x": {"field": "minutes", "type": "quantitative"}},
    }


def test_charts_name_tables_that_exist(cells):
    result = Result(tables=[cells], charts=[bar("cells"), vz.Chart(bar("cells"), "Mine")])
    assert [chart.title for chart in result.charts] == ["", "Mine"]
    with pytest.raises(PluginError, match='uses the table "cels", .* did you mean "cells"'):
        Result(tables=[cells], charts=[bar("cels")])
    nested = {"vconcat": [bar("cells"), {"layer": [bar("no")]}]}
    lookup = {**bar("cells"), "transform": [{"lookup": "a", "from": {"data": {"name": "no"}, "key": "a"}}]}
    for wrong in (nested, lookup):
        with pytest.raises(PluginError, match='uses the table "no"'):
            Result(tables=[cells], charts=[wrong])
    own = [
        {**bar("x"), "datasets": {"x": [{"minutes": 1, "data": {"name": "no table"}}]}},
        {"data": {"values": [{"data": {"name": "no table"}}]}, "mark": "bar"},
        {
            "layer": [
                {"data": {"sequence": {"start": 0, "stop": 5}, "name": "steps"}, "mark": "bar"},
                bar("steps"),
            ]
        },
    ]
    assert len(Result(charts=own).charts) == 3


def points(**encoding):
    return {"data": {"name": "cells"}, "mark": "point", "encoding": encoding}


MINUTES = {"field": "minutes", "type": "quantitative"}


@pytest.mark.parametrize(
    ("chart", "message"),
    [
        (points(x=MINUTES, y={"field": "minuts"}), 'column "minuts", which the table "cells" .* "minutes"'),
        (points(x=MINUTES, tooltip=[MINUTES, {"field": "Kind"}]), 'did you mean "kind"'),
        (points(color={"condition": {"test": "1", "field": "no"}, "value": "red"}), 'column "no"'),
        ({"vconcat": [points(x=MINUTES), points(x={"field": "no"})]}, 'column "no"'),
        # What the charts in a layer get from the one around them.
        (
            {
                **points(x=MINUTES),
                "mark": None,
                "layer": [{"mark": "bar", "encoding": {"y": {"field": "no"}}}],
            },
            '"no"',
        ),
        ({**bar("cells"), "mark": "barr"}, 'mark "barr", which Vega-Lite does not know.* "bar"'),
        ({**bar("cells"), "mark": {"type": "dots"}}, 'mark "dots"'),
    ],
)
def test_a_chart_that_would_stay_empty_is_a_mistake(cells, chart, message):
    with pytest.raises(PluginError, match=message):
        Result(tables=[cells], charts=[chart])


@pytest.mark.parametrize(
    "chart",
    [
        {**points(x={"field": "half"}), "transform": [{"calculate": "datum.minutes / 2", "as": "half"}]},
        {
            **points(x={"field": "n"}, y={"field": "kind"}),
            "transform": [{"aggregate": [{"op": "count", "as": "n"}], "groupby": ["kind"]}],
        },
        {**points(x={"field": "k0"}), "transform": [{"pivot": "kind", "value": "minutes"}]},
        {**points(x={"field": {"repeat": "column"}}), "repeat": {"column": ["minutes"]}},
        points(y={"aggregate": "count"}, x={"field": "ring[0]"}),
        {"data": {"values": [{"a": 1}]}, "mark": "bar", "encoding": {"x": {"field": "a"}}},
    ],
)
def test_what_a_chart_makes_itself_is_no_mistake(cells, chart):
    assert len(Result(tables=[cells], charts=[chart]).charts) == 1


def test_a_column_with_a_dot_in_a_chart():
    """Vega-Lite reads "share.pct" as the part "pct" of "share", and shows empty axes."""
    table = table_of("t", pa.table({"share.pct": [1.0]}))
    chart = {"data": {"name": "t"}, "mark": "bar", "encoding": {"x": {"field": "share.pct"}}}
    with pytest.raises(PluginError, match=r'Rename the column, or write "share\\\\\.pct"'):
        Result(tables=[table], charts=[chart])
    chart["encoding"]["x"]["field"] = r"share\.pct"
    assert Result(tables=[table], charts=[chart]).charts


def test_what_is_added_to_a_result_later_is_checked_too(cells, tmp_path):
    result = Result()
    result.charts.append(bar("cells"))
    with pytest.raises(PluginError, match='the table "cells", which the result does not have'):
        result.save(tmp_path / "r")
    result.layers.append(LAYERS.Hexagons(cells, fill="minutes"))
    assert [table["name"] for table in result.save(tmp_path / "r")["tables"]] == ["cells"]


@pytest.mark.parametrize(
    ("chart", "message"),
    [
        ({"data": [], "layout": {}}, "not a Vega-Lite chart"),
        (
            {"$schema": "https://vega.github.io/schema/vega/v6.json", "marks": [], "layer": []},
            "not a Vega-Lite",
        ),
        ({"data": {"url": "https://example.org/a.csv"}, "mark": "bar"}, "does not allow"),
        ("chart.png", "must be a Vega-Lite chart"),
        ({"mark": "bar", "x": object()}, "cannot be stored"),
    ],
)
def test_what_is_no_chart_is_refused(chart, message):
    with pytest.raises(PluginError, match=message):
        Result(charts=[chart])


def test_charts_are_strict_json():
    np = pytest.importorskip("numpy")
    values = [{"a": math.nan, "b": np.float32(1.5), "c": np.int64(3), "d": 2**60, "e": float("inf")}]
    chart = vz.Chart({"mark": "bar", "data": {"values": values}, "width": np.arange(2)})
    text = json.dumps(chart.answer(), allow_nan=False)
    assert json.loads(text)["spec"]["data"]["values"] == [
        {"a": None, "b": 1.5, "c": 3, "d": str(2**60), "e": None}
    ]


def test_a_figure_of_matplotlib_becomes_a_sharp_picture():
    pytest.importorskip("matplotlib").use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(figsize=(4, 3), dpi=100)
    axes.plot([1, 2], [3, 4])
    with pytest.raises(PluginError, match="axes.figure"):
        vz.Chart(axes)
    chart = vz.Chart(figure, "Line")
    assert chart.answer() == {"kind": "image", "title": "Line"}
    assert chart.image.startswith(b"\x89PNG")
    width = int.from_bytes(chart.image[16:20], "big")
    assert 600 < width <= 850  # twice 400, without the empty border
    assert plt.get_fignums() == []


def test_charts_of_altair(cells):
    alt = pytest.importorskip("altair")
    named = alt.Chart(alt.NamedData("cells")).mark_bar().encode(x="minutes:Q")
    assert Result(tables=[cells], charts=[named]).charts[0].spec["data"] == {"name": "cells"}
    own = alt.Chart(pa.table({"a": [1, 2]})).mark_bar().encode(x="a:Q")
    assert len(Result(charts=[own]).charts[0].spec["datasets"]) == 1


# --- Saving -----------------------------------------------------------------------------------------------------


@pytest.fixture
def result(cells):
    pairs = table_of(
        "pairs", pa.table({"kind": ["k1", "k1"], "flight_id": [1000, 1001], "when": [1.5e9, math.nan]})
    )
    pairs.describe("Pairs", when=vz.Column("When", kind="time"))
    cells.describe(minutes=vz.Column("Time", "min", 1)).flights_from(pairs, on="kind")
    return Result(
        tables=[cells],
        layers=[
            LAYERS.Hexagons(cells, fill=LAYERS.Color("minutes", scale="viridis", type="log"), opacity=0.4),
            LAYERS.Points(cells, radius="minutes", radius_range=(2, 9), fill="kind", tooltip=[]),
            LAYERS.Lines(cells, start=("longitude", "latitude"), end=("longitude", "latitude")),
            LAYERS.Polygons(cells, line="ink"),
            LAYERS.Flights(cells, color="orange"),
            LAYERS.Custom("rings", cells, visible=False, width=2),
        ],
        charts=[vz.Chart(bar("cells"), "Bars")],
        facts={"Flights": 12, "Share": 0.5, "Lost": math.nan, "Ok": True, "Large": 2**60, "Name": "x"},
        notes=["Ä <b>"],
        hide_tracks=True,
    )


def test_a_result_on_the_disk(result, tmp_path):
    folder = tmp_path / "results" / "abc"
    meta = {"id": "abc", "dataset": "day", "datasetVersion": "7"}
    result.origin = {"analysis": "test.it", "title": "It", "path": "/secret/day"}
    info = result.save(folder, meta)
    text = (folder / "result.json").read_text("utf-8")
    assert json.loads(text, parse_constant=pytest.fail) == info
    assert "secret" not in text
    assert (
        info.items()
        >= {**meta, "analysis": "test.it", "title": "It", "hideTracks": True, "notes": ["Ä <b>"]}.items()
    )
    assert info["facts"] == [
        {"label": "Flights", "value": 12},
        {"label": "Share", "value": 0.5},
        {"label": "Lost", "value": "unknown"},
        {"label": "Ok", "value": "yes"},
        {"label": "Large", "value": str(2**60)},
        {"label": "Name", "value": "x"},
    ]
    names = ["cells.arrow", "cells.parquet", "pairs.arrow", "pairs.parquet", "result.json"]
    assert sorted(os.listdir(folder)) == names
    assert os.listdir(folder.parent) == ["abc"]  # nothing unfinished stays
    if os.name == "posix":
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    # The page gets the centres of the hexagons, the export does not.
    with pa.ipc.open_stream(folder / "cells.arrow") as stream:
        sent = stream.read_all()
    assert sent["cell_latitude"][0].as_py() == pytest.approx(50, abs=0.1)
    assert sent["cell_longitude"][20].as_py() == pytest.approx(10, abs=0.1)
    assert "cell_longitude" not in pq.read_schema(folder / "cells.parquet").names

    again = Result.load(folder)
    assert again.save(tmp_path / "copy") == info
    assert str(again) == str(result)


def test_saving_replaces_a_result_and_leaves_nothing_after_an_error(result, tmp_path, monkeypatch):
    result.save(tmp_path / "r")
    result.facts = {"new": 1}
    result.save(tmp_path / "r")
    assert Result.load(tmp_path / "r").facts == {"new": 1}
    result.facts = {"bad": object()}
    with pytest.raises(TypeError):
        result.save(tmp_path / "r")
    assert os.listdir(tmp_path) == ["r"] and Result.load(tmp_path / "r").facts == {"new": 1}


def test_an_empty_result(tmp_path):
    info = Result().save(tmp_path / "r")
    assert info["tables"] == info["layers"] == info["charts"] == info["facts"] == []
    assert str(Result()) and Result()._repr_html_()


def test_export_for_other_programs(result, tmp_path):
    result.charts.append(vz.Chart._of_image(b"\x89PNG", "Picture"))
    terms = Terms(True, ({"name": "adsb.example", "licence": {"name": "ODbL-1.0"}},), ("May be passed on.",))
    files = export(result, tmp_path / "out", terms)
    names = "cells.csv cells.parquet pairs.csv pairs.parquet chart-1.vl.json chart-2.png about.json"
    assert [file.name for file in files] == names.split()
    chart = json.loads(files[4].read_text())
    assert len(chart["datasets"]["cells"]) == 200
    about = json.loads(files[-1].read_text())
    assert about["facts"]["Flights"] == 12
    assert about["sources"] == list(terms.sources) and about["terms"] == ["May be passed on."]
    with pytest.raises(ValueError, match="not empty.*--overwrite"):
        export(result, tmp_path / "out", terms)
    (tmp_path / "out" / "mine.txt").write_text("stays")
    export(result, tmp_path / "out", terms, overwrite=True)
    assert (tmp_path / "out" / "mine.txt").exists()


# --- Notebook ---------------------------------------------------------------------------------------------------


def test_a_notebook_shows_it_without_running_anything_from_the_data():
    evil = "<script>alert(1)</script>"
    table = table_of("t", pa.table({evil: [evil, None], "x": [1234.5, math.nan]}))
    result = Result(tables=[table], facts={evil: evil}, notes=[evil], charts=[vz.Chart._of_image(b"x", evil)])
    result.origin = {"title": evil}
    html = result._repr_html_()
    assert "<script" not in html and html.count("&lt;script&gt;") == 7 + 1
    assert "1,234.5" in html and "data:image/png;base64," in html


def test_the_text_of_a_result(result):
    text = str(result)
    assert "Flights  12" in text and "Time [min]" in text and "cells (200 rows)" in text
    assert "2017-07-14 02:40:00" in text  # the column that describe() made a time
    assert "Also: 6 layers of the map, 1 chart" in text and "Note: Ä <b>" in text
    assert "cell  " not in text.split("cells (200 rows)")[1].splitlines()[1]  # hidden


class Server(BaseHTTPRequestHandler):
    asked: list = []
    answer = (204, b"")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.asked.append((self.path, self.headers["authorization"], body))
        self.send_response(self.answer[0])
        self.end_headers()
        self.wfile.write(self.answer[1])

    def log_message(self, *_): ...


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(Server, "asked", [])
    monkeypatch.setattr(Server, "answer", (204, b""))
    server = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    servers_folder().mkdir(parents=True, exist_ok=True)
    file = servers_folder() / f"{server.server_port}.json"
    address = f"http://127.0.0.1:{server.server_port}"
    file.write_text(json.dumps({"address": address, "token": "secret", "pid": 1}))
    yield server
    server.shutdown()
    server.server_close()
    for file in servers_folder().glob("*"):
        file.unlink()


def test_show_hands_the_result_to_the_page(load, server, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")  # must not be used
    # A server that was killed left this, and it looks newer.
    dead = servers_folder() / "1.json"
    dead.write_text(json.dumps({"address": "http://127.0.0.1:1", "token": "x", "pid": 2}))
    os.utime(dead, (2e9, 2e9))
    (servers_folder() / "2.json").write_text("{half")
    ds = load(track())
    plugin = vz.Plugin(id="mine", api=1)

    @plugin.analysis(id="it")
    def it(ctx):
        return Result(tables=[ctx.table("t", "SELECT flight_id FROM scoped_flights")])

    vz.run(it, ds).show()
    ((path, token, body),) = Server.asked
    id = path.split("/")[3]
    assert path == f"/api/results/{id}/show" and token == "Bearer secret"
    assert body == {"dataset": str(ds.path)}
    stored = Result.load(results_folder() / id)
    assert stored.origin["id"] == id and stored.origin["analysis"] == "mine.it"

    monkeypatch.setattr(Server, "answer", (404, b'{"detail": "This dataset is not shown here."}'))
    with pytest.raises(PluginError, match="This dataset is not shown here"):
        vz.run(it, ds).show()


def test_show_says_what_is_missing(load):
    with pytest.raises(PluginError, match="result of vz.run"):
        Result().show()
    result = Result()
    result.origin = {"path": "/x"}
    with pytest.raises(PluginError, match="visualizair serve"):
        result.show()


def test_times_before_1970_and_numbers_that_are_no_time():
    seen = table_of("t", pa.table({"seen": [-1, 0, 10**15]})).describe(seen=vz.Column("Seen", kind="time"))
    result = vz.Result([seen])
    text = str(result)
    assert "1969-12-31 23:59:59" in text and "1970-01-01 00:00:00" in text and "1,000,000,000,000,000" in text


def test_a_folder_that_somebody_has_only_looked_at_is_empty(result, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / ".DS_Store").touch()
    assert export(result, tmp_path / "out", Terms(None, (), ()))
