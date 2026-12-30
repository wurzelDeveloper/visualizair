"""Analyses: how they are defined, called, cancelled, and what happens if they go wrong."""

import threading
import time
from typing import Literal

import pyarrow as pa
import pytest
from conftest import T0, track
from pydantic import BaseModel, Field, model_validator

import visualizair as vz
from visualizair.plugins import Cancel, Cancelled, Context, ParameterError, PluginError, execute

#: Runs for minutes if nothing ends it.
ENDLESS = "SELECT count(*) AS n FROM range(1000000) a, range(1000000) b WHERE (a.range * b.range) % 7 = 1"


class Params(BaseModel):
    below_kt: float = Field(180, title="Ground speed below [kt]", gt=0, le=700)
    width_km: Literal[2, 5, 10] = 5
    order: Literal["time", "flights"] = "time"
    rows: int = Field(10, ge=1)
    ground: bool = False
    text: str = Field("", max_length=5)


@pytest.fixture
def plugin():
    return vz.Plugin(id="test", api=1, title="Test")


@pytest.fixture
def ds(load):
    return load(track("aa") + track("bb", 1200, lat=50))


def analysis_of(plugin, function, id="it"):
    plugin.analysis(id=id)(function)
    return plugin.analyses[id]


def echo(plugin):
    def it(ctx: vz.Context, p: Params) -> vz.Result:
        return vz.Result(facts={"given": repr(p.model_dump())})

    return analysis_of(plugin, it)


# --- Definition -------------------------------------------------------------------------------------------------


def test_the_function_stays_a_function_and_gives_the_description(plugin):
    @plugin.analysis(id="cells", title="Cells")
    def cells(ctx: vz.Context) -> vz.Result:
        """Counts cells,
        by size.

        More for programmers.
        """
        return vz.Result()

    assert cells(None).tables == []
    answer = plugin.answer()
    assert answer["analyses"] == [
        {
            "id": "cells",
            "title": "Cells",
            "description": "Counts cells, by size.",
            "parameters": {"type": "object", "properties": {}},
            "labels": False,
        }
    ]
    assert (answer["web"], answer["bundled"]) == (None, False)


def test_the_page_gets_a_schema_with_defaults(plugin):
    properties = echo(plugin).answer()["parameters"]["properties"]
    assert properties["below_kt"] == {
        **{"title": "Ground speed below [kt]", "type": "number"},
        **{"default": 180, "exclusiveMinimum": 0, "maximum": 700},
    }
    assert properties["width_km"]["enum"] == [2, 5, 10]
    assert properties["ground"]["type"] == "boolean"


def test_mistakes_in_a_definition_are_found_at_once(plugin):
    class NoDefault(BaseModel):
        limit: float

    class BadDefault(BaseModel):
        limit: float = Field(200, le=100)

    class Listed(BaseModel):
        values: list[int] = [1]

    class Taken(BaseModel):
        scope: str = ""

    def wants(model):
        def it(ctx, p): ...

        it.__annotations__["p"] = model
        return it

    def untyped(ctx, p): ...
    def three(ctx, a, b): ...
    def none(): ...

    for function, message in (
        (wants(NoDefault), r"NoDefault\.limit needs a default"),
        (wants(BadDefault), "defaults of BadDefault do not fit.*limit must be at most 100, not 200"),
        (wants(Listed), r"Listed\.values has a type for which there is no field"),
        (wants(Taken), "name is taken"),
        (wants("Unknown"), "not known.*top level"),
        (wants(int), "which class describes the parameters"),
        (untyped, "which class describes the parameters"),
        (three, "must take the context"),
        (none, "must take the context"),
    ):
        with pytest.raises(PluginError, match=message):
            plugin.analysis(id="x")(function)
    assert plugin.analyses == {}
    with pytest.raises(PluginError, match="above a function"):
        plugin.analysis(id="x")(5)
    for wrong in ("", "Slow", "a b", "../x", "1a", 5):
        with pytest.raises(PluginError, match="cannot be the id"):
            vz.Plugin(id=wrong, api=1)
    with pytest.raises(PluginError, match="version 2 of the plugin interface.*Update visualizair"):
        vz.Plugin(id="new", api=2)


