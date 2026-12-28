"""Attributes of flights: what is checked, when a stored table is used again, and how analyses and filters use them."""

import threading
import time

import pytest
from conftest import track

import visualizair as vz
from visualizair import cli
from visualizair.plugins import (
    Cancel,
    Cancelled,
    ParameterError,
    PluginError,
    cache_folder,
    current,
    load,
    result_key,
)
from visualizair.plugins.check import check_plugin
from visualizair.plugins.flight_attributes import execute_attributes
from visualizair.plugins.page import page_table

HEAD = "import visualizair as vz\nplugin = vz.Plugin(id='{id}', api=1)\n"
#: Counts its calls in a file, because the plugin is a module of its own.
SIZES = """
@plugin.flight_attributes(id="sizes", title="Sizes")
def sizes(ctx):
    ctx.progress(0.5, "measuring")
    with open({calls!r}, "a") as file:
        file.write("x")
    return ctx.table("t", "SELECT flight_id, n_points_raw AS n FROM flights WHERE track_key <> 'cc'")
"""


@pytest.fixture(autouse=True)
def no_plugins_from_other_tests():
    load()
    yield
    load()


@pytest.fixture
def ds(load):
    return load(track("aa", seconds=100) + track("bb", 50, seconds=200, lat=50) + track("cc", 60, lat=47))


@pytest.fixture
def plugins(tmp_path):
    """``plugins(id=code, ...)``: folders with plugins, loaded; and how often ``sizes`` was calculated."""
    calls = tmp_path / "calls"

    def write(**codes):
        for id, code in codes.items():
            file = tmp_path / "plugins" / id / "plugin.py"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(HEAD.format(id=id) + code.replace("{calls!r}", repr(str(calls))))
        loaded = load([tmp_path / "plugins"])
        assert not loaded.problems
        return tmp_path / "plugins"

    write.count = lambda: len(calls.read_text()) if calls.exists() else 0
    return write


def quick(function):
    """The function as attributes of a plugin in a notebook."""
    plugin = vz.Plugin(id="notebook", api=1)
    return plugin.flight_attributes(id="it")(function)


def sql(query):
    return quick(lambda ctx: ctx.table("t", query))


# --- What a function returns ------------------------------------------------------------------------------------


def test_a_function_of_a_notebook(ds):
    @quick
    def callsigns(ctx) -> vz.Table:
        return ctx.table("t", "SELECT 'x' AS a, flight_id FROM flights ORDER BY flight_id DESC").describe(
            a=vz.Column("Letter")
        )

    table = vz.attributes(callsigns, ds)
    ids = table.arrow["flight_id"].to_pylist()
    assert ids == sorted(ids) and len(ids) == 3
    assert table.columns["a"].title == "Letter"
    assert vz.attributes(callsigns, str(ds.path)).arrow.equals(table.arrow)


def test_a_result_with_notes_is_possible_and_the_facts_say_how_many(ds):
    @quick
    def noted(ctx):
        table = ctx.table("t", "SELECT flight_id, 1 AS a FROM flights, range(2)")
        return vz.Result(tables=[table], notes=["Careful."], facts={"Unsure": 3})

    result = execute_attributes(noted.__visualizair_flight_attributes__, ds)
    assert result.facts == {"Rows": 6, "Flights with a row": 3, "Unsure": 3}
    assert result.notes == ["Careful."]
    assert result.origin["analysis"] == "notebook.it"


@pytest.mark.parametrize(
    ("function", "message"),
    [
        (lambda ctx: None, "returned nothing. End it with: return ctx.table"),
        (lambda ctx: 5, "returned int"),
        (lambda ctx: vz.Result(), "must return one table"),
        (
            lambda ctx: vz.Result(
                tables=[ctx.table(name, "SELECT flight_id, 1 AS a FROM flights") for name in "xy"]
            ),
            "must return one table",
        ),
        (lambda ctx: ctx.table("t", "SELECT 1 AS a"), "flight_id"),
        (lambda ctx: ctx.table("t", "SELECT flight_id FROM flights"), "at least one column beside flight_id"),
        (lambda ctx: ctx.table("t", "SELECT 'a' AS flight_id, 1 AS a"), "flight ids"),
        (
            lambda ctx: ctx.table("t", "SELECT 77 AS flight_id, 1 AS a"),
            "1 rows have a flight_id that is not in flights, such as 77",
        ),
        (lambda ctx: ctx.table("t", "SELECT flight_id, [1, 2] AS a FROM flights"), "column a holds lists"),
        (
            lambda ctx: ctx.table(
                "t", f"SELECT flight_id, {', '.join(f'1 AS a{i}' for i in range(61))} FROM flights"
            ),
            "61 columns; at most 60",
        ),
    ],
)
def test_what_nobody_can_filter_by_is_refused(ds, function, message):
    with pytest.raises(PluginError) as caught:
        vz.attributes(quick(function), ds)
    assert message in str(caught.value)


