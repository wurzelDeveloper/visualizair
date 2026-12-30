"""Label sets as people use them in Python: columns, labels, decisions, tables."""

import datetime as dt
import random
import threading
import time

import duckdb
import pyarrow as pa
import pytest
from label_lines import ids, recording

from visualizair import disk, labels
from visualizair.labels import LabelError, files
from visualizair.labels import places as labels_places
from visualizair.labels.labelset import LabelSet


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    flights = [("aa0001", 0, 30, "AAA1"), ("aa0001", 60, 30, "AAA2"), ("aa0001", 120, 60, None)]
    flights += [("bb0002", 0, 90, "BBB1"), ("bb0002", 200, 20, "BBB1"), ("cc0003", 5, 40, "CCC1")]
    flights += [("no0004", 0, 30, "DDD1", {"icao24": None}), ("no0005", 0, 30, None, {"icao24": None})]
    return recording(tmp_path_factory.mktemp("labels"), flights)


@pytest.fixture(scope="module")
def flight(ds):
    return ids(ds)


@pytest.fixture
def rules(tmp_path):
    """A set with a column of each kind."""
    found = labels.create("EDDH flight rules", folder=tmp_path, by="lt")
    found.add_column(
        "Rules", "choice", ["VFR", {"title": "IFR", "color": "#338CED", "key": "i"}, "Unclear"], by="lt"
    )
    found.add_column("Route", "choices", ["N", "E", "S"], ordered=True, by="lt")
    found.add_column("Marks", "choices", ["Banner", "Aerobatics", "School"], by="lt")
    found.add_column("Towing", "yesno", by="lt")
    found.add_column("Flight level", "number", unit="FL", by="lt")
    found.add_column("Remark", "text", description="What is special", by="lt")
    return found


def rows(found, ds, column):
    return found.table(column, ds).arrow.to_pylist()


def test_a_new_set_has_a_folder_that_others_can_use(rules, tmp_path):
    assert (rules.name, rules.title, rules.folder) == (
        "eddh-flight-rules",
        "EDDH flight rules",
        tmp_path / "eddh-flight-rules",
    )
    assert len(rules.id) == 16 and rules.writable and not rules.problems and not rules.anonymous
    assert (rules.folder / ".gitattributes").read_bytes() == b"people/*.jsonl merge=union text eol=lf\n"
    assert b"\r" not in (rules.folder / "labels.json").read_bytes()
    assert list(rules.columns) == ["rules", "route", "marks", "towing", "flight-level-label", "remark"][
        :4
    ] + [
        "flight-level",
        "remark",
    ]
    copy = LabelSet(rules.folder)
    assert (copy.columns, copy.version, copy.id) == (rules.columns, rules.version, rules.id)
    ifr = rules.columns["rules"].value("ifr")
    assert (ifr.title, ifr.color, ifr.key, ifr.retired) == ("IFR", "#338ced", "i", False)


def test_all_kinds_of_values_come_back_as_they_were_given(rules, ds, flight):
    one = flight["aa0001", 0]
    given = {
        **{"rules": "vfr", "route": ["s", "n", "s"], "marks": ["school", "banner"], "towing": False},
        **{"flight-level": 65, "remark": "  “Zoë”\nflew = low 😀 "},
    }
    for column, value in given.items():
        change = rules.set(ds, one, column, value, by="lt", seen=[])
        assert change.flights == [one] and change.before != change.version == rules.version
        assert change.rows == [{k: v for k, v in row.items()} for row in rows(rules, ds, column)]
    assert [(row["value"], row["place"]) for row in rows(rules, ds, "route")] == [
        ("s", 1),
        ("n", 2),
        ("s", 3),
    ]
    # Without an order they stand as in the column.
    assert [(row["value"], row["place"]) for row in rows(rules, ds, "marks")] == [
        ("banner", 1),
        ("school", 2),
    ]
    (wide,) = rules.wide(ds).to_pylist()
    assert wide.pop("flight_id") == one
    assert {
        name: value for name, value in wide.items() if not name.endswith(("agreement", "people", "carried"))
    } == {
        **{"rules": "vfr", "route": ["s", "n", "s"], "marks": ["banner", "school"], "towing": False},
        **{"flight_level": 65.0, "remark": "“Zoë”\nflew = low 😀"},
    }
    assert LabelSet(rules.folder).wide(ds).equals(rules.wide(ds))