def test_two_analyses_need_two_ids_but_a_cell_can_run_twice(plugin):
    def define():
        @plugin.analysis(id="cells")
        def cells(ctx): ...

        return cells

    define()
    second = define()
    assert plugin.analyses["cells"].function is second
    with pytest.raises(PluginError, match="two analyses with the id 'cells'"):

        @plugin.analysis(id="cells")
        def others(ctx): ...


def test_a_reader_needs_its_methods(plugin):
    with pytest.raises(PluginError, match="inspect"):

        @plugin.trajectory_reader
        class Half:
            id = "half"


# --- Parameters -------------------------------------------------------------------------------------------------


def test_parameters_from_the_page_and_the_shell(plugin, ds):
    wanted = {"below_kt": 200.0, "width_km": 10, "order": "time", "rows": 3, "ground": True, "text": ""}
    analysis = echo(plugin)
    page = execute(analysis, ds, {"below_kt": 200, "width_km": 10, "rows": 3, "ground": True})
    shell = execute(analysis, ds, {"below_kt": "200", "width_km": "10", "rows": "3", "ground": "true"})
    assert page.facts["given"] == shell.facts["given"] == repr(wanted)
    assert page.origin["params"] == wanted


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"below": 5}, 'no parameter "below", did you mean "below_kt"'),
        ({"below_kt": "fast"}, 'below_kt must be a number, not "fast".'),
        ({"below_kt": 0}, "below_kt must be above 0, not 0."),
        ({"below_kt": 900}, "below_kt must be at most 700, not 900."),
        ({"below_kt": float("nan")}, "below_kt must be a number, not nan."),
        ({"below_kt": None}, "below_kt must be a number, not None."),
        ({"width_km": 3}, "width_km must be one of 2, 5 or 10, not 3."),
        ({"rows": 1.5}, "rows must be a whole number, not 1.5."),
        ({"rows": 0}, "rows must be at least 1, not 0."),
        ({"ground": "maybe"}, 'ground must be true or false, not "maybe".'),
        ({"text": 5}, "text must be a text, not 5."),
        ({"text": "too long"}, 'text can have at most 5 characters, not "too long".'),
        (
            {"rows": 0, "width_km": 3},
            "width_km must be one of 2, 5 or 10, not 3. rows must be at least 1, not 0.",
        ),
    ],
)
def test_wrong_parameters_are_explained(plugin, ds, given, message):
    with pytest.raises(ParameterError) as caught:
        execute(echo(plugin), ds, given)
    assert message in str(caught.value)


def test_a_rule_over_several_parameters(plugin, ds):
    class Band(BaseModel):
        low: float = 0
        high: float = 10

        @model_validator(mode="after")
        def _order(self):
            if self.low >= self.high:
                raise ValueError("low must be below high")
            return self

    def it(ctx, p: Band): ...

    with pytest.raises(ParameterError, match=r"^low must be below high\.$"):
        execute(analysis_of(plugin, it), ds, {"low": 20})


def test_an_analysis_without_parameters_takes_none(plugin, ds):
    analysis = analysis_of(plugin, lambda ctx: vz.Result())
    with pytest.raises(ParameterError, match='has no parameters, but "x" was given'):
        execute(analysis, ds, {"x": 1})


# --- Running ----------------------------------------------------------------------------------------------------


