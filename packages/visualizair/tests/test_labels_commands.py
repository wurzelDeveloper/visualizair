"""``visualizair labels``: the same as in Python, from the terminal."""

import csv
import shutil

import pyarrow.parquet as pq
import pytest
from conftest import T0
from label_lines import ids, recording

from visualizair import cli, labels


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    flights = [("aa0001", 0, 30, "AAA1"), ("aa0001", 60, 30, "AAA2"), ("bb0002", 0, 90, "BBB1")]
    return recording(tmp_path_factory.mktemp("commands"), flights)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """``run("new", "Title")``: the code and what was printed."""
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "data"))

    def command(*arguments):
        code = cli.main(["labels", *map(str, arguments)])
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    yield command
    labels.use_folders([])


@pytest.fixture
def table(tmp_path):
    lines = ["icao24,start,end,label,who,when"]
    for aircraft, minute, length, label, who in [
        ("aa0001", 0, 30, "VFR", "Ann B"),
        ("aa0001", 60, 30, "IFR", "cd"),
    ]:
        begin = T0.timestamp() + minute * 60
        lines.append(f"{aircraft},{begin},{begin + length * 60},{label},{who},2026-05-02")
    lines.append(f"ff0009,{T0.timestamp()},{T0.timestamp() + 60},invalid,cd,2026-05-02")
    (tmp_path / "old.csv").write_text("\n".join(lines) + "\n")
    return tmp_path / "old.csv"


def test_from_nothing_to_a_table(run, ds, table, tmp_path):
    code, text = run("list")
    assert code == 0 and "Create one with: visualizair labels new TITLE" in text
    assert f"copy it into {labels.folder()}\n" in text
    assert run("me")[1].startswith("You have no short name yet")
    code, text = run("new", "EDDH rules")
    assert code == 2 and "Say who labels" in text and "visualizair labels me NAME" in text
    assert run("me", "LT") == (0, "You label as lt.\n") and run("me")[1] == "You label as lt.\n"
    code, text = run("new", "EDDH rules")
    assert code == 0 and "Created the label set eddh-rules in " in text
    code, text = run("column", "eddh-rules", "Flight rules", "--value", "VFR", "--value", "IFR")
    assert (
        code == 0
        and "labels.eddh-rules.flight-rules  Flight rules (choice), 0 labels" in text
        and "    ifr  IFR" in text
    )
    code, text = run(
        "import",
        "eddh-rules",
        table,
        ds.path,
        "--column",
        "label=Flight rules",
        "--by",
        "ab",
        "--value",
        "invalid=nonsense",
    )
    assert code == 0 and "3 rows, 3 new labels, 0 that were there already" in text
    assert all(part in text for part in ("ifr 1", "nonsense 1", "vfr 1"))
    assert "flights by agreement: one 2" in text and "1 label finds no flight in this recording" in text
    code, text = run("info", "eddh-rules", ds.path)
    assert (
        code == 0
        and "People: ab 3" in text
        and "    nonsense  nonsense  1" in text
        and "Flights by agreement: one 2" in text
    )
    assert "Problems" not in text and "Flights by agreement" not in run("info", "eddh-rules")[1]
    for name in ("out.csv", "out.parquet"):
        code, text = run("export", "eddh-rules", ds.path, "--out", tmp_path / name)
        assert code == 0 and "2 flights with a label" in text
    with (tmp_path / "out.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["flight_rules"] for row in rows] == ["vfr", "ifr"] and rows[0][
        "flight_rules_agreement"
    ] == "one"
    assert pq.read_table(tmp_path / "out.parquet")["flight_id"].to_pylist() == [
        ids(ds)["aa0001", 0],
        ids(ds)["aa0001", 1],
    ]
    assert run("export", "eddh-rules", ds.path, "--out", tmp_path / "out.csv")[0] == 2
    assert run("export", "eddh-rules", ds.path, "--out", tmp_path / "out.csv", "--overwrite")[0] == 0
    assert "must end with .csv" in run("export", "eddh-rules", ds.path, "--out", tmp_path / "out.txt")[1]
    code, text = run("list")
    assert "eddh-rules  EDDH rules, 3 labels" in text and "labels.eddh-rules.flight-rules" in text


def test_changing_a_column(run):
    run("new", "Set", "--by", "lt")
    run(
        "column",
        "set",
        "Route",
        "--kind",
        "choices",
        "--ordered",
        "--value",
        "N",
        "--value",
        "E",
        "--by",
        "lt",
    )
    code, text = run(
        "column", "set", "route", "--value", "S", "--retire", "E", "--title", "Way", "--by", "lt"
    )
    assert (
        code == 0
        and "Way (choices, ordered), 0 labels" in text
        and "e  E (retired)" in text
        and "s  S" in text
    )
    assert "Way (choices, ordered, hidden)" in run("column", "set", "route", "--hide", "--by", "lt")[1]
    assert "hidden" not in run("column", "set", "route", "--no-hide", "--by", "lt")[1]
    assert "never changes" in run("column", "set", "route", "--kind", "text", "--by", "lt")[1]
    assert "no value 'x'" in run("column", "set", "route", "--retire", "x", "--by", "lt")[1]
    assert (
        "nothing of it can be changed. It has: route"
        in run("column", "set", "rout", "--hide", "--by", "lt")[1]
    )