def test_too_many_rows_are_refused(ds, monkeypatch):
    monkeypatch.setattr("visualizair.plugins.flight_attributes.MAX_ROWS", 5)
    with pytest.raises(PluginError, match="6 rows; at most 5 are possible. Give one row per event"):
        vz.attributes(sql("SELECT flight_id, range AS n FROM flights, range(2)"), ds)


def test_no_flight_with_a_row(ds):
    assert len(vz.attributes(sql("SELECT flight_id, 1 AS a FROM flights WHERE false"), ds)) == 0


def test_the_function_sees_everything_and_its_settings(ds, plugins, tmp_path):
    code = """
@plugin.flight_attributes(id="limit")
def limit(ctx):
    assert ctx.flights == 3 and ctx.scope == vz.Scope()
    return ctx.table("t", "SELECT flight_id, $limit AS a FROM scoped_flights", limit=ctx.settings["limit"])
"""
    folder = plugins(mine=code)
    (folder / "mine" / "style.toml").write_text("limit = 7\n")
    load([folder])
    scope = vz.Scope(where="track_key = 'aa'", attributes={"mine.limit": "a = 7"})

    @vz.Plugin(id="other", api=1).analysis(id="it")
    def it(ctx):
        return vz.Result(facts={"flights": ctx.flights, "rows": len(ctx.attributes("mine.limit"))})

    assert vz.run(it, ds, scope=scope).facts == {"flights": 1, "rows": 3}


# --- Stored tables ----------------------------------------------------------------------------------------------


def test_a_table_is_calculated_once(ds, plugins):
    folder = plugins(mine=SIZES)
    first = vz.attributes("mine.sizes", ds)
    seen = []
    again = vz.attributes("mine.sizes", vz.open(ds.path), progress=lambda *a: seen.append(a))
    assert again.arrow.equals(first.arrow) and plugins.count() == 1 and seen == []

    # A comment is a change, too: nobody can say what it means for the result.
    (folder / "mine" / "plugin.py").write_text((folder / "mine" / "plugin.py").read_text() + "# new\n")
    vz.attributes("mine.sizes", ds)
    assert plugins.count() == 2


def test_another_import_into_the_same_folder_calculates_anew(ds, plugins, tmp_path):
    plugins(mine=SIZES)
    assert len(vz.attributes("mine.sizes", ds)) == 2
    file = tmp_path / "input" / "day.synthetic"
    new = vz.import_tracks(file, ds.path, overwrite=True, end="2026-05-01T10:00:45")
    assert len(vz.attributes("mine.sizes", new)) == 1 and plugins.count() == 2


@pytest.mark.parametrize("damage", ["", "{}", None])
def test_a_damaged_table_is_calculated_again(ds, plugins, damage):
    plugins(mine=SIZES)
    store = cache_folder() / "attributes"
    before = set(store.glob("*"))
    expected = vz.attributes("mine.sizes", ds).arrow
    (stored,) = set(store.glob("*")) - before
    if damage is None:
        for file in stored.glob("*"):
            if file.name != "result.json":
                file.unlink()
    else:
        (stored / "result.json").write_text(damage)
    assert vz.attributes("mine.sizes", ds).arrow.equals(expected) and plugins.count() == 2
    assert vz.attributes("mine.sizes", ds).arrow.equals(expected) and plugins.count() == 2


def test_the_store_is_kept_small(ds, plugins, monkeypatch):
    plugins(mine=SIZES)
    vz.attributes("mine.sizes", ds)
    store = cache_folder() / "attributes"
    monkeypatch.setattr("visualizair.plugins.flight_attributes.MAX_BYTES", 1)
    plugins(mine=SIZES + "# 2\n")
    vz.attributes("mine.sizes", ds)
    (last,) = store.iterdir()  # the last one stays even if it is too large alone
    assert plugins.count() == 2