def test_run_with_function_scope_progress_and_parameters(plugin, ds):
    @plugin.analysis(id="count", title="Count")
    def count(ctx: vz.Context, p: Params) -> vz.Result:
        ctx.progress(0.5, "half")
        ctx.progress(7)
        table = ctx.table("rows", "SELECT * FROM scoped_points LIMIT $n", n=p.rows)
        return vz.Result(tables=[table], facts={"Flights": ctx.flights})

    seen = []
    scope = vz.Scope(start=T0, altitude_max_m=5000, where="track_key = 'aa'")
    result = vz.run(count, ds, scope=scope, progress=lambda *a: seen.append(a), rows=3)
    assert seen == [(0.5, "half"), (1.0, "")]
    assert (len(result.table("rows")), result.facts) == (3, {"Flights": 1})
    origin = result.origin
    assert (origin["analysis"], origin["title"], origin["params"]["rows"]) == ("test.count", "Count", 3)
    assert origin["scope"] == {
        **{"start": T0.timestamp(), "end": None, "altitudeMin": None, "altitudeMax": 5000.0, "flights": 1},
        "recurring": None,
        "where": "track_key = 'aa'",
    }
    # Of these filters, one flight passes and has a position in window and band.
    assert origin["flights"] == 1
    assert abs(origin["created"] - time.time()) < 60 and origin["seconds"] > 0
    # The dataset can also be a path.
    assert len(vz.run(count, ds.path).table("rows")) == 10


def test_run_explains_what_is_no_analysis(ds):
    with pytest.raises(PluginError, match="@plugin.analysis"):
        vz.run(lambda ctx: None, ds)
    with pytest.raises(PluginError, match='no analysis "density.mop", did you mean "density.map"'):
        vz.run("density.mop", ds)
    with pytest.raises(vz.ReaderError, match="not a visualizair dataset"):
        vz.run("density.map", ds.path.parent)


@pytest.mark.parametrize(
    ("returned", "message"),
    [
        (lambda ctx: None, "returned nothing"),
        (lambda ctx: ctx.table("t", "SELECT 1 AS a"), "returned a table. Put it into a result"),
        (lambda ctx: pa.table({"a": [1]}), "returned Table, but must return a vz.Result"),
        (lambda ctx: 5, "returned int"),
        (lambda ctx: vz.Result(tables=ctx.table("t", "SELECT 1 AS a")), "tables must be a list"),
        (lambda ctx: vz.Result(tables=[pa.table({"a": [1]})]), "tables holds Table, .* made by ctx.table"),
        (lambda ctx: vz.Result(notes="one"), "notes must be a list"),
        (lambda ctx: vz.Result(facts=["a"]), "facts must be a dictionary"),
        (lambda ctx: vz.Result(facts={"a": [1]}), 'the fact "a" must be a number or a text'),
        (
            lambda ctx: vz.Result(tables=[ctx.table("T", "SELECT 1 AS a"), ctx.table("t", "SELECT 1 AS a")]),
            "two tables with the name",
        ),
    ],
)
def test_a_wrong_return_value_is_explained(plugin, ds, returned, message):
    with pytest.raises(PluginError, match=message):
        execute(analysis_of(plugin, returned), ds)


def test_mistakes_in_sql_name_the_table_and_the_place(ds):
    with Context(ds) as ctx:
        with pytest.raises(PluginError, match='(?s)Table "cells": .*altitude_mm.*altitude_m'):
            ctx.table("cells", "SELECT altitude_mm FROM scoped_points")
        with pytest.raises(PluginError, match='Table "t": parameters such as n are only for SQL'):
            ctx.table("t", pa.table({"a": [1]}), n=1)
        with pytest.raises(PluginError, match="needs a query that has a result"):
            ctx.table("t", "-- nothing yet")
        with pytest.raises(PluginError, match="needs SQL text"):
            ctx.sql(5)
        # An error that shows only while the query runs.
        with pytest.raises(PluginError, match='Table "t": .*abc'):
            ctx.table("t", "SELECT callsign::INTEGER AS a FROM (SELECT 'abc' AS callsign)")


def test_sql_finds_tables_and_frames_by_the_name_of_the_variable(ds):
    with Context(ds) as ctx:
        counted = ctx.table(
            "counted",
            "SELECT track_key, count(*) AS n FROM scoped_points JOIN scoped_flights USING (flight_id) GROUP BY 1",
        )
        mine = pa.table({"track_key": ["aa"], "rules": ["VFR"]})
        found = ctx.sql("SELECT rules, n FROM counted JOIN mine USING (track_key) WHERE n > $query", query=5)
        assert found.fetchall() == [("VFR", 601)]
        assert (counted.name, mine.num_rows) == ("counted", 1)