def test_people_and_rules_in_a_file(run, table):
    run("new", "Set", "--by", "lt")
    arguments = ("import", "set", table, "--column", "label=Rules", "--at", "when")
    assert "Say who has judged" in run(*arguments)[1]
    code, text = run(*arguments, "--person", "who")
    assert code == 2 and "--person-name" in text and "Ann B" in text
    run("me", "lt")
    assert run(*arguments, "--person", "who", "--person-name", "Ann B=ann")[0] == 0
    assert "People: cd 2, ann 1" in run("info", "set")[1]
    assert "3 new labels" in run(*arguments, "--by-rule", "speed")[1]
    with pytest.raises(SystemExit):
        run("import", "set", table, "--column", "label", "--by", "lt")


def test_merging_two_folders(run, table, tmp_path):
    for place in ("here", "there"):
        run("new", "Set", "--folder", tmp_path / place, "--by", "lt")
        run("import", tmp_path / place / "set", table, "--column", "label=Rules", "--by", "ab")
    code, text = run("merge", tmp_path / "there" / "set", tmp_path / "here" / "set")
    assert code == 2 and "is no copy of" in text and "--other-set" in text
    code, text = run(
        "merge",
        tmp_path / "there" / "set",
        "set",
        "--other-set",
        "--labels-from",
        tmp_path / "here",
        "--rename",
        "rules=Old rules",
    )
    assert code == 0 and "3 new labels" in text and "New columns: old-rules" in text
    assert (
        "Nothing new"
        in run(
            "merge",
            tmp_path / "there" / "set",
            "set",
            "--other-set",
            "--labels-from",
            tmp_path / "here",
            "--rename",
            "rules=Old rules",
        )[1]
    )


def test_what_is_wrong_with_a_set_is_shown(run):
    run("new", "Set", "--by", "lt")
    folder = labels.open("set").folder
    (folder / "people" / "ab.aaaaaa.jsonl").write_text("damaged\n")
    assert "Note: people/ab.aaaaaa.jsonl, line 1: damaged" in run("list")[1]
    assert "Problems:\n  people/ab.aaaaaa.jsonl, line 1: damaged" in run("info", "set")[1]
    code, text = run("info", "sett")
    assert code == 2 and 'did you mean "set"' in text


def test_a_text_that_a_spreadsheet_would_run_is_made_harmless(run, ds, tmp_path):
    run("new", "Set", "--by", "lt")
    made = labels.open("set")
    made.add_column("Remark", "text", by="lt")
    made.set(ds, ids(ds)["bb0002", 0], "remark", "=1+1", by="lt")
    run("export", "set", ds.path, "--out", tmp_path / "out.csv")
    assert ",'=1+1," in (tmp_path / "out.csv").read_text()


def test_the_heading_is_made_harmless_too(run, ds, tmp_path, monkeypatch):
    """No column can have such an id today, but the heading must not depend on that."""
    run("new", "Set", "--by", "lt")
    made = labels.open("set")
    made.add_column("Remark", "text", by="lt")
    made.set(ds, ids(ds)["bb0002", 0], "remark", "x", by="lt")
    wide = made.wide(ds)
    odd = wide.rename_columns(["=1+1" if name == "remark" else name for name in wide.column_names])
    monkeypatch.setattr(type(made), "wide", lambda *_: odd)
    run("export", "set", ds.path, "--out", tmp_path / "out.csv")
    assert (tmp_path / "out.csv").read_text().startswith("flight_id,'=1+1,")


def test_somebody_who_has_received_a_set_is_told_to_copy_it(run, tmp_path):
    run("new", "Day rules", "--folder", tmp_path / "mail", "--by", "ab")
    received = tmp_path / "mail" / "day-rules"
    for _ in range(2):  # without any set here, and with another one
        code, text = run("merge", received, "day-rules")
        assert code == 2 and f"copy its folder to {labels.folder() / 'day-rules'}" in text
        assert "labels new" not in text
        run("new", "Mine", "--by", "ab")
    shutil.copytree(received, labels.folder() / "day-rules")
    assert "Nothing new" in run("merge", received, "day-rules")[1]
    # Now it is only a slip of the pen.
    assert 'did you mean "day-rules"' in run("merge", received, "day-rulez")[1]
    assert "no label set" in run("merge", tmp_path / "nowhere", "day-rulez")[1]