def test_the_key_of_a_result():
    page = {"start": None, "recurring": {"days": [0], "from": 0, "to": 60, "zone": "UTC"}}

    def plugin(id, bundled=False, version="1", attributes=(), analyses=()):
        schema = {"properties": {"a": {"default": 1}}}
        return {
            **{"id": id, "bundled": bundled, "version": version, "attributes": list(attributes)},
            "analyses": [{"id": id, "parameters": schema} for id in analyses],
        }

    one = [{"id": "x"}]
    described = [
        plugin("own", analyses=["it"]),
        plugin("bundled", True, attributes=one, analyses=["it"]),
        plugin("second", True, attributes=one),
        plugin("other", attributes=one),
        plugin("plain", analyses=["it"]),
    ]

    def key(name="own.it", change=None, dataset="d", **more):
        plugins = [{**p, "version": "2"} if p["id"] == change else p for p in described]
        return result_key("analysis", name, plugins, dataset, **more)

    assert (
        key() == key(params={"a": 1}) == key(change="plain")
    )  # the default, and a plugin nobody can ask for
    different = [
        *(key(), key(change="own"), key(change="other"), key(change="bundled"), key(dataset="e")),
        *(key(params={"a": 2}), key(scope=page), key(settings={"own": {"size": 2}})),
        *(key(scope=page | {"recurring": None}), key("plain.it"), key(settings={"other": {"size": 2}})),
        key(scope=page | {"attributes": {"other.x": None}}),
    ]
    assert len(set(different)) == len(different)
    # A plugin of the user must not make the bundled ones start again.
    assert key("bundled.it") == key("bundled.it", change="other") != key("bundled.it", change="second")


def test_new_aeronautical_data_make_another_key(monkeypatch):
    load()
    names = ("analysis", "density.map", current().describe(), "d")
    before = result_key(*names)
    monkeypatch.setattr("visualizair.aero.fingerprint", lambda: "another")
    assert result_key(*names) != before


# --- Rows are events --------------------------------------------------------------------------------------------

#: Two landings of aa, at 70 and 90 s, one of bb at 70 s, and a row of cc whose time is not known.
LANDINGS = """
@plugin.flight_attributes(id="landings")
def landings(ctx):
    return ctx.table("t", '''
        SELECT flight_id, runway, {time} AS time
        FROM (VALUES ('aa', 70, '23'), ('aa', 90, '05'), ('bb', 70, '23'), ('cc', NULL, '23')) v(track_key, s, runway)
        JOIN flights USING (track_key), (SELECT min(start) AS first FROM flights)
    ''').describe(time=vz.Column("Landing"{kind}, event=True))
"""
AS_TIME = {"time": "first + to_seconds(s)", "kind": ""}
AS_NUMBER = {"time": "epoch(first) + s", "kind": ", kind='time'"}


@pytest.mark.parametrize("form", [AS_TIME, AS_NUMBER], ids=["time", "number"])
@pytest.mark.parametrize(
    ("times", "condition", "expected"),
    [
        ({}, "runway = '23'", ["aa", "bb", "cc"]),
        ({"start": 0}, "runway = '23'", ["aa", "bb"]),  # cc is there, but nobody knows whether it landed then
        ({"start": 70, "end": 70}, "runway = '23'", ["aa", "bb"]),  # both limits belong to the window
        ({"start": 71}, "runway = '23'", []),  # both still fly, but landed before
        ({"start": 80, "end": 95}, "runway = '05'", ["aa"]),
        ({"start": 80, "end": 95}, "runway = '23'", []),  # the time and the runway of the same landing
        ({"start": 80, "end": 95}, None, ["bb", "cc"]),  # aa lands in this time, bb did before
        ({"recurring": (70, 71)}, "runway = '23'", ["aa", "bb"]),
        ({"recurring": (60, 70)}, "runway = '23'", []),  # the end does not belong to it
        ({"recurring": (60, 95), "start": 80}, "true", ["aa"]),
        ({"altitude_min_m": 0}, "runway = '23'", ["aa", "bb", "cc"]),
    ],
)
def test_only_events_within_the_times_count(ds, plugins, form, times, condition, expected):
    """All three flights are in the air at these times."""
    plugins(mine=LANDINGS.replace("{time}", form["time"]).replace("{kind}", form["kind"]))
    first = ds.sql("SELECT epoch(min(start)) FROM flights").fetchall()[0][0]
    times = {name: first + value if name in ("start", "end") else value for name, value in times.items()}
    if "recurring" in times:
        midnight = first // 86400 * 86400
        begin, end = (int(first - midnight + second) for second in times["recurring"])
        times["recurring"] = vz.Recurring(start=begin, end=end)

    @vz.Plugin(id="other", api=1).analysis(id="it")
    def it(ctx):
        return vz.Result(tables=[ctx.table("t", FLIGHTS)])

    result = vz.run(it, ds, scope=vz.Scope(**times, attributes={"mine.landings": condition}))
    assert result.table("t").arrow["track_key"].to_pylist() == expected


