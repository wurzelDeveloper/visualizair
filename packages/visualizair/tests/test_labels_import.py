"""Labels that were made elsewhere, as CSV, Parquet or a table."""

import datetime as dt
import gzip
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import T0
from label_lines import ids, recording

import visualizair as vz
from visualizair import labels
from visualizair.labels import LabelError


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    flights = [
        ("aa0001", 0, 30, "AAA1"),
        ("aa0001", 60, 30, "AAA2"),
        ("bb0002", 0, 90, "BBB1"),
        ("cc0003", 5, 40, "CCC1"),
    ]
    return recording(tmp_path_factory.mktemp("import"), flights)


@pytest.fixture
def rules(tmp_path):
    return labels.create("Rules", folder=tmp_path, by="lt")


def at(minutes):
    return T0 + dt.timedelta(minutes=minutes)


def row(aircraft, start, minutes, label, **more):
    return {
        "icao24": aircraft,
        "start_time": at(start),
        "end_time": at(start + minutes),
        "label": label,
        **more,
    }


ROWS = [
    row("AA0001", 0, 30, "VFR"),
    row("aa0001", 60, 30, "IFR"),
    row("bb0002", 0, 90, "VFR"),
    row("ff0009", 0, 9, "VFR"),
]


def csv(path, rows, **format):
    lines = [",".join(rows[0])]
    lines += [",".join("" if cell is None else str(cell) for cell in line.values()) for line in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def values(found, ds, column="rules"):
    names = {id: key for key, id in ids(ds).items()}
    return {names[r["flight_id"]]: r["value"] for r in found.table(column, ds).arrow.to_pylist()}


WANTED = {("aa0001", 0): "vfr", ("aa0001", 1): "ifr", ("bb0002", 0): "vfr"}


def test_a_table_is_imported_once(rules, ds):
    report = rules.import_labels(
        pa.Table.from_pylist(ROWS), {"label": "Rules"}, by="ab", source="old table", ds=ds
    )
    assert (report.rows, report.new, report.known, report.left_out) == (4, 4, 0, {})
    assert report.labels == {"rules": {"vfr": 3, "ifr": 1}}
    assert report.matches["rules"].no_flight == 1 and report.matches["rules"].agreement == {"one": 3}
    assert values(rules, ds) == WANTED and rules.people == {"ab": 4}
    column = rules.columns["rules"]
    assert (column.kind, column.titles()) == ("choice", {"ifr": "IFR", "vfr": "VFR"})
    entry = rules.history(ds, ids(ds)["aa0001", 0])[0]
    assert (entry["how"], entry["seen"], entry["from"], entry["by"]) == ("import", None, "old table", "ab")
    version = rules.version
    again = rules.import_labels(pa.Table.from_pylist(ROWS), {"label": "rules"}, by="ab", source="old table")
    assert (again.new, again.known, rules.version) == (0, 4, version)
    assert "4 rows, 0 new labels, 4 that were there already" in str(again)
    text = str(report)
    assert "rules: vfr 3, ifr 1" in text and "1 label finds no flight" in text


@pytest.mark.parametrize("form", ["parquet", "csv", "csv.gz", "seconds", "naive", "zone", "semicolon"])
def test_files_and_times_in_many_forms(rules, ds, tmp_path, form):
    file, rows, notes = tmp_path / "in.csv", [dict(r) for r in ROWS], []
    if form == "parquet":
        pq.write_table(pa.Table.from_pylist(rows), file := tmp_path / "in.parquet")
    else:
        for r in rows:
            for name in ("start_time", "end_time"):
                time = r[name]
                if form == "seconds":
                    r[name] = time.timestamp()
                elif form == "naive":
                    r[name], notes = time.strftime("%Y-%m-%d %H:%M:%S"), ["read as UTC"]
                elif form == "zone":
                    r[name] = time.astimezone(dt.timezone(dt.timedelta(hours=2))).isoformat()
        csv(file, rows)
        if form == "csv.gz":
            (tmp_path / "in.csv.gz").write_bytes(gzip.compress(file.read_bytes()))
            file = tmp_path / "in.csv.gz"
        if form == "semicolon":
            file.write_bytes(b"\xef\xbb\xbf" + file.read_bytes().replace(b",", b";").replace(b"\n", b"\r\n"))
    report = rules.import_labels(file, {"label": "Rules"}, by="ab")
    assert report.new == 4 and values(rules, ds) == WANTED
    assert all(any(note in text for text in report.notes) for note in notes) and len(report.notes) == len(
        notes
    )
    assert rules.history(ds, ids(ds)["aa0001", 0])[0]["from"] == file.name


def test_every_kind_of_column_is_recognised(rules, ds, tmp_path):
    more = {"yes": True, "number": 4.5, "text": "x" * 100, "list": ["S", "N"], "whole": 3, "empty": None}
    for name, rows in (("p", [row("aa0001", 0, 30, "VFR", **more)]), ("c", None)):
        if rows:
            pq.write_table(pa.Table.from_pylist(rows), file := tmp_path / "in.parquet")
        else:
            as_text = {**more, "yes": "Yes", "list": '"[""S"", ""N""]"'}
            file = csv(tmp_path / "in.csv", [row("aa0001", 0, 30, "VFR", **as_text)])
        found = labels.create(name, folder=tmp_path, by="lt")
        report = found.import_labels(file, {name: name for name in ("label", *more)}, by="ab")
        kinds = {column.id: column.kind for column in found.columns.values()}
        assert kinds == {
            **{"label": "choice", "yes": "yesno", "number": "number", "text": "text", "list": "choices"},
            **{"whole": "number", "empty": "text"},
        }
        (wide,) = found.wide(ds).to_pylist()
        assert (wide["yes"], wide["number"], wide["list"], wide["whole"]) == (True, 4.5, ["s", "n"], 3.0)
        assert wide["text"] == "x" * 100 and wide["empty"] is None and found.columns["list"].ordered
        assert report.left_out == {"empty: nothing in the column": 1}


def test_a_correction_stays_when_the_file_is_imported_again(rules, ds):
    one, two = ids(ds)["aa0001", 0], ids(ds)["aa0001", 1]
    table = pa.Table.from_pylist(ROWS)
    rules.import_labels(table, {"label": "Rules"}, by="ab")
    rules.set(ds, one, "rules", "ifr", by="ab")
    assert rules.import_labels(table, {"label": "Rules"}, by="ab").new == 0
    assert values(rules, ds)["aa0001", 0] == "ifr"
    # The file has changed too. Without a time nobody can say that it is newer than what was said here.
    changed = [ROWS[0] | {"label": "Other"}, ROWS[1] | {"label": "Other"}, *ROWS[2:]]
    report = rules.import_labels(pa.Table.from_pylist(changed), {"label": "Rules"}, by="ab")
    assert (report.new, report.known) == (1, 2)
    assert "rules: labels that the same person has given here for this flight, which stay" in report.left_out
    assert values(rules, ds) == WANTED | {("aa0001", 0): "ifr", ("aa0001", 1): "other"}
    # And back: a third line, because the one of the first import is older.
    report = rules.import_labels(pa.Table.from_pylist(ROWS[1:]), {"label": "Rules"}, by="ab")
    assert report.new == 1 and values(rules, ds)["aa0001", 1] == "ifr"
    assert len(rules.history(ds, two)) == 3


def test_the_time_of_labelling_decides_if_the_file_has_one(rules, ds):
    def table(*given):
        return pa.Table.from_pylist([row("aa0001", 0, 30, label, when=when) for label, when in given])

    old, future = dt.datetime(2020, 1, 1, tzinfo=dt.UTC), dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    report = rules.import_labels(
        table(("VFR", old), ("IFR", None), ("Odd", old)), {"label": "Rules"}, by="ab", at="when"
    )
    assert report.new == 1 and values(rules, ds) == {("aa0001", 0): "odd"}  # the last row of the newest
    assert report.left_out == {"rules: the same flight again in the file, of which the last row counts": 2}
    one = ids(ds)["aa0001", 0]
    assert rules.history(ds, one)[0]["at"] == "2020-01-01T00:00:00.000Z"
    rules.set(ds, one, "rules", "vfr", by="ab")
    rules.import_labels(table(("IFR", old)), {"label": "Rules"}, by="ab", at="when")
    assert values(rules, ds) == {("aa0001", 0): "vfr"} and rules.labels == 3
    rules.import_labels(table(("Odd", future)), {"label": "Rules"}, by="ab", at="when")
    assert values(rules, ds) == {("aa0001", 0): "odd"}


def test_several_people_in_one_file(rules, ds, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    rows = [
        row("aa0001", 0, 30, label, who=who)
        for label, who in [("VFR", "Ann B."), ("IFR", "cd"), ("VFR", None)]
    ]
    table, version = pa.Table.from_pylist(rows), rules.version
    with pytest.raises(
        LabelError, match="1 names in the column 'who' cannot be short names, such as 'Ann B.'"
    ):
        rules.import_labels(table, {"label": "Rules"}, person="who")
    assert rules.version == version and not rules.columns
    labels.set_me("lt")
    report = rules.import_labels(table, {"label": "Rules"}, person="who", names={"Ann B.": "ann"})
    assert rules.people == {"ann": 1, "cd": 1} and report.left_out == {"rows without the name of a person": 1}
    assert rules.rows(ds, ids(ds)["aa0001", 0])[0]["agreement"] == "differ"
    assert rules.import_labels(table, {"label": "Rules"}, person="who", names={"Ann B.": "ann"}).new == 0


def test_labels_of_a_rule_are_no_opinion_of_a_person(rules, ds):
    table = pa.Table.from_pylist(ROWS)
    rules.import_labels(table, {"label": "Rules"}, by="ab", by_rule="speed rule v2")
    (first, *_) = rules.rows(ds, list(ids(ds).values()))
    assert (first["agreement"], first["people"], first["how"]) == ("rule", 0, "rule")
    entry = rules.history(ds, ids(ds)["aa0001", 0])[0]
    assert (entry["by"], entry["from"]) == ("ab", "speed rule v2")
    assert rules.import_labels(table, {"label": "Rules"}, by="ab", by_rule="speed rule v2").new == 0
    assert rules.import_labels(table, {"label": "Rules"}, by="ab", by_rule="another rule").new == 4
    rules.set(ds, ids(ds)["aa0001", 0], "rules", "ifr", by="ab", seen=["others"])
    ((now,),) = [rules.rows(ds, ids(ds)["aa0001", 0])]
    assert (now["value"], now["agreement"], now["people"], now["blind"]) == ("ifr", "one", 1, 0)


def test_rows_that_cannot_be_used_are_counted_by_reason(rules, ds):
    rows = [
        *(ROWS[0], ROWS[0] | {"start_time": None}, ROWS[0] | {"end_time": at(-5)}),
        *(
            row(None, 0, 30, "VFR"),
            row("", 0, 30, "VFR", callsign="CCC1"),
            row("40060", 0, 30, "VFR", callsign="CCC1"),
        ),
        *(ROWS[1] | {"label": None}, ROWS[2] | {"label": " "}, ROWS[3] | {"label": "y" * 81}),
    ]
    rows = [{"callsign": None, **r} for r in rows]
    rules.add_column("Rules", "choice", by="lt")
    report = rules.import_labels(pa.Table.from_pylist(rows), {"label": "rules"}, by="ab")
    assert report.left_out == {
        "rows without a start or end that can be read": 1,
        "rows that end before they start": 1,
        "rows without an aircraft address and without a callsign": 1,
        "rules: nothing in the column": 2,
        "rules: values longer than 80 characters in rules": 1,
        "rules: the same flight again in the file, of which the last row counts": 1,
    }
    assert (
        report.new == 2 and "1 rows have something in icao24 that is no aircraft address" in report.notes[0]
    )
    assert sum(report.left_out.values()) + report.new == len(rows)


def test_values_can_have_other_names_here(rules, ds):
    table = pa.Table.from_pylist(ROWS)
    rules.add_column("Rules", "choice", ["Visual"], by="lt")
    rules.import_labels(table, {"label": "Rules"}, by="ab", values={"VFR": "Visual", "IFR": "Instrument"})
    assert rules.columns["rules"].titles() == {"visual": "Visual", "instrument": "Instrument"}
    assert values(rules, ds)["aa0001", 0] == "visual"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda a: a | {"by": None}, "Say who has judged"),
        (lambda a: a | {"person": "who"}, "Say who has judged"),
        (lambda a: a | {"by_rule": "r", "person": "who"}, "not from both"),
        (lambda a: a | {"source": "/home/ann/labels.csv"}, "no path"),
        (lambda a: a | {"columns": {}}, "Say which column goes where"),
        (lambda a: a | {"columns": {"labl": "Rules"}}, "did you mean"),
        (lambda a: a | {"columns": {"label": "Rules", "icao24": "rules"}}, "Two columns of the file"),
        (lambda a: a | {"start": "begin"}, "has no column 'begin'"),
        (lambda a: a | {"labels": pa.table({"label": ["VFR"], "end": [T0]})}, "start of each flight"),
        (
            lambda a: a | {"labels": pa.table({"label": ["VFR"], "start": [T0], "end": [T0]})},
            "aircraft address or the callsign",
        ),
        (lambda a: a | {"labels": 5}, "cannot be imported"),
        (lambda a: a | {"labels": "nowhere.csv"}, "nowhere.csv"),
    ],
)
def test_what_is_wrong_stops_the_import_before_anything_is_written(rules, change, message):
    version = rules.version
    given = change({"labels": pa.Table.from_pylist(ROWS), "columns": {"label": "Rules"}, "by": "ab"})
    with pytest.raises(LabelError, match=message):
        rules.import_labels(given.pop("labels"), given.pop("columns"), **given)
    rules.refresh()
    assert rules.version == version