def test_the_table_of_a_column(rules, ds, flight):
    before = dt.datetime.now(dt.UTC) - dt.timedelta(milliseconds=1)
    rules.set(ds, [flight["aa0001", 0], flight["bb0002", 1]], "rules", "vfr", by="lt", seen=["others"])
    table = rules.table("rules", ds)
    assert table.arrow.schema.names == [
        *("flight_id", "value", "place", "agreement", "people", "blind", "carried", "how", "labelled_at")
    ]
    (one, two) = table.arrow.to_pylist()
    assert one["flight_id"] == flight["aa0001", 0] and two["flight_id"] == flight["bb0002", 1]
    assert (one["agreement"], one["people"], one["blind"], one["how"], one["place"]) == (
        "one",
        1,
        1,
        "hand",
        None,
    )
    assert before <= one["labelled_at"] <= dt.datetime.now(dt.UTC) + dt.timedelta(seconds=1)
    # Nobody else had said anything, so there was nothing to see. Now there is.
    rules.set(ds, flight["aa0001", 0], "rules", "ifr", by="ab", seen=["others"])
    (one, _) = rows(rules, ds, "rules")
    assert (one["value"], one["agreement"], one["people"], one["blind"], one["how"]) == (
        None,
        "differ",
        2,
        1,
        "check",
    )


def test_history_says_who_said_what_and_what_counts(rules, ds, flight):
    one = flight["aa0001", 0]
    rules.set(ds, one, "rules", "vfr", by="lt", seen=[], note="slow")
    rules.set(ds, one, "rules", "ifr", by="ab", seen=["others"])
    rules.set(ds, one, "rules", "vfr", by="ab")
    first = [
        (e["by"], e["value"], e["how"], e["counts"], e["fit"], e["note"]) for e in rules.history(ds, one)
    ]
    assert first == [
        ("ab", "vfr", "hand", True, "exact", ""),
        ("ab", "ifr", "check", False, "exact", ""),
        ("lt", "vfr", "hand", True, "exact", "slow"),
    ]
    entry = rules.history(ds, one)[0]
    assert list(entry) == [
        "id",
        "at",
        "by",
        "column",
        "value",
        "how",
        "seen",
        "note",
        "from",
        "over",
        "fit",
        "counts",
    ]
    assert rules.history(ds, flight["cc0003", 0]) == []


def test_a_decision_counts_until_somebody_says_something_new(rules, ds, flight):
    one = flight["aa0001", 0]

    def now():
        ((row,),) = [rows(rules, ds, "rules")]
        return row["value"], row["agreement"], row["people"]

    rules.set(ds, one, "rules", "vfr", by="lt")
    rules.set(ds, one, "rules", "ifr", by="ab")
    assert now() == (None, "differ", 2)
    change = rules.decide(ds, one, "rules", "ifr", by="cd", note="seen on radar")
    assert now() == ("ifr", "decided", 3) and change.rows[0]["how"] == "decision"
    assert len(rules.history(ds, one)[0]["over"]) == 2
    rules.set(ds, one, "rules", "vfr", by="ef")
    assert now() == (None, "differ", 4)
    rules.decide(
        ds, one, "rules", "ifr", by="cd", over=[e["id"] for e in rules.history(ds, one) if e["counts"]]
    )
    assert now() == ("ifr", "decided", 4)
    rules.decide(ds, one, "rules", None, by="ab")  # a null takes back the decision, not the own opinion
    assert now() == (None, "differ", 3)
    assert not rules.decide(ds, flight["cc0003", 0], "rules", None, by="ab").flights
    for wrong in ("text", ["nobody"]):
        with pytest.raises(LabelError, match="over must be"):
            rules.decide(ds, one, "rules", "ifr", by="cd", over=wrong)