def test_the_page_learns_which_column_is_the_moment(ds, plugins):
    plugins(mine=LANDINGS.replace("{time}", AS_TIME["time"]).replace("{kind}", ""))
    for _ in range(2):  # calculated, and from the disk
        table = vz.attributes("mine.landings", ds)
        assert table.event == "time"
        assert {column["name"]: column["event"] for column in page_table(table).info["columns"]} == {
            **{"flight_id": False, "runway": False, "time": True}
        }


@pytest.mark.parametrize(
    ("described", "message"),
    [
        ({"n": vz.Column("N", event=True)}, 'n holds no times.* add kind="time"'),
        ({"key": vz.Column("Key", event=True)}, "key holds no times"),
        (
            {"start": vz.Column("A", event=True), "end": vz.Column("B", event=True)},
            "start and end are both marked with event=True",
        ),
    ],
)
def test_the_moment_is_one_time(ds, described, message):
    query = 'SELECT flight_id, 1 AS n, track_key AS key, start, "end" FROM flights'
    with pytest.raises(PluginError, match=message):
        vz.attributes(quick(lambda ctx: ctx.table("t", query).describe(**described)), ds)


def test_values_mean_the_same_in_the_page_and_in_sql(ds):
    """0.1 with 32 bits is a little more than 0.1 with the 64 bits of the page. An empty text is no value."""
    table = vz.attributes(
        sql(
            "SELECT flight_id, 0.1::FLOAT AS x, CASE track_key WHEN 'aa' THEN '' WHEN 'bb' THEN 'b' END AS t FROM flights"
        ),
        ds,
    )
    assert table.arrow.schema.field("x").type == "double"
    assert table.arrow["x"].to_pylist() == [0.1] * 3
    assert sorted(table.arrow["t"].to_pylist(), key=str) == [None, None, "b"]


# --- In analyses, filters and other attributes ------------------------------------------------------------------


def test_an_analysis_joins_them(ds, plugins):
    plugins(mine=SIZES)
    seen = []

    @vz.Plugin(id="other", api=1).analysis(id="it")
    def it(ctx):
        ctx.progress(0.2, "begin")
        ctx.attributes("mine.sizes")
        ctx.attributes("mine.sizes", name="again")
        ctx.attributes("mine.sizes", name="again")
        rows = "SELECT count(*) FROM mine_sizes JOIN again USING (flight_id) JOIN scoped_flights USING (flight_id)"
        return vz.Result(facts={"n": ctx.sql(rows).fetchall()[0][0]})

    scope = vz.Scope(where="track_key <> 'bb'")
    assert vz.run(it, ds, scope=scope, progress=lambda *a: seen.append(a)).facts == {"n": 1}
    assert (0.2, "Sizes: measuring") in seen  # the bar does not jump


@pytest.mark.parametrize("name", ["flights", "points", "airports", "scoped_mine", "a b", "1", ""])
def test_a_view_needs_a_name_of_its_own(ds, plugins, name):
    plugins(mine=SIZES)

    @vz.Plugin(id="other", api=1).analysis(id="it")
    def it(ctx):
        ctx.attributes("mine.sizes", name=name)

    if name == "":
        with pytest.raises(PluginError, match="returned nothing"):  # as without a name
            vz.run(it, ds)
    else:
        with pytest.raises(PluginError, match="Choose another name|cannot be the name of a view"):
            vz.run(it, ds)


