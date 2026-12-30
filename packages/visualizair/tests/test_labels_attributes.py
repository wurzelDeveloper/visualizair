"""Labels wherever attributes of flights can be used: filters, analyses, stored results, commands."""

import threading

import pytest
from label_lines import ids, recording

import visualizair as vz
from visualizair import cli, labels
from visualizair.plugins import (
    ParameterError,
    PluginError,
    find_attributes,
    load,
    reads_labels,
    result_key,
    sample_dataset,
)
from visualizair.plugins.check import check_plugin
from visualizair.plugins.flight_attributes import execute_attributes


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    flights = [("aa0001", 0, 30, "AAA1"), ("aa0001", 60, 30, "AAA2"), ("bb0002", 0, 90, "BBB1")]
    return recording(tmp_path_factory.mktemp("attributes"), flights)


@pytest.fixture(autouse=True)
def rules(tmp_path, monkeypatch, ds):
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    load()
    made = labels.create("EDDH rules", by="lt")
    made.add_column("Flight rules", "choice", ["VFR", "IFR"], by="lt")
    made.set(ds, one(ds), "flight-rules", "vfr", by="lt")
    yield made
    labels.use_folders([])
    load()


def one(ds):
    return ids(ds)["aa0001", 0]


NAME = "labels.eddh-rules.flight-rules"


def count(ds, **scope):
    plugin = vz.Plugin(id="notebook", api=1)

    @plugin.analysis(id="count")
    def flights(ctx):
        return vz.Result(facts={"n": ctx.flights})

    return vz.run(flights, ds, scope=vz.Scope(**scope)).facts["n"]


def test_a_label_filters_flights(ds, rules):
    assert vz.attributes(NAME, ds).arrow.equals(rules.table("flight-rules", ds).arrow)
    assert count(ds, attributes={NAME: "value = 'vfr' AND agreement = 'one' AND NOT carried"}) == 1
    assert count(ds, attributes={NAME: "value = 'ifr'"}) == 0
    rules.set(ds, ids(ds)["bb0002", 0], "flight-rules", "vfr", by="ab")
    assert count(ds, attributes={NAME: "value = 'vfr'"}) == 2
    for name in vz.attributes(NAME, ds).arrow.column_names:
        assert count(ds, attributes={NAME: f"{name} IS NOT NULL OR {name} IS NULL"}) == 2


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("labels.eddh-rule.flight-rules", 'no label set "eddh-rule", did you mean "eddh-rules"'),
        ("labels.eddh-rules.flight-rule", 'no column "flight-rule", did you mean "flight-rules"'),
        ("labels.eddh-rules", "needs a label set and a column"),
        ("labels", "needs a label set and a column"),
    ],
)
def test_names_that_do_not_exist_have_their_own_sentence(ds, name, message):
    for ask in (lambda: vz.attributes(name, ds), lambda: count(ds, attributes={name: "value = 'x'"})):
        with pytest.raises((PluginError, ParameterError), match=message):
            ask()


def analysis_of(function, **options):
    plugin = vz.Plugin(id="notebook", api=1)
    return plugin.analysis(id="it", **options)(function)


def test_an_analysis_that_reads_labels_says_so(ds, rules):
    def reads(ctx):
        ctx.attributes(NAME)
        query = "SELECT value, count(*) AS n FROM labels_eddh_rules_flight_rules GROUP BY 1"
        return vz.Result(tables=[ctx.table("t", query)])

    with pytest.raises(PluginError, match=r'@plugin.analysis\(id="it", ..., labels=True\)'):
        vz.run(analysis_of(reads), ds)
    result = vz.run(analysis_of(reads, labels=True), ds)
    assert result.table("t").arrow.to_pylist() == [{"value": "vfr", "n": 1}]
    assert result.labels == labels.version()
    assert vz.run(analysis_of(lambda ctx: vz.Result(facts={"a": 1})), ds).labels is None
    with pytest.raises(PluginError, match="labels must be True or False"):
        analysis_of(reads, labels="yes")


def test_a_calculation_sees_one_moment_whatever_people_do(ds, rules):
    flight = one(ds)

    def reads(ctx):
        first = ctx.attributes(NAME).arrow
        rules.set(ds, flight, "flight-rules", "ifr", by="lt")
        return vz.Result(facts={"same": first.equals(ctx.attributes(NAME, name="again").arrow)})

    before = labels.version()
    result = vz.run(analysis_of(reads, labels=True), ds)
    assert result.facts["same"] and result.labels == before != labels.version()


def test_two_tables_never_share_a_view(ds, rules):
    rules.add_column("Flight rules x", "yesno", by="lt")

    def reads(ctx):
        ctx.attributes(NAME, name="mine")
        ctx.attributes(NAME, name="mine")
        ctx.attributes(f"{NAME}-x", name="mine")

    with pytest.raises(PluginError, match=f"The view mine shows {NAME} already"):
        vz.run(analysis_of(reads, labels=True), ds)


CODE = """
import visualizair as vz
plugin = vz.Plugin(id="{id}", api=1)
@plugin.flight_attributes(id="kind"{labels})
def kind(ctx):
    open({calls!r}, "a").write("{id} ")
    {ask}
    return ctx.table("t", "SELECT flight_id, 1 AS n FROM flights")
"""


@pytest.fixture
def plugins(tmp_path):
    def write(**given):
        for id, reads in given.items():
            ask = f"ctx.attributes({NAME!r})" if reads else "pass"
            code = CODE.format(
                id=id, labels=", labels=True" if reads else "", calls=str(tmp_path / "calls"), ask=ask
            )
            (tmp_path / "plugins" / id).mkdir(parents=True)
            (tmp_path / "plugins" / id / "plugin.py").write_text(code)
        loaded = load([tmp_path / "plugins"])
        assert not loaded.problems
        return loaded

    write.calls = lambda: (tmp_path / "calls").read_text().split()
    return write