def test_taking_back(rules, ds, flight):
    one = flight["aa0001", 0]
    assert rules.set(ds, one, "rules", None, by="lt") == labels.Change(rules.version, rules.version, [], [])
    rules.set(ds, one, "rules", "vfr", by="lt")
    assert (
        rules.set(ds, one, "rules", None, by="ab").flights == []
    )  # whoever has said nothing takes nothing back
    change = rules.set(ds, one, "rules", None, by="lt")
    assert (change.flights, change.rows) == ([one], []) and rows(rules, ds, "rules") == []
    rules.set(ds, one, "marks", ["school"], by="lt")
    assert rules.set(ds, one, "marks", [], by="lt").rows == []
    assert rules.labels == 4 and rules.summary().columns["rules"].labels == 0


def test_flights_without_an_address_are_found_by_callsign_or_track(rules, ds, flight):
    for key in ("no0004", "no0005"):
        rules.set(ds, flight[key, 0], "rules", "vfr", by="lt")
    assert [row["flight_id"] for row in rows(rules, ds, "rules")] == sorted(
        flight[k, 0] for k in ("no0004", "no0005")
    )
    assert rules.summary(ds).columns["rules"].without_address == 2


def test_labels_follow_a_flight_that_another_import_cuts(rules, ds, flight, tmp_path):
    rules.set(ds, flight["bb0002", 0], "rules", "vfr", by="lt")
    rules.set(ds, flight["bb0002", 0], "route", ["n", "s"], by="lt")
    other = recording(
        tmp_path, [("bb0002", 0, 40, "BBB1"), ("bb0002", 55, 35, "BBB1"), ("dd0009", 0, 90, "BBB1")]
    )
    cut = ids(other)
    found = {row["flight_id"]: row for row in rows(rules, other, "rules")}
    assert found.keys() == {cut["bb0002", 0], cut["bb0002", 1]}
    assert {(row["value"], row["agreement"], row["carried"]) for row in found.values()} == {
        ("vfr", "one", True)
    }
    assert {(row["value"], row["agreement"]) for row in rows(rules, other, "route")} == {(None, "unclear")}
    summary = rules.summary(other).columns
    assert (summary["rules"].several, summary["rules"].carried) == (1, 2)
    assert (summary["route"].too_little, summary["route"].agreement) == (0, {"unclear": 2})


@pytest.mark.parametrize("seed", range(12))
def test_tables_that_are_brought_up_to_date_are_as_if_made_anew(seed, rules, ds, tmp_path):
    r = random.Random(seed)
    other = recording(
        tmp_path / "other", [("aa0001", 0, 75, "AAA1"), ("bb0002", 30, 60, "BBB1"), ("no0009", 0, 30, "DDD1")]
    )
    known = {recording_: list(ids(recording_).values()) for recording_ in (ds, other)}
    columns = {
        "rules": ["vfr", "ifr", None],
        "route": [["n"], ["e", "n"], None],
        "towing": [True, False, None],
    }
    for column in columns:
        for one in known:
            rules.table(column, one)  # from now on they are kept
    for step in range(25):
        one, column = r.choice(list(known)), r.choice(list(columns))
        who, value = r.choice(["lt", "ab", "cd"]), r.choice(columns[column])
        flights = r.sample(known[one], r.choice([1, 1, 3]))
        if r.random() < 0.2:
            change = rules.decide(one, flights[0], column, value, by=who)
        else:
            change = rules.set(one, flights, column, value, by=who, seen=r.choice([None, [], ["others"]]))
        table = rows(rules, one, column)
        assert change.rows == [row for row in table if row["flight_id"] in change.flights]
        if step == 12:
            rules.change_column("rules", "ab", title="Other title", values=["New"])
    assert rules._tables
    anew = LabelSet(rules.folder)
    for one in known:
        for column in columns:
            assert rules.table(column, one).arrow.equals(anew.table(column, one).arrow)
        assert rules.wide(one).equals(anew.wide(one))
        for id in known[one]:
            assert rules.history(one, id) == anew.history(one, id)
            assert rules.rows(one, id, ["rules"]) == [
                {"column": "rules", **row} for row in rows(anew, one, "rules") if row["flight_id"] == id
            ]