FLIGHTS = "SELECT track_key FROM scoped_flights ORDER BY 1"


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        ({"attributes": {"mine.sizes": "n > 0"}}, ["aa", "bb"]),
        ({"attributes": {"mine.sizes": "n > 150 -- long ones"}}, ["bb"]),
        ({"attributes": {"mine.sizes": None}}, ["cc"]),
        ({"attributes": {"mine.sizes": "n > 0"}, "where": "track_key < 'b'"}, ["aa"]),
        ({"attributes": {"mine.sizes": "n > 150", "mine.even": "even"}}, []),
        ({"attributes": {"mine.sizes": "n < 150", "mine.even": "NOT even"}}, ["aa"]),
        ({"attributes": {}}, ["aa", "bb", "cc"]),
    ],
)
def test_filters(ds, plugins, scope, expected):
    even = """
@plugin.flight_attributes(id="even")
def even(ctx):
    ctx.attributes("mine.sizes", name="sizes")
    return ctx.table("t", "SELECT flight_id, n % 2 = 0 AS even FROM sizes WHERE n < 150")
"""
    plugins(mine=SIZES + even)

    @vz.Plugin(id="other", api=1).analysis(id="it")
    def it(ctx):
        return vz.Result(tables=[ctx.table("t", FLIGHTS)])

    result = vz.run(it, ds, scope=vz.Scope(**scope))
    assert result.table("t").arrow["track_key"].to_pylist() == expected
    assert plugins.count() == (1 if scope["attributes"] else 0)
    assert result.origin["scope"]["flights"] == result.origin["flights"] == len(expected)
    if scope["attributes"].get("mine.sizes", "") is None:
        assert "Only: mine.sizes: none" in str(result)


@pytest.mark.parametrize(
    ("attributes", "message"),
    [
        ({"mine.sizes": "m > 0"}, "cannot be used for mine.sizes, which has the columns n: "),
        ({"mine.sizes": "n >"}, "cannot be used for mine.sizes"),
        ({"mine.size": "n > 0"}, 'no table of attributes "mine.size", did you mean "mine.sizes"'),
        ({"your.size": "n > 0"}, "Own plugins have to be in "),
        ({len: "n > 0"}, "len has to be in a plugin folder"),
        ({"mine.sizes": ""}, "mine.sizes"),
        ({"mine.sizes": 5}, "mine.sizes"),
        ("n > 0", "attributes"),
    ],
)
def test_wrong_filters_are_mistakes_of_the_user(ds, plugins, attributes, message):
    plugins(mine=SIZES)
    with pytest.raises(ParameterError) as caught:
        vz.run("density.map", ds, scope=vz.Scope(attributes=attributes))
    assert message in str(caught.value)


ASKS = """
@plugin.flight_attributes(id="{id}")
def {id}(ctx):
    ctx.attributes("{other}")
    return ctx.table("t", "SELECT flight_id, 1 AS a FROM flights")
"""


def test_a_circle_is_named(ds, plugins):
    plugins(
        one=ASKS.format(id="a", other="two.b"),
        two=ASKS.format(id="b", other="one.c"),
    )
    with pytest.raises(PluginError, match='There is no table of attributes "one.c"'):
        vz.attributes("one.a", ds)
    plugins(two=ASKS.format(id="b", other="one.a"))
    with pytest.raises(PluginError, match="in a circle: one.a > two.b > one.a"):
        vz.attributes("one.a", ds)


def test_an_error_names_the_attributes(ds, plugins):
    code = "\n@plugin.flight_attributes(id='bad')\ndef bad(ctx):\n    return {}['x']\n"
    plugins(mine=code)
    with pytest.raises(PluginError, match="mine.bad cannot be calculated. KeyError"):
        vz.run("density.map", ds, scope=vz.Scope(attributes={"mine.bad": "a = 1"}))
    with pytest.raises(KeyError):
        vz.attributes("mine.bad", ds)


@pytest.mark.parametrize("as_filter", [False, True])
def test_they_can_be_cancelled(ds, plugins, as_filter):
    """In a query of the attributes, also while they are calculated for a filter."""
    plugins(
        mine="""
@plugin.flight_attributes(id="long")
def long(ctx):
    return ctx.table("t", "SELECT count(*) AS n FROM range(1000000) a, range(1000000) b WHERE (a.range * b.range) % 7 = 1")
"""
    )
    from visualizair.plugins import execute

    cancel = Cancel()
    timer = threading.Timer(0.5, cancel.cancel)
    timer.start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        if as_filter:
            scope = vz.Scope(attributes={"mine.long": "n = 1"})
            execute(current().analysis("density.map"), ds, scope=scope, cancel=cancel)
        else:
            execute_attributes(current().attributes("mine.long"), ds, cancel=cancel)
    assert time.monotonic() - began < 5
    assert ds.sql("SELECT count(*) FROM flights").fetchall() == [(3,)]  # the dataset still works


