"""Two copies of a label set become one, in whatever order."""

import json
import random

import pytest
from label_lines import column_line, label_line, random_set, value_line, write

from visualizair import labels
from visualizair.labels import LabelError
from visualizair.labels.labelset import LabelSet

BASE = [column_line(id="c", title="Rules"), value_line("vfr", id="v"), value_line("ifr", id="i", at=1)]


def seen(found):
    index = found._state.content.index
    lines = sorted(line.id for line in found._state.content.lines.values())
    every = {
        id: sorted((label.order, label.value, label.how) for label in of) if id != "route" else len(list(of))
        for id, of in index.items()
    }
    return found.columns, found.people, every, lines


def make(folder, files, **about):
    write(folder, files, **about)
    return labels.open(folder)


@pytest.mark.parametrize("seed", range(30))
def test_merging_both_ways_and_twice_gives_the_same(seed, tmp_path):
    r = random.Random(seed)
    lines = random_set(r, clean=seed % 2 == 0)
    parts = {"a": {}, "b": {}}
    for line in lines:
        for copy in r.choice(["a", "b", "ab"]):
            parts[copy].setdefault(r.choice(["lt.aaaaaa.jsonl", "ab.bbbbbb.jsonl"]), []).append(line)
    a, b = (make(tmp_path / name, files) for name, files in parts.items())
    try:
        a.merge(b)
    except LabelError as error:  # a line that says the kind can be missing in one copy only, but never differ
        raise AssertionError from error
    b.merge(a)
    assert seen(a) == seen(b)
    whole = make(tmp_path / "whole", {"lt.aaaaaa.jsonl": lines})
    assert seen(a) == seen(whole)
    before = {file: file.read_bytes() for file in a.folder.rglob("*") if file.is_file()}
    assert "Nothing new" in str(a.merge(b)) and "Nothing new" in str(b.merge(a))
    assert {file: file.read_bytes() for file in a.folder.rglob("*") if file.is_file()} == before


def test_the_report_says_what_came(tmp_path):
    a = make(tmp_path / "a", {"lt.aaaaaa.jsonl": [*BASE, label_line("vfr", id="1")]})
    others = [
        *(*BASE, value_line("vfr", id="v2", at=9, title="Visual"), column_line("n", "text", id="n")),
        *(
            value_line("odd", id="o", at=7),
            label_line("ifr", id="2", by="ab"),
            label_line("odd", id="3", by="cd"),
        ),
        {"id": "x", "at": "2026-01-01", "by": "ab", "type": "cut"},
    ]
    b = make(tmp_path / "b", {"ab.bbbbbb.jsonl": others})
    report = a.merge(str(b.folder))
    assert (report.labels, report.people) == ({"rules": 2}, {"ab": 1, "cd": 1})
    assert (report.columns, report.values, report.changes, report.others) == (["n"], ["rules: odd"], 3, 1)
    assert report.titles == ['rules: vfr is "Visual" there and "VFR" here']
    text = str(report)
    assert "2 new labels" in text and "from ab 1, cd 1" in text and "New values: rules: odd" in text
    assert a.columns["rules"].value("vfr").title == "Visual"
    assert (a.folder / "people" / "ab.bbbbbb.jsonl").exists()


def test_a_column_of_another_kind_needs_another_name(tmp_path):
    text = [column_line("rules", "text", id="t", by="ab"), label_line("Night", id="2", by="ab")]
    text.append(label_line("Day", id="3", by="ab", how="decision", over=["2"]))
    a = make(tmp_path / "a", {"lt.aaaaaa.jsonl": [*BASE, label_line("vfr", id="1")]})
    b = make(tmp_path / "b", {"ab.bbbbbb.jsonl": text})
    before = a.version
    with pytest.raises(LabelError, match='"rules" is of the kind choice here and text there'):
        a.merge(b)
    assert not a.refresh() and a.version == before
    for _ in range(2):
        a.merge(b, rename={"rules": "Rules text"})
        assert {id: column.labels for id, column in a.columns.items()} == {"rules": 1, "rules-text": 2}
    (decision, first) = sorted(a._state.content.index["rules-text"], key=lambda label: label.how)
    assert decision.over == (first.id,) and first.id != "2" and not a.problems
    with pytest.raises(LabelError, match='has no column "rule"'):
        a.merge(b, rename={"rule": "x"})


def test_another_set_needs_a_yes(tmp_path):
    a = make(tmp_path / "a", {"lt.aaaaaa.jsonl": BASE})
    b = make(
        tmp_path / "b",
        {"ab.bbbbbb.jsonl": [*BASE, label_line("vfr", id="1")]},
        id="another",
        title="Other set",
    )
    with pytest.raises(
        LabelError, match=r'"Other set" is no copy of "Set".*"Rules" \(1 labels\).*--other-set'
    ):
        a.merge(b)
    a.merge(b, other_set=True)
    assert a.labels == 1 and a.id != b.id
    with pytest.raises(LabelError, match="two names of the same"):
        a.merge(a.folder)


def test_exports_without_names_are_never_merged(tmp_path):
    a = make(tmp_path / "a", {"lt.aaaaaa.jsonl": BASE})
    b = make(tmp_path / "b", {"p1.export.jsonl": [*BASE, label_line("vfr", id="1", by="p1")]})
    about = json.loads((b.folder / "labels.json").read_text())
    (b.folder / "labels.json").write_text(json.dumps(about | {"anonymous": True}))
    b = LabelSet(b.folder)
    assert b.anonymous and not b.writable and b.labels == 1
    for into, source in ((a, b), (b, a)):
        with pytest.raises(LabelError, match="export without names"):
            into.merge(source, other_set=True)
    with pytest.raises(LabelError, match="nothing can be added"):
        b.add_column("New", "text", by="lt")
    assert b.labels == 1


def test_damaged_lines_of_the_other_copy_are_named(tmp_path):
    a = make(tmp_path / "a", {"lt.aaaaaa.jsonl": BASE})
    b = make(tmp_path / "b", {"lt.aaaaaa.jsonl": [*BASE, '{"id": "half', label_line("vfr", id="1")]})
    report = a.merge(b)
    assert a.labels == 1 and "In the other copy, people/lt.aaaaaa.jsonl, line 4: damaged" in report.notes[0]
    assert not a.problems