def test_a_broken_line_of_a_csv_file_stops_the_import(rules, tmp_path):
    file = csv(tmp_path / "in.csv", ROWS)
    file.write_text(file.read_text() + "aa0001,2026\n")
    with pytest.raises(LabelError, match="line 6: there are 2 values for 4 columns"):
        rules.import_labels(file, {"label": "Rules"}, by="ab")


def test_two_people_who_import_the_same_file_have_it_once_after_merging(rules, ds, tmp_path):
    copy = labels.create("Copy", folder=tmp_path, by="lt")
    (copy.folder / "labels.json").write_bytes((rules.folder / "labels.json").read_bytes())
    table = pa.Table.from_pylist(ROWS)
    for one in (rules, copy):
        one.import_labels(table, {"label": "Rules"}, by="ab", source="x")
    rules.merge(vz.labels.open(copy.folder))
    ((now,),) = [rules.rows(ds, ids(ds)["aa0001", 0])]
    assert (now["agreement"], now["people"], rules.labels) == ("one", 1, 4)
    assert (
        not json.loads(json.dumps(rules.info()))["problems"]
        or "have imported the same file" in rules.problems[0]
    )


def test_the_columns_of_an_export_of_labels_come_back(rules, ds, tmp_path):
    rules.import_labels(pa.Table.from_pylist(ROWS), {"label": "Rules"}, by="ab")
    wide = rules.wide(ds)
    con = ds.sql("SELECT 1").fetchall() and __import__("duckdb").connect()
    con.register("w", wide)
    con.register("f", ds.sql('SELECT flight_id, icao24, start, "end" FROM flights').to_arrow_table())
    pq.write_table(
        con.sql("SELECT * FROM w JOIN f USING (flight_id)").to_arrow_table(), tmp_path / "w.parquet"
    )
    other = labels.create("Other", folder=tmp_path, by="lt")
    assert other.import_labels(tmp_path / "w.parquet", {"rules": "Rules"}, by="ab").new == 3
    assert values(other, ds) == WANTED