# --- In the shell -----------------------------------------------------------------------------------------------


def test_the_shell_prints_and_saves(ds, plugins, tmp_path, capsys):
    folder = str(plugins(mine=SIZES))
    command = ["attributes", "mine.sizes", str(ds.path), "--plugins", folder]
    assert cli.main(command) == 0
    printed = capsys.readouterr().out
    assert "Flights with a row  2" in printed
    assert cli.main([*command, "--out", str(tmp_path / "out")]) == 0
    assert sorted(file.name for file in (tmp_path / "out").iterdir()) == ["about.json", "t.csv", "t.parquet"]
    assert cli.main(["attributes", "mine.size", str(ds.path), "--plugins", folder]) == 2
    assert 'did you mean "mine.sizes"' in capsys.readouterr().err
    assert cli.main(["plugin", "list", "--plugins", folder]) == 0
    assert "mine.sizes  Sizes  (attributes of flights)" in capsys.readouterr().out


def test_the_shell_filters(ds, plugins, capsys):
    command = ["run", "airports.movements", str(ds.path), "--plugins", str(plugins(mine=SIZES))]
    limits = [
        "--days",
        "Fri",
        "--time",
        "10:00-10:01",
        "--zone",
        "UTC",
        "--attributes",
        "mine.sizes",
        "n > 0",
    ]
    assert cli.main([*command, *limits]) == 0
    assert "Only: Fri, 10:00 to 10:01 UTC; mine.sizes: n > 0" in capsys.readouterr().out
    for wrong, message in (
        (["--zone", "UTC"], "--zone is the zone of --days and --time"),
        (["--time", "10:00"], "--time needs a beginning and an end"),
        (["--time", "10:00-25:00"], "end"),
        (["--days", "Foo"], "Foo"),
        (["--days", "Fri", "--zone", "Europe/Berlim"], "Europe/Berlin"),
        (["--attributes", "mine.sizes", "m > 0"], "which has the columns n"),
    ):
        assert cli.main([*command, *wrong]) == 2, wrong
        printed = capsys.readouterr()
        assert message in printed.err and "Traceback" not in printed.err


# --- plugin check -----------------------------------------------------------------------------------------------


def test_check_tries_attributes_also_those_that_need_each_other(plugins):
    even = ASKS.format(id="more", other="mine.sizes")
    folder = plugins(mine=SIZES + even)
    load()  # the plugin on trial is not one of those that are loaded
    texts = [finding.text for finding in check_plugin(folder / "mine")]
    assert "loads: attributes sizes, attributes more" in texts[0]
    assert texts[1] == "mine.sizes works on a small recording (24 rows with n)"
    assert texts[2] == "mine.more works on a small recording (24 rows with a)"
    assert "mine" not in [plugin.id for plugin in current().plugins]


def test_check_shows_where_attributes_fail(plugins):
    folder = plugins(mine="\n@plugin.flight_attributes(id='bad')\ndef bad(ctx):\n    1 / 0\n")
    findings = [finding for finding in check_plugin(folder / "mine") if not finding.ok]
    assert [finding.text for finding in findings] == [
        "mine.bad fails on a small recording. plugin.py, line 6: ZeroDivisionError: division by zero"
    ]


def test_aeronautical_parts_are_named(plugins, capsys):
    code = """
class Nothing:
    id = "nothing"
    title = "Reads nothing"

@plugin.aero_reader
class Reader(Nothing):
    from visualizair.aero.model import NoOptions as Options
    def detect(self, probe):
        return None
    def read(self, documents, options):
        return []
"""
    folder = plugins(mine=code)
    assert "reader of aeronautical data nothing" in next(check_plugin(folder / "mine")).text
    assert cli.main(["plugin", "list", "--plugins", str(folder)]) == 0
    assert "reader of aeronautical data nothing: Reads nothing" in capsys.readouterr().out