def test_the_views_of_a_dataset_are_there_too(ds):
    with Context(ds) as ctx:
        for view in ("points", "points_5s", "points_30s", "flights", "coverage", "airports"):
            assert ctx.sql(f"SELECT count(*) FROM {view}").fetchall()[0][0] > 0
        cell, metres = ctx.sql(
            "SELECT hex_level(hex_cell(8.5, 50, 12)), distance_m(50, 8, 51, 8)"
        ).fetchall()[0]
    assert cell == 12 and metres == pytest.approx(111_195, abs=1)


def test_settings_and_style(plugin, ds, nothing_of_the_user, tmp_path):
    from visualizair import style

    file = tmp_path / "style.toml"
    file.write_text('[plugins.test]\nsize = 9\n[palette]\norange = "#123456"\n')
    plugin.settings = {"size": 6, "bubble": "orange"}
    seen = {}

    def it(ctx):
        seen.update(ctx.settings, orange=ctx.style.color("orange"))
        return vz.Result()

    analysis = analysis_of(plugin, it)
    execute(analysis, ds)
    # By name, so that the page can show it in its dark and its light version.
    assert seen["size"] == 6 and seen["bubble"] == "orange" and seen["orange"] != "#123456"
    execute(analysis, ds, style=style.load(file, plugins={"test": plugin.settings}))
    assert seen == {"size": 9, "bubble": "orange", "orange": "#123456"}
    file.write_text('[plugins.test]\nbubble = "#abcdef"\n')
    execute(analysis, ds, style=style.load(file, plugins={"test": plugin.settings}))
    assert seen["bubble"] == "#abcdef"


def test_the_threads_of_the_dataset_come_back(plugin, ds):
    seen = []
    threads = "SELECT current_setting('threads')"

    def it(ctx):
        seen.append(ctx.sql(threads).fetchall()[0][0])
        raise ZeroDivisionError

    ds.sql("SET threads = 7")
    with pytest.raises(ZeroDivisionError):
        execute(analysis_of(plugin, it), ds)
    assert (seen, ds.sql(threads).fetchall()) == ([6], [(7,)])


# --- Cancelling -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fetch", ["fetchall", "to_arrow_table"])
@pytest.mark.parametrize("source", ["ctx", "ctx.dataset"])
def test_a_cancel_ends_a_long_query(plugin, ds, source, fetch):
    def it(ctx):
        place = ctx if source == "ctx" else ctx.dataset
        getattr(place.sql(ENDLESS), fetch)()

    cancel = Cancel()
    threading.Timer(0.3, cancel.cancel).start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        execute(analysis_of(plugin, it), ds, cancel=cancel)
    assert time.monotonic() - began < 3
    assert ds.sql("SELECT 1").fetchall() == [(1,)]  # the dataset can still be used


def test_a_cancel_ends_a_table_too_and_cannot_be_swallowed(plugin, ds):
    reached = []

    def it(ctx):
        try:
            ctx.table("t", ENDLESS)
        except Exception:
            reached.append("the plugin catches everything")
        ctx.progress(0.5)
        reached.append("never")

    cancel = Cancel()
    threading.Timer(0.3, cancel.cancel).start()
    with pytest.raises(Cancelled):
        execute(analysis_of(plugin, it), ds, cancel=cancel)
    assert reached == ["the plugin catches everything"]


def test_a_cancel_between_queries_and_before_the_start(plugin, ds):
    cancel = Cancel()
    reached = []

    def it(ctx):
        cancel.cancel()
        reached.append("one")
        ctx.sql("SELECT 1")
        reached.append("two")

    analysis = analysis_of(plugin, it)
    for _ in range(2):  # the second time it was cancelled before
        with pytest.raises(Cancelled):
            execute(analysis, ds, cancel=cancel)
    assert reached == ["one"]


def test_progress_can_cancel(plugin, ds):
    def it(ctx):
        ctx.progress(0.1, "one")
        raise AssertionError("not reached")

    def stop(fraction, text):
        raise Cancelled

    with pytest.raises(Cancelled):
        execute(analysis_of(plugin, it), ds, progress=stop)