def given(*texts):
    """A flight for each text."""
    return pa.Table.from_pylist([ROWS[number] | {"label": text} for number, text in enumerate(texts)])


@pytest.mark.parametrize("pair", [("A_B", "A-B"), ("a b", "A-B")])
def test_two_texts_never_become_one_value(rules, ds, pair):
    def refused(table, **more):
        version = rules.version
        with pytest.raises(LabelError, match="would be the same value .*Nothing was imported") as failed:
            rules.import_labels(table, {"label": "Rules"}, by="ab", **more)
        assert all(f'"{text}"' in str(failed.value) for text in pair)
        assert not rules.refresh() and rules.version == version

    refused(given(*pair))
    rules.add_column("Rules", "choice", [pair[1]], by="lt")
    refused(given(*pair))
    refused(given(pair[0]))  # it meets only the id of the value that is there
    # Either they mean the same, or not.
    report = rules.import_labels(given(*pair), {"label": "Rules"}, by="ab", values={pair[0]: pair[1]})
    assert report.labels == {"rules": {"a-b": 2}}
    report = rules.import_labels(given(*pair), {"label": "Rules"}, by="cd", values={pair[0]: "Other"})
    assert report.labels == {"rules": {"a-b": 1, "other": 1}}


def test_an_id_and_a_title_of_one_value_in_one_table_are_two_texts(rules):
    rules.add_column("Rules", "choice", ["A_B"], by="lt")
    assert rules.import_labels(given("a-b"), {"label": "Rules"}, by="ab").labels == {"rules": {"a-b": 1}}
    with pytest.raises(LabelError, match="would be the same value"):
        rules.import_labels(given("a-b", "A_B"), {"label": "Rules"}, by="ab")