def test_only_what_reads_labels_is_calculated_again(ds, rules, plugins):
    plugins(reader=True, other=False)
    for _ in range(2):
        for id in ("reader", "other"):
            vz.attributes(f"{id}.kind", ds)
    # Not "other" either: it may ask "reader" at any time, and only running it would show whether it does.
    assert plugins.calls() == ["reader", "other"]
    rules.set(ds, one(ds), "flight-rules", "ifr", by="lt")
    vz.attributes("reader.kind", ds), vz.attributes("reader.kind", ds)
    vz.attributes("airports.runways", ds)
    assert plugins.calls() == ["reader", "other", "reader"]


def test_the_name_of_a_stored_result(ds, plugins):
    described = plugins(reader=True, other=False).describe()

    def key(kind, name, version):
        return result_key(kind, name, described, "d", labels=version)

    assert key("attributes", "reader.kind", "a") != key("attributes", "reader.kind", "b")
    assert key("attributes", "other.kind", "a") != key("attributes", "other.kind", "b")
    assert (
        key("analysis", "density.map", "a")
        == key("analysis", "density.map", "b")
        == key("analysis", "density.map", "")
    )
    assert key("attributes", "points.squawk", "a") == key("attributes", "points.squawk", "b")
    assert not reads_labels("analysis", "density.map", described)
    alone = [plugin for plugin in described if plugin["id"] != "reader"]
    assert not reads_labels("attributes", "other.kind", alone)
    (found,) = [plugin["attributes"][0] for plugin in described if plugin["id"] == "reader"]
    assert found["labels"] is True


def test_the_result_says_which_labels_it_has_read(ds, rules, plugins):
    plugins(reader=True)
    before = labels.version()
    assert execute_attributes(find_attributes("reader.kind", ds), ds).labels == before
    rules.set(ds, one(ds), "flight-rules", "ifr", by="lt")
    assert execute_attributes(find_attributes("reader.kind", ds), ds).labels == labels.version() != before
    assert execute_attributes(find_attributes("airports.runways", ds), ds).labels is None


def test_a_set_that_cannot_be_opened_does_not_keep_results_from_being_stored(ds, rules):
    broken = labels.folder() / "newer"
    broken.mkdir()
    (broken / "labels.json").write_text('{"format": "visualizair-labels", "version": 9}')
    result = vz.run(
        analysis_of(lambda ctx: vz.Result(facts={"n": len(ctx.attributes(NAME).arrow)}), labels=True), ds
    )
    assert result.labels == labels.version()


def test_labels_and_points_are_no_ids_of_plugins_but_of_their_parts(tmp_path, capsys):
    for id in ("labels", "points"):
        with pytest.raises(PluginError, match=f'"{id}" cannot be the id of a plugin any more.*"my-{id}"'):
            vz.Plugin(id=id, api=1)
        assert cli.main(["plugin", "new", id, "--in", str(tmp_path)]) == 2
        assert f"my-{id}" in capsys.readouterr().err
        plugin = vz.Plugin(id="mine", api=1)
        plugin.analysis(id=id)(lambda ctx: vz.Result(facts={"a": 1}))


def test_the_check_of_a_plugin_gives_it_empty_tables(tmp_path):
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "plugin.py").write_text(
        """
import visualizair as vz
plugin = vz.Plugin(id="mine", api=1)
@plugin.analysis(id="it", labels=True)
def it(ctx):
    "Counts."
    ctx.attributes("labels.my-set.my-column", name="mine")
    query = "SELECT count(*) FROM mine WHERE value = 'x' AND people > 1 AND NOT carried AND labelled_at > '2026-01-01'"
    return vz.Result(facts={"n": ctx.sql(query).fetchall()[0][0]})
"""
    )
    findings = list(check_plugin(folder))
    assert all(finding.ok for finding in findings), findings
    assert any("labels.my-set.my-column" in finding.text and "empty" in finding.text for finding in findings)
    with pytest.raises(PluginError, match="no label set"):  # outside of the check it is a mistake again
        vz.attributes("labels.my-set.my-column", sample_dataset(tmp_path / "s"))


def test_commands_take_names_of_labels(ds, rules, capsys, tmp_path):
    assert cli.main(["attributes", NAME, str(ds.path), "--out", str(tmp_path / "out")]) == 0
    assert "vfr" in (tmp_path / "out" / "labels.csv").read_text()
    moved = tmp_path / "shared"
    rules.folder.rename(moved)
    arguments = [
        "export",
        str(ds.path),
        "--out",
        str(tmp_path / "export"),
        "--flights-only",
        "--format",
        "csv",
    ]
    arguments += ["--attributes", "labels.shared.flight-rules", "value = 'vfr'"]
    assert cli.main(arguments) == 2 and "no label set" in capsys.readouterr().err
    assert cli.main([*arguments, "--labels-from", str(moved)]) == 0
    assert len((tmp_path / "export" / "flights.csv").read_text().splitlines()) == 2


def test_many_threads_read_while_one_writes(ds, rules):
    problems = []

    def read():
        try:
            for _ in range(30):
                table = vz.attributes(NAME, ds).arrow
                assert len(table) == 1 and rules.history(ds, one(ds))
        except Exception as error:
            problems.append(error)

    threads = [threading.Thread(target=read) for _ in range(4)]
    for thread in threads:
        thread.start()
    for number in range(30):
        rules.set(ds, one(ds), "flight-rules", "ifr" if number % 2 else "vfr", by="lt")
    for thread in threads:
        thread.join()
    assert not problems