def test_changing_a_column(rules, ds, flight):
    rules.set(ds, flight["aa0001", 0], "rules", "unclear", by="lt")
    changed = rules.change_column(
        *("rules", "ab"),
        title="Flight rules",
        values=[
            {"id": "unclear", "retired": True},
            {"title": "Special VFR", "color": "orange"},
            {"id": "vfr", "title": "Visual"},
        ],
    )
    assert changed.id == "rules" and changed.title == "Flight rules"
    assert [value.id for value in changed.values] == ["vfr", "ifr", "unclear", "special-vfr"]
    assert changed.titles()["vfr"] == "Visual" and changed.value("unclear").retired
    # Its labels go on counting, but nobody chooses it any more.
    assert rows(rules, ds, "rules")[0]["value"] == "unclear"
    with pytest.raises(LabelError, match="is retired"):
        rules.set(ds, flight["aa0001", 1], "rules", "unclear", by="lt")
    version = rules.version
    rules.change_column("rules", "ab", title="Flight rules", values=[{"id": "vfr", "title": "Visual"}])
    assert rules.version == version  # nothing has changed, so nothing is written
    rules.change_column("remark", "ab", hidden=True)
    assert "remark" not in rules.wide(ds).column_names and rules.columns["remark"].hidden


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda s, d, f: s.set(d, f, "rule", "vfr", by="lt"), 'no column "rule"'),
        (lambda s, d, f: s.set(d, f, "rules", "VFR", by="lt"), "It has: vfr, ifr, unclear"),
        (lambda s, d, f: s.set(d, f, "rules", 5, by="lt"), "needs the id of one value"),
        (lambda s, d, f: s.set(d, f, "marks", ["school", "school"], by="lt"), "a list of different values"),
        (lambda s, d, f: s.set(d, f, "towing", "yes", by="lt"), "needs true or false"),
        (lambda s, d, f: s.set(d, f, "flight-level", float("nan"), by="lt"), "needs a number"),
        (lambda s, d, f: s.set(d, f, "flight-level", True, by="lt"), "needs a number"),
        (lambda s, d, f: s.set(d, f, "remark", "x" * 2001, by="lt"), "at most 2,000 characters"),
        (lambda s, d, f: s.set(d, f, "remark", "\ud800", by="lt"), "cannot be written"),
        (lambda s, d, f: s.set(d, 99, "rules", "vfr", by="lt"), "no flight 99"),
        (lambda s, d, f: s.set(d, [f, "1"], "rules", "vfr", by="lt"), "no flight '1'"),
        (lambda s, d, f: s.set(d, f, "rules", "vfr"), "Say who labels"),
        (lambda s, d, f: s.set(d, f, "rules", "vfr", by="Zoë Ann"), "cannot be your short name"),
        (lambda s, d, f: s.set(d, f, "rules", "vfr", by="con"), "cannot be your short name"),
        (lambda s, d, f: s.set(d, f, "rules", "vfr", by="lt", seen=["me"]), "seen must be"),
        (lambda s, d, f: s.add_column("Rules", "text", by="lt"), "already a column"),
        (lambda s, d, f: s.add_column("New", "choises", by="lt"), 'did you mean "choices"'),
        (lambda s, d, f: s.add_column("New", "text", ["A"], by="lt"), "have values"),
        (lambda s, d, f: s.add_column("New", "choice", ["A b", "a B"], by="lt"), "are the same value"),
        (lambda s, d, f: s.add_column("New", "choice", ordered=True, by="lt"), "can be ordered"),
        (lambda s, d, f: s.add_column("New", "text", unit="m", by="lt"), "has a unit"),
        (lambda s, d, f: s.add_column(" ", "text", by="lt"), "is missing"),
        (
            lambda s, d, f: s.add_column("New", "choice", [{"title": "A", "color": "reddish"}], by="lt"),
            "is not a colour",
        ),
        (lambda s, d, f: s.change_column("rules", "lt", values=["VFR"]), "already"),
        (
            lambda s, d, f: s.change_column("rules", "lt", values=[{"id": "vfl", "title": "x"}]),
            "has no value",
        ),
    ],
)
def test_what_is_wrong_is_refused_in_words_and_nothing_is_written(call, message, rules, ds, flight):
    before = rules.version
    with pytest.raises(LabelError, match=message):
        call(rules, ds, flight["aa0001", 0])
    assert not rules.refresh() and rules.version == before