def test_capitals_and_spaces_make_no_other_value(rules):
    report = rules.import_labels(given("Night VFR", "night  vfr"), {"label": "Rules"}, by="ab")
    assert report.labels == {"rules": {"night-vfr": 2}}


@pytest.mark.parametrize("form", ["text", "numbers"])
def test_minus_one_is_another_value_than_one(rules, ds, form):
    if form == "numbers":
        rules.add_column("Rules", "choice", ["1", "0", "-1"], by="lt")
        table = given(-1, 1, 0)
    else:
        table = given("-1", "1", "unknown")
    report = rules.import_labels(table, {"label": "Rules"}, by="ab")
    assert list(report.labels["rules"].values()) == [1, 1, 1]
    found, titles = values(rules, ds), rules.columns["rules"].titles()
    assert [titles[found[key]] for key in (("aa0001", 0), ("aa0001", 1))] == ["-1", "1"]


def test_a_table_can_be_imported_again_after_a_value_got_another_title(rules):
    rules.import_labels(given("Night flight"), {"label": "Rules"}, by="ab")
    rules.change_column("rules", "lt", values=[{"id": "night-flight", "title": "In the dark"}])
    again = rules.import_labels(given("Night flight"), {"label": "Rules"}, by="ab")
    assert (again.new, again.known) == (0, 1)


CUTS = [[(0, 30)], [(0, 44), (45, 45)], [(0, 90 / 7 * 6)], [(-30, 200)], [(80, 60)]]


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("before", [False, True], ids=["only then", "imported once before"])
def test_rows_that_are_cut_otherwise_never_undo_what_was_said_here(rules, ds, cut, before):
    """The usual case with an older tool: one flight here holds several of its rows, or the other way round."""

    def table(label):
        return pa.Table.from_pylist([row("bb0002", start, length, label) for start, length in cut])

    flight = ids(ds)["bb0002", 0]
    rules.add_column("Rules", "choice", ["VFR", "IFR"], by="lt")
    if before:
        rules.import_labels(table("Odd"), {"label": "Rules"}, by="ab")
    rules.set(ds, flight, "rules", "ifr", by="ab")
    stands = rules.rows(ds, flight)
    assert (stands[0]["value"], stands[0]["agreement"]) == ("ifr", "one")
    report = rules.import_labels(table("VFR"), {"label": "Rules"}, by="ab")
    assert rules.rows(ds, flight) == stands
    if report.new:
        assert (
            f"{report.new:,} new labels in rules share time with something that the same" in report.notes[-1]
        )
    assert report.new + sum(report.left_out.values()) == len(cut)
    version = rules.version
    assert (
        rules.import_labels(table("VFR"), {"label": "Rules"}, by="ab").new == 0 and rules.version == version
    )
    # What somebody else says is another opinion.
    rules.import_labels(pa.Table.from_pylist([row("bb0002", 0, 90, "VFR")]), {"label": "Rules"}, by="cd")
    assert rules.rows(ds, flight)[0]["agreement"] == "differ"


def test_a_row_for_two_flights_still_counts_for_the_one_that_nobody_has_corrected(rules, ds):
    one, two = ids(ds)["aa0001", 0], ids(ds)["aa0001", 1]
    rules.add_column("Rules", "choice", ["VFR", "IFR"], by="lt")
    rules.set(ds, one, "rules", "ifr", by="ab")
    whole = pa.Table.from_pylist([row("aa0001", 0, 90, "VFR")])
    assert rules.import_labels(whole, {"label": "Rules"}, by="ab").new == 1
    assert values(rules, ds) == {("aa0001", 0): "ifr", ("aa0001", 1): "vfr"}
    assert rules.rows(ds, two)[0]["carried"]


def test_a_decision_stays_decided_after_an_import(rules, ds):
    flight = ids(ds)["bb0002", 0]
    rules.add_column("Rules", "choice", ["VFR", "IFR"], by="lt")
    rules.set(ds, flight, "rules", "vfr", by="cd")
    rules.decide(ds, flight, "rules", "ifr", by="ab")
    table = pa.Table.from_pylist([row("bb0002", 0, 60, "VFR")])
    report = rules.import_labels(table, {"label": "Rules"}, by="ab")
    assert report.new == 0 and "which stay" in next(iter(report.left_out))
    assert rules.rows(ds, flight)[0]["agreement"] == "decided"