def test_names_of_columns_never_take_the_place_of_others(rules):
    for title, id in [
        ("Callsign", "callsign-label"),
        ("Track key", "track-key-label"),
        ("My people", "my-people-label"),
    ]:
        assert rules.add_column(title, "text", by="lt").id == id
    assert rules.columns["track-key-label"].name == "track_key_label"


def test_numbers_and_columns_of_flights_in_many_forms(rules, ds, flight):
    (one, two) = flight["aa0001", 0], flight["aa0001", 1]
    for given in (one, [one, two, one], (one, two), pa.chunked_array([[one, two]]), {one, two}):
        assert set(rules.set(ds, given, "rules", "vfr", by="lt").flights) <= {one, two}
    assert rules.labels == 1 + 2 + 2 + 2 + 2


def test_new_labels_are_there_at_once_and_fast(rules, ds, flight):
    rules.table("rules", ds)
    begin = time.perf_counter()
    for number in range(20):
        rules.set(ds, flight["aa0001", 0], "rules", "vfr" if number % 2 else "ifr", by="lt")
    assert time.perf_counter() - begin < 5  # much less, but the disk of a test machine may be busy


# --- Places -----------------------------------------------------------------------------------------------------


@pytest.fixture
def places(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    yield tmp_path
    labels.use_folders([])


def test_sets_are_found_in_the_data_folder_and_in_given_ones(places, monkeypatch):
    assert labels.sets() == {} and labels.problems() == []
    empty = labels.version()
    own = labels.create("Own", by="lt")
    assert own.folder.parent == labels.folder() and labels.version() != empty
    (places / "shared").mkdir()
    labels.use_folders([places / "shared", places / "missing"])
    assert labels.folder() == places / "shared"
    shared = labels.create("Größe", by="lt")
    assert shared.folder == places / "shared" / "groesse"
    single = labels.create("Single", folder=places / "single", by="lt")
    monkeypatch.setenv("VISUALIZAIR_LABELS", str(single.folder))
    assert list(labels.sets()) == ["groesse", "own", "single"]
    assert labels.open("own") is labels.sets()["own"] is labels.open(own.folder)
    with pytest.raises(LabelError, match='already a label set "own"'):
        labels.create("OWN", by="lt")
    (places / "shared" / "own").mkdir()
    (places / "shared" / "own" / "labels.json").write_text("{}")
    assert labels.open("own") is own and "has the same name" in labels.problems()[0]
    with pytest.raises(LabelError, match='did you mean "own"'):
        labels.open("owm")


def test_a_name_from_elsewhere_is_never_a_folder(places):
    (places / "other").mkdir()
    made = labels.create("Rules", folder=places / "other", by="lt")
    own = labels.create("Own", by="lt")
    assert labels.open(str(made.folder)) is made
    assert labels.named("own") is own
    for name in (str(made.folder), "other/rules", "../other/rules", ".", "", "rules"):
        assert labels.named(name) is None
    assert labels.versions() == {"own": own.version}


def test_names_of_folders_with_other_signs(places):
    (places / "in").mkdir()
    made = labels.create("Mine", folder=places / "in", by="lt")
    made.folder.rename(places / "in" / "My labels, v1.2")
    labels.use_folders([places / "in"])
    assert list(labels.sets()) == ["My-labels--v1-2"]


def test_the_version_changes_with_every_label_in_any_set(places, ds, flight):
    made = labels.create("One", by="lt")
    made.add_column("A", "yesno", by="lt")
    versions = {labels.version()}
    for value in (True, False):
        made.set(ds, flight["aa0001", 0], "a", value, by="lt")
        versions.add(labels.version())
    assert len(versions) == 3 and labels.version() in versions and len(labels.version()) == 16


def test_who_labels_is_remembered_and_two_computers_have_two_files(places, monkeypatch):
    with pytest.raises(LabelError, match="Say who labels"):
        labels.create("Set")
    assert labels.me() is None and labels.set_me(" LT ") == "lt" == labels.me()
    made = labels.create("Set")
    made.add_column("A", "yesno")
    monkeypatch.setenv("XDG_DATA_HOME", str(places / "other"))
    monkeypatch.setenv("LOCALAPPDATA", str(places / "other"))
    made.add_column("B", "yesno", by="lt")
    files = sorted(file.name for file in (made.folder / "people").iterdir())
    assert len(files) == 2 and all(
        name.startswith("lt.") and len(name) == len("lt.123456.jsonl") for name in files
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(places / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(places / "data"))
    labels.set_me("ab")
    made.add_column("C", "yesno")
    assert len(list((made.folder / "people").iterdir())) == 3 and list(made.columns) == ["a", "b", "c"]
    for wrong in ("", "Zoë", "a b", "x" * 21, "aux", None, 5):
        with pytest.raises(LabelError):
            labels.set_me(wrong)


def test_info_is_plain_json(rules, ds, flight):
    import json

    rules.set(ds, flight["aa0001", 0], "rules", "vfr", by="lt")
    info = json.loads(json.dumps(rules.info()))
    assert list(info) == [
        *(
            "name",
            "id",
            "title",
            "note",
            "folder",
            "writable",
            "anonymous",
            "version",
            "labels",
            "columns",
            "people",
        ),
        "problems",
    ]
    assert info["people"] == [{"name": "lt", "labels": 1}] and info["columns"][0]["people"] == info["people"]
    assert info["columns"][0]["values"][1] == {
        **{"id": "ifr", "title": "IFR", "color": "#338ced", "key": "i", "retired": False}
    }


def test_every_column_of_the_table_can_stand_in_a_condition_without_quotes(rules, ds, flight):
    rules.set(ds, flight["aa0001", 0], "rules", "vfr", by="lt")
    con = duckdb.connect()
    con.register("rows", rules.table("rules", ds).arrow)
    for name in rules.table("rules", ds).arrow.column_names:
        con.execute(f"SELECT count(*) FROM rows WHERE {name} IS NOT NULL AND {name} = {name}").fetchall()


def test_helpers_that_moved_from_the_server(tmp_path):
    disk.write_beside(tmp_path / "file.json", {"a": 1})
    disk.write_beside(tmp_path / "file.json", {"a": 2})
    assert (tmp_path / "file.json").read_text().replace(" ", "").strip() == '{"a":2}'
    assert [file.name for file in tmp_path.iterdir()] == ["file.json"]
    disk.make_private(tmp_path / "deep" / "er")
    assert (tmp_path / "deep" / "er").is_dir()


def test_nobody_waits_while_another_set_is_read(places, monkeypatch):
    small = labels.create("Small", by="lt").folder
    large = labels.create("Large", by="lt").folder
    is_reading, may_go_on = threading.Event(), threading.Event()

    def read(folder, read=files.read_about):
        if folder == large:
            is_reading.set()
            assert may_go_on.wait(60)
        return read(folder)

    monkeypatch.setattr(files, "read_about", read)
    monkeypatch.setattr("visualizair.labels.places._known", {})
    others = threading.Thread(target=labels.open, args=("large",))
    others.start()
    try:
        assert is_reading.wait(60)
        found = []
        mine = threading.Thread(target=lambda: found.append(labels.open("small")), daemon=True)
        mine.start()
        mine.join(30)
        assert [one.folder for one in found] == [small]
    finally:
        may_go_on.set()
        others.join()


def test_a_disk_that_is_full_does_not_block_the_name_of_a_new_set(places, monkeypatch):
    def full(file, text, write=labels_places.write_text):
        write(file, "")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(labels_places, "write_text", full)
    with pytest.raises(labels.NotSaved, match="could not be created: No space left") as failed:
        labels.create("Second", by="lt")
    assert isinstance(failed.value.__cause__, OSError)
    assert not list(labels.folder().iterdir()) and labels.sets() == {}
    monkeypatch.undo()
    monkeypatch.setenv("XDG_DATA_HOME", str(places / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(places / "data"))
    assert labels.create("Second", by="lt").name == "second"
    assert [file.name for file in labels.folder().iterdir()] == ["second"]
