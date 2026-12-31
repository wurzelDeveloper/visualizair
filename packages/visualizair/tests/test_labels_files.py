"""The files of a label set: whatever happens to them, the lines that are left mean the same, and nothing is lost."""

import json
import os
import random
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from contextlib import contextmanager
from types import SimpleNamespace

import conftest
import pyarrow as pa
import pytest
from label_lines import T0_MS, column_line, label_line, random_set, value_line, write

import visualizair as vz
from visualizair.labels import files
from visualizair.labels.content import content_of, with_lines
from visualizair.labels.labelset import LabelSet
from visualizair.labels.model import id_of, read_line


@pytest.fixture
def ds(sample_path):
    return vz.open(sample_path)


def meaning(found):
    """Everything that somebody can see of a content, without the order in which it was read."""
    index = {
        id: sorted((label.order, label.subject, repr(label.value), label.how, label.over) for label in labels)
        for id, labels in found.index.items()
    }
    lines = sorted(line.text for line in found.lines.values())
    others = sorted(line.text for line in found.others)
    return (
        found.columns,
        index,
        lines,
        others,
        sorted(line.id for line in found.unused),
        found.problems,
        found.newest,
    )


def as_lines(given):
    return [read_line(json.dumps(line)) for line in given]


@pytest.mark.parametrize("seed", range(60))
def test_order_and_copies_of_lines_do_not_matter(seed):
    r = random.Random(seed)
    lines = random_set(r)
    whole = meaning(content_of(as_lines(lines)))
    for _ in range(4):
        shuffled = lines + r.sample(lines, r.randrange(len(lines)))
        r.shuffle(shuffled)
        assert meaning(content_of(as_lines(shuffled))) == whole


@pytest.mark.parametrize("seed", range(60))
def test_reading_bit_by_bit_gives_the_same_as_reading_at_once(seed):
    r, clean = random.Random(seed), seed % 2 == 0
    lines = random_set(r, clean=clean)
    if clean:  # as it is when people label: first the columns, then their labels
        lines = [*lines[:7], *r.sample(lines[7:], len(lines) - 7)]
    else:
        r.shuffle(lines)
    lines = as_lines(lines)
    known, read = content_of(()), []
    while len(read) < len(lines):
        new = lines[len(read) : len(read) + r.choice([1, 1, 2, 5, 20])]
        read += new
        before = meaning(known)
        grown = with_lines(known, new)
        assert meaning(known) == before  # whoever reads the old one is not disturbed
        assert grown or not clean
        known = grown[0] if grown else content_of(read)
        assert meaning(known) == meaning(content_of(read))
        if grown:
            added = {label.id for labels in grown[1].values() for label in labels}
            now = {label.id for index in known.index.values() for label in index}
            earlier = {entry[0][1] for labels in before[1].values() for entry in labels}
            assert added == now - earlier


@pytest.mark.parametrize("seed", range(25))
def test_a_set_is_the_same_however_its_lines_lie_in_files(seed, tmp_path):
    r = random.Random(seed)
    lines = random_set(r)
    write(tmp_path / "one", {"lt.aaaaaa.jsonl": lines})
    whole = vz.labels.open(tmp_path / "one")
    names = ["lt.aaaaaa.jsonl", "ab.bbbbbb.jsonl", "ab.bbbbbb (conflicted copy).jsonl", "Kopie von lt.jsonl"]
    parts = {name: [] for name in names}
    for line in lines:
        for name in r.sample(names, r.choice([1, 1, 2])):
            parts[name].append(line)
    for part in parts.values():
        r.shuffle(part)
    write(tmp_path / "many", parts)
    many = vz.labels.open(tmp_path / "many")
    assert meaning(many._state.content) == meaning(whole._state.content)
    assert (many.columns, many.labels, many.people) == (whole.columns, whole.labels, whole.people)


@pytest.mark.parametrize("seed", range(25))
def test_a_file_that_ends_anywhere_costs_at_most_its_last_line(seed, tmp_path):
    r = random.Random(seed)
    lines = [column_line(id="c"), value_line("vfr", id="v")]
    lines += [label_line("vfr", id=f"l{n}", at=n, note="ä€😀" * r.randrange(3)) for n in range(8)]
    whole = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines).encode()
    cut = r.randrange(len(whole) + 1)
    write(tmp_path / "set", {})
    file = tmp_path / "set" / "people" / "lt.aaaaaa.jsonl"
    file.write_bytes(whole[:cut])
    found = vz.labels.open(tmp_path / "set")
    ends = [i for i, sign in enumerate(whole) if sign == 10]
    assert len(found._state.content.lines) == sum(end <= cut for end in ends)  # its line break may be missing
    is_cut = cut not in ends and cut - 1 not in ends and cut > 0
    assert any("the last line is cut off" in text for text in found.problems) == is_cut
    # Whoever goes on writing does not put his line behind the piece.
    with files.writing():
        files.append(file, [json.dumps(label_line("vfr", id="new", at=99))])
    assert "new" in vz.labels.open(tmp_path / "set")._state.content.lines
    assert any("damaged" in text for text in found.problems) == is_cut
    # The rest of a copy arrives later, in the place of what was written meanwhile.
    file.write_bytes(whole)
    assert found.refresh() and len(found._state.content.lines) == 10
    (problem,) = found.problems
    assert "1 line that was here before is missing" in problem


@pytest.mark.parametrize("is_removed", [False, True])
def test_an_older_file_in_the_place_of_a_newer_one_is_noticed(tmp_path, is_removed):
    lines = [column_line(id="c"), value_line("vfr", id="v")]
    lines += [label_line("vfr", id=f"l{n}", at=n) for n in range(4)]
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": lines})
    file = tmp_path / "set" / "people" / "lt.aaaaaa.jsonl"
    whole, found = file.read_bytes(), vz.labels.open(tmp_path / "set")
    assert found.labels == 4 and not found.problems
    if is_removed:
        file.unlink()
    else:
        file.write_bytes(b"".join(whole.splitlines(keepends=True)[:-3]))
    assert found.refresh() and found.labels == (0 if is_removed else 1)
    missing = 6 if is_removed else 3
    assert found.problems[0].startswith(
        f"people/lt.aaaaaa.jsonl: {missing} lines that were here before are missing"
    )
    # It stays so until they are there again, under whatever name.
    if not is_removed:
        with files.writing():
            files.append(file, [json.dumps(label_line("vfr", id="new", at=99))])
        assert found.refresh() and len(found.problems) == 1
    (tmp_path / "set" / "people" / "copy.jsonl").write_bytes(whole)
    assert found.refresh() and found.labels >= 4 and not found.problems


def test_damaged_lines_are_named_by_number_and_not_shown(tmp_path):
    good = [column_line(id="c"), value_line("vfr", id="v"), label_line("vfr", id="l")]
    bad = [
        '{"id": "secret',
        "secret",
        "[1]",
        '{"id": "x", "at": "secret", "by": "lt"}',
        '{"id":"x","at":NaN,"by":"lt"}',
    ]
    bad += [
        json.dumps(label_line("vfr", id="y") | {"by": "Not A Name"}),
        json.dumps(column_line(id="") | {"id": 5}),
    ]
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": [good[0], "", *bad, "  ", *good[1:]]})
    found = vz.labels.open(tmp_path / "set")
    assert found.labels == 1 and len(found.problems) == 1
    assert "people/lt.aaaaaa.jsonl, lines 3, 4, 5, 6, 7 and 2 more: damaged" in found.problems[0]
    assert "secret" not in found.problems[0]


def test_line_ends_of_windows_and_a_byte_order_mark_do_no_harm(tmp_path):
    write(tmp_path / "set", {})
    lines = [column_line(id="c"), value_line("vfr", id="v"), label_line("vfr", id="l")]
    text = "".join(json.dumps(line) + "\r\n" for line in lines)
    (tmp_path / "set" / "people" / "lt.aaaaaa.jsonl").write_bytes(b"\xef\xbb\xbf" + text.encode())
    found = vz.labels.open(tmp_path / "set")
    assert (found.labels, found.problems) == (1, [])


def test_what_does_not_count_is_kept_and_named(tmp_path):
    lines = [
        *(column_line(id="c"), value_line("vfr", id="v"), column_line("n", "number", id="c2")),
        *(label_line("vfr", id="1", column="nobody"), label_line("nobody", id="2"), label_line(5, id="3")),
        *(label_line("vfr", id="4", how="guess"), label_line("vfr", id="5", how="decision", over=5)),
        *(label_line("vfr", id="6", start=9, end=1), label_line(True, id="7", column="n")),
        *(label_line("vfr", id="8", type="cut"), label_line("vfr", id="9", at=1), label_line(None, id="9")),
        {
            "id": "f",
            "at": "2199-01-01T00:00:00Z",
            "by": "lt",
            "type": "value",
            "column": "rules",
            "value": "ifr",
        },
    ]
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": lines})
    found = vz.labels.open(tmp_path / "set")
    text = "\n".join(found.problems)
    for part in (
        'in the column "nobody", which nobody has made',
        '1 label in the column "rules" has a value that nobody has made',
        '1 label in the column "rules" has a value of another kind',
        '1 label in the column "n" has a value of another kind',
        '1 label says "guess" about how it was given',
        "is a decision that does not say over what",
        "does not say which flight it is about",
        "1 line is of a kind that this version does not know (cut). It is kept and does not count",
        "1 id stands for different lines",
        "1 line is from the future",
    ):
        assert part in text, part
    assert len(found.problems) == 10 and found.labels == 1
    assert found.columns["rules"].value("ifr").title == "ifr"
    with files.writing():
        more = [
            label_line(value, id=f"m{n}", column=column, how=how)
            for n, (value, column, how) in enumerate(
                [("vfr", "nobody", "hand"), (5, "rules", "hand"), ("vfr", "rules", "guess")]
            )
        ]
        more.append(label_line("vfr", id="m9", type="cut"))
        files.append(found.folder / "people" / "ab.aaaaaa.jsonl", [json.dumps(line) for line in more])
    found.refresh()
    text = "\n".join(found.problems)
    for part in (
        '2 labels are in the column "nobody"',
        '2 labels in the column "rules" have a value of another kind. They are kept and do not count.',
        '2 labels say "guess" about how they were given',
        "2 lines are of a kind that this version does not know (cut). They are kept",
    ):
        assert part in text, part
    assert "[" not in text and "|" not in text
    # Somebody defines the column that was missing: its labels count now.
    with files.writing():
        new = [column_line("nobody", id="n", at=5), value_line("vfr", "nobody", id="nv", at=6)]
        files.append(found.folder / "people" / "ab.bbbbbb.jsonl", [json.dumps(line) for line in new])
    assert found.refresh() and found.labels == 3 and "nobody" not in "\n".join(found.problems[:2]).split('"')


def test_the_earlier_one_counts_if_one_id_has_different_lines():
    one, two = label_line("vfr", id="x", at=5), label_line("ifr", id="x", at=4)
    base = [column_line(id="c"), value_line("vfr", id="v"), value_line("ifr", id="i", at=1)]
    for lines in ([one, two], [two, one]):
        ((label,),) = [list(index) for index in content_of(as_lines([*base, *lines])).index.values()]
        assert label.value == "ifr"
    # Other spaces and another order of the same content are no difference.
    turned = json.dumps(dict(reversed(one.items())), indent=1).replace("\n", " ")
    found = content_of([*as_lines(base), read_line(json.dumps(one)), read_line(turned)])
    assert not found.others and not found.problems


def test_the_kind_never_changes_and_the_newest_line_counts_for_each_property():
    lines = [
        column_line(id="b", at=5, title="Later", hidden=True) | {"kind": "text"},
        column_line(id="a", at=1, title="First", description="What", unit=""),
        column_line(id="d", at=9, by="ab", description="Why") | {"kind": 7},
        value_line("vfr", id="v1", at=2, color="red"),
        value_line("ifr", id="v2", at=3),
        value_line("vfr", id="v3", at=8, by="ab", title="Visual"),
        {
            "id": "v4",
            "at": "2030-01-01",
            "by": "ab",
            "type": "value",
            "column": "rules",
            "value": "ifr",
            "retired": True,
        },
        value_line("vfr", id="v5", at=9, title="  ") | {"color": 5},
    ]
    column = content_of(as_lines(lines)).columns["rules"]
    assert (column.title, column.description, column.kind, column.hidden) == ("Later", "Why", "choice", True)
    assert [(v.id, v.title, v.color, v.retired) for v in column.values] == [
        ("vfr", "Visual", "red", False),
        ("ifr", "IFR", None, True),
    ]


@pytest.mark.parametrize(
    ("title", "id"),
    [
        *(("Flight rules", "flight-rules"), ("  VFR ", "vfr"), ("Größe über_ALLES", "groesse-ueber-alles")),
        *(("-1", None), ("1 -1", "1-1"), ("- x", "x")),
        *(("a--b", "a-b"), ("x" * 61, None), ("C+", None), ("C#", None), ("航线", None), ("...", None)),
    ],
)
def test_ids_are_made_of_titles(title, id):
    made = id_of(title)
    assert made == id if id else len(made) >= 6 and made[-6:].isalnum() and "_" not in made
    assert (
        made.isascii() and made == made.strip("-") and made == id_of(title.upper() if id is None else title)
    )
    assert id_of("C+") != id_of("C#") and id_of("-1") != id_of("1") == "1"


def test_a_label_set_of_a_newer_version_is_not_opened(tmp_path):
    write(tmp_path / "set", {})
    about = tmp_path / "set" / "labels.json"
    about.write_text(json.dumps(json.loads(about.read_text()) | {"version": 2}))
    with pytest.raises(vz.labels.LabelError, match="newer version"):
        vz.labels.open(tmp_path / "set")
    vz.labels.use_folders([tmp_path])
    try:
        assert vz.labels.sets() == {} and "newer version" in vz.labels.problems()[0]
    finally:
        vz.labels.use_folders([])


@pytest.mark.parametrize("text", ["", "<<<<<<< HEAD", "[]", '{"format": "other"}', None])
def test_a_damaged_about_file_does_not_close_the_set(tmp_path, text):
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": [column_line(id="c", title="Rules")]})
    about = tmp_path / "set" / "labels.json"
    about.unlink() if text is None else about.write_text(text)
    found = vz.labels.open(tmp_path / "set")
    assert found.title == "set" and list(found.columns) == ["rules"]
    assert "labels.json cannot be read" in found.problems[0]


# --- Writing ----------------------------------------------------------------------------------------------------

WRITER = """
import sys
import visualizair as vz
folder, ds, person, first, number = sys.argv[1:]
labels, ds = vz.labels.open(folder), vz.open(ds)
ids = ds.sql("SELECT flight_id FROM flights ORDER BY 1").fetchall()
print("ready", flush=True)
sys.stdin.readline()
for i in range(int(number)):
    change = labels.set(ds, ids[i % len(ids)][0], "rules", "vfr" if i % 2 else "ifr", by=person, note=f"{first}-{i}")
    print(i, flush=True)
"""


def start(folder, ds, person, first, number):
    command = [sys.executable, "-c", textwrap.dedent(WRITER), *map(str, (folder, ds, person, first, number))]
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


@pytest.fixture
def rules(tmp_path):
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": [column_line(id="c"), value_line("vfr", id="v")]})
    found = vz.labels.open(tmp_path / "set")
    found.change_column("rules", "lt", values=["IFR"])
    return found


def test_several_programs_write_at_once_and_no_label_is_lost(rules, sample_path):
    writers = [start(rules.folder, sample_path, person, n, 40) for n, person in enumerate(["lt", "lt", "ab"])]
    for writer in writers:
        assert writer.stdout.readline() == "ready\n"
    for writer in writers:
        writer.stdin.write("\n")
        writer.stdin.flush()
    while any(writer.poll() is None for writer in writers):  # somebody reads all the time
        rules.refresh()
        assert not rules.problems
        time.sleep(0.01)
    for writer in writers:
        assert writer.returncode == 0 and len(writer.stdout.read().split()) == 40
        writer.stdin.close(), writer.stdout.close()
    rules.refresh()
    notes = [line.data["note"] for line in rules._state.content.lines.values() if line.type is None]
    assert sorted(notes) == sorted(f"{n}-{i}" for n in range(3) for i in range(40)) and not rules.problems
    # Each label is later than all that its writer had read, although all were written in the same moment.
    assert len({line.at for line in rules._state.content.lines.values()}) == 120 + 2
    assert (
        len(list((rules.folder / "people").iterdir())) == 3
    )  # one for each person on this computer, and the first
    assert LabelSet(rules.folder).people == rules.people == {"ab": 40, "lt": 80}


def test_a_program_that_is_killed_while_writing_loses_nothing_that_it_has_confirmed(rules, sample_path):
    for number in range(3):
        writer = start(rules.folder, sample_path, "ab", number, 100_000)
        assert writer.stdout.readline() == "ready\n"
        writer.stdin.write("\n")
        writer.stdin.flush()
        time.sleep(0.1 * number)
        for _ in range(5):
            confirmed = writer.stdout.readline()
        writer.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        rest = writer.stdout.read().split("\n")
        writer.wait()
        writer.stdin.close(), writer.stdout.close()
        confirmed = (
            max(int(confirmed), *(int(line) for line in rest[:-1])) if len(rest) > 1 else int(confirmed)
        )
        rules.refresh()
        notes = {line.data.get("note") for line in rules._state.content.lines.values()}
        assert {f"{number}-{i}" for i in range(confirmed + 1)} <= notes
        assert not [problem for problem in rules.problems if "cut off" not in problem]
    # The lock is free again.
    with files.writing():
        pass


def test_a_piece_of_a_line_becomes_a_line_of_its_own(rules, ds):
    file = next(file for file in (rules.folder / "people").iterdir() if "aaaaaa" not in file.name)
    with open(file, "ab") as stream:
        stream.write(b'{"id":"half","at":"2026')
    rules.refresh()
    assert "cut off" in rules.problems[0]
    rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    assert rules.labels == 1 and "line 2: damaged" in rules.problems[0] and len(rules.problems) == 1


def test_a_disk_that_is_full_leaves_no_half_action(rules, ds, monkeypatch):
    before = {file: file.read_bytes() for file in (rules.folder / "people").iterdir()}

    def full(opened, text, write=os.write):
        write(opened, bytes(text)[:50])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(files.os, "write", full)
    with pytest.raises(vz.labels.LabelError, match="not saved, because .* the disk is full"):
        rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    monkeypatch.undo()
    assert {file: file.read_bytes() for file in (rules.folder / "people").iterdir()} == before
    assert rules.set(ds, first_flight(ds), "rules", "vfr", by="lt").rows


def two_people(found, ds):
    """A file that holds the labels of two people, who are written into one file each."""
    begin = conftest.T0
    rows = [
        {"icao24": "3c0001", "start": begin, "end": begin, "is": "vfr", "who": who} for who in ("aa", "bb")
    ]
    return found.import_labels(pa.Table.from_pylist(rows), {"is": "rules"}, person="who")


def test_what_is_on_the_disk_counts_although_the_next_file_fails(rules, ds, monkeypatch):
    def failing(file, lines, append=files.append):
        if file.name.startswith("bb."):
            raise vz.labels.LabelError("full")
        return append(file, lines)

    monkeypatch.setattr(files, "append", failing)
    with pytest.raises(vz.labels.LabelError, match="full"):
        two_people(rules, ds)
    assert rules.people == {"aa": 1} and LabelSet(rules.folder).people == {"aa": 1}
    monkeypatch.undo()
    assert two_people(rules, ds).new == 1 and rules.people == {"aa": 1, "bb": 1}


@pytest.mark.parametrize("person", ["aa.", "bb."])
def test_somebody_else_writes_into_the_same_file_at_the_same_moment(rules, ds, monkeypatch, person):
    others = iter([json.dumps(label_line("ifr", id="other", by="cd"))])

    def with_others(file, lines, append=files.append):
        added = append(file, lines)
        if file.name.startswith(person):
            for line in others:
                append(file, [line])
        return added

    monkeypatch.setattr(files, "append", with_others)
    assert two_people(rules, ds).new == 2
    assert rules.people == {"aa": 1, "bb": 1, "cd": 1} == LabelSet(rules.folder).people


def test_nobody_goes_on_from_an_older_version_if_others_wrote_at_the_same_moment(rules, ds, monkeypatch):
    """The page puts the rows of a change into the table that it has, and would never hear of the other line."""
    assert rules.set(ds, first_flight(ds), "rules", "vfr", by="lt").before

    def with_others(file, lines, append=files.append):
        (file.parent / "cd.bbbbbb.jsonl").write_text(
            json.dumps(label_line("ifr", id="other", by="cd")) + "\n"
        )
        return append(file, lines)

    monkeypatch.setattr(files, "append", with_others)
    change = rules.set(ds, first_flight(ds), "rules", "ifr", by="lt")
    assert change.before == "" and change.version == rules.version and change.rows[0]["value"] == "ifr"
    assert rules.people == {"cd": 1, "lt": 2}


def test_after_a_line_from_the_future_new_ones_are_still_read_alone():
    lines = random_set(random.Random(1), 20)
    late = {**label_line("vfr", id="late"), "at": "2126-01-01T00:00:00Z"}
    before = content_of(as_lines([*lines, late]))
    new = [
        {**label_line("ifr", id=f"n{number}"), "at": f"2126-01-02T00:00:0{number}Z"} for number in range(3)
    ]
    grown, found = with_lines(before, as_lines(new))
    assert meaning(grown) == meaning(content_of(as_lines([*lines, late, *new])))
    assert {label.id for label in found["rules"]} == {"n0", "n1", "n2"}
    assert any("4 lines are from the future" in problem for problem in grown.problems)


@pytest.mark.parametrize("half", ["\\ud83d", "\\uDE00 "])
def test_a_line_with_half_a_character_is_damaged_and_keeps_nobody_from_the_others(tmp_path, ds, half):
    remark = [column_line("remark", "text", id="c"), label_line("fine 😀", id="a", column="remark")]
    other = json.dumps(label_line("X", id="b", column="remark")).replace('"X"', f'"{half}"')
    whole = json.dumps(label_line("X", id="d", column="remark")).replace('"X"', '"\\ud83d\\ude00"')
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": [*remark, other, whole]})
    found = LabelSet(tmp_path / "set")
    assert found.labels == 2 and "line 3: damaged" in found.problems[0]
    found.table("remark", ds)
    json.dumps(found.info(), ensure_ascii=False).encode()


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs rights that count")
@pytest.mark.parametrize("has_people", [True, False])
def test_a_folder_that_must_not_be_written_says_so(tmp_path, ds, has_people):
    write(tmp_path / "set", {"cd.aaaaaa.jsonl": [column_line(id="c"), value_line("vfr", id="v")]})
    found = LabelSet(tmp_path / "set")
    if not has_people:
        shutil.rmtree(tmp_path / "set" / "people")
    folder = tmp_path / "set" / ("people" if has_people else "")
    folder.chmod(0o500)
    try:
        assert not found.writable
        with pytest.raises(vz.labels.NotSaved, match="not saved, because .*Permission denied") as failed:
            if has_people:
                found.set(ds, first_flight(ds), "rules", "vfr", by="lt")
            else:
                found.add_column("New", "yesno", by="lt")
        assert isinstance(failed.value.__cause__, OSError)
    finally:
        folder.chmod(0o700)


def test_labels_are_never_given_to_the_flights_of_another_import(rules, sample_path, tmp_path):
    shutil.copytree(sample_path, tmp_path / "recording")
    ds = vz.open(tmp_path / "recording")
    os.utime(tmp_path / "recording" / "manifest.json")
    with pytest.raises(vz.labels.LabelError, match="was replaced. Open it again"):
        rules.set(ds, 1, "rules", "vfr", by="lt")
    assert rules.labels == 0
    again = vz.open(tmp_path / "recording")
    assert rules.set(again, first_flight(again), "rules", "vfr", by="lt").rows


def test_somebody_who_writes_for_too_long_is_not_waited_for(rules, ds, monkeypatch):
    code = "import sys\nfrom visualizair.labels import files\nwith files.writing():\n print('on', flush=True); sys.stdin.read()"
    other = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline().strip() == b"on"
        monkeypatch.setattr(files, "_WAIT_S", 0.1)
        with pytest.raises(vz.labels.NotSaved, match="Another program is writing labels"):
            rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    finally:
        other.communicate(b"")
    assert rules.set(ds, first_flight(ds), "rules", "vfr", by="lt").rows


@pytest.mark.skipif(sys.platform == "win32", reason="links need rights there")
def test_a_link_in_the_folder_is_not_written_through(rules, ds, tmp_path):
    (tmp_path / "precious").write_text("keep")
    file = next(file for file in (rules.folder / "people").iterdir() if "aaaaaa" not in file.name)
    file.unlink()
    file.symlink_to(tmp_path / "precious")
    with pytest.raises(vz.labels.LabelError, match="is a link"):
        rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    assert (tmp_path / "precious").read_text() == "keep"


def test_files_that_are_replaced_or_removed_are_read_anew(rules, ds):
    rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    rules.set(ds, first_flight(ds), "rules", "ifr", by="ab")
    file = next((rules.folder / "people").glob("ab.*"))
    version, copy = rules.version, file.read_text()
    file.unlink()
    assert rules.refresh() and rules.labels == 1 and rules.version != version
    file.write_text(copy.replace('"ifr"', '"vfr"'))
    assert rules.refresh() and rules.labels == 2
    ((row,),) = [rules.rows(ds, first_flight(ds))]
    assert (row["value"], row["agreement"]) == ("vfr", "agreed")
    file.write_text(copy + copy.replace('"ab"', '"cd"').replace('"id":"', '"id":"x'))
    assert rules.refresh() and rules.people == {"ab": 1, "cd": 1, "lt": 1}
    shutil.rmtree(rules.folder / "people")
    assert rules.refresh() and rules.labels == 0 and rules.columns == {}
    assert not rules.refresh()


def first_flight(ds):
    return ds.sql("SELECT min(flight_id) FROM flights").fetchall()[0][0]


def test_a_clock_that_is_wrong_cannot_make_a_correction_void(rules, ds, monkeypatch):
    flight = first_flight(ds)
    monkeypatch.setattr(time, "time_ns", lambda: (T0_MS + 10 * 365 * 86_400_000) * 1_000_000)
    rules.set(ds, flight, "rules", "vfr", by="lt")
    assert "from the future" in " ".join(rules.problems)
    monkeypatch.setattr(time, "time_ns", lambda: T0_MS * 1_000_000)
    rules.set(ds, flight, "rules", "ifr", by="lt")
    rules.change_column("rules", "lt", title="Rules, corrected")
    assert [row["value"] for row in rules.rows(ds, flight)] == ["ifr"]
    assert rules.columns["rules"].title == "Rules, corrected"


def test_the_names_of_files_say_nothing(tmp_path):
    write(
        tmp_path / "set",
        {"cd.aaaaaa.jsonl": [column_line(id="c"), value_line("vfr", id="v"), label_line("vfr", id="l")]},
    )
    assert vz.labels.open(tmp_path / "set").people == {"lt": 1}
    for name in (".cd.jsonl", "._lt.jsonl", "lt.jsonl.tmp", "~lt.txt"):
        (tmp_path / "set" / "people" / name).write_text("no")
    found = LabelSet(tmp_path / "set")
    assert found.labels == 1 and not found.problems


def big_number(id, value):
    return label_line(0, id=id, column="n") | {"value": value}


def test_one_number_that_is_too_large_does_not_close_the_column(tmp_path, ds):
    ((aircraft, start, end),) = ds.sql(
        'SELECT icao24, start, "end" FROM flights ORDER BY flight_id LIMIT 1'
    ).fetchall()
    about = {"aircraft": aircraft, "start": start.isoformat(), "end": end.isoformat()}
    lines = [column_line("n", "number", id="c"), big_number("a", 2**53 + 1) | about]
    lines += [big_number("b", 10**400) | about, big_number("d", 10**5000) | about]
    limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)
    try:
        write(tmp_path / "set", {"lt.aaaaaa.jsonl": lines})
    finally:
        sys.set_int_max_str_digits(limit)
    found = LabelSet(tmp_path / "set")
    assert found.table("n", ds).arrow["value"].to_pylist() == [float(2**53)]
    assert found.wide(ds)["n"].to_pylist() == [float(2**53)] and found.labels == 1
    text = "\n".join(found.problems)
    assert "line 4: damaged" in text and '1 label in the column "n" has a value of another kind' in text
    # The same number given here: the file says what the table says.
    found.set(ds, first_flight(ds), "n", 2**53 + 1, by="ab")
    before = found.table("n", ds).arrow
    assert before.equals(LabelSet(found.folder).table("n", ds).arrow)
    assert found.history(ds, first_flight(ds))[0]["value"] == float(2**53)


@pytest.mark.parametrize(
    "at", ["9999-12-31T23:59:59.999Z", "0001-01-01T00:00:00+12:00", "2200-01-01T00:00:00Z", "1969-12-31"]
)
def test_a_time_that_nobody_can_count_on_is_damage(rules, ds, at):
    line = label_line("vfr", id="odd", by="zz") | {"at": at}
    (rules.folder / "people" / "zz.bbbbbb.jsonl").write_text(json.dumps(line) + "\n")
    assert rules.set(ds, first_flight(ds), "rules", "ifr", by="lt").rows[0]["value"] == "ifr"
    assert rules.add_column("New", "yesno", by="lt").id == "new"
    assert "people/zz.bbbbbb.jsonl, line 1: damaged" in rules.problems[0] and len(rules.problems) == 1
    line = label_line("vfr", id="odd", by="zz") | {"start": at}
    (rules.folder / "people" / "zz.bbbbbb.jsonl").write_text(json.dumps(line) + "\n")
    rules.refresh()
    assert "does not say which flight it is about" in rules.problems[0]


def test_a_line_from_the_last_moment_that_can_be_read_stops_nobody(rules, ds):
    line = label_line("vfr", id="late", by="zz") | {"at": "2199-12-31T23:59:59.999Z"}
    (rules.folder / "people" / "zz.bbbbbb.jsonl").write_text(json.dumps(line) + "\n")
    assert rules.set(ds, first_flight(ds), "rules", "ifr", by="lt").rows[0]["value"] == "ifr"
    assert rules.add_column("New", "choice", ["A", "B"], by="lt").titles() == {"a": "A", "b": "B"}


def test_reading_many_labels_of_one_aircraft_takes_time_for_each_and_not_for_each_pair():
    column = as_lines([column_line(id="c"), value_line("vfr", id="v")])
    labels = as_lines([label_line("vfr", id=f"l{n}", at=n) for n in range(40_000)])
    known = content_of(column)

    def seconds(number):
        taken = []
        for _ in range(3):
            fresh = [read_line(line.text) for line in labels[:number]]
            begin = time.process_time()
            grown, _ = with_lines(known, fresh)
            taken.append(time.process_time() - begin)
        assert len(list(grown.index["rules"])) == number
        return min(taken)

    # Ten times as many: ten times as long, or a hundred times if each one copied all before it.
    assert seconds(40_000) < 35 * seconds(4_000)


def closed(folder, mode=0):
    """Rights for a moment."""

    @contextmanager
    def change():
        before = folder.stat().st_mode
        folder.chmod(mode)
        try:
            yield
        finally:
            folder.chmod(before)

    return change()


needs_rights = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs rights that count"
)
needs_links = pytest.mark.skipif(sys.platform == "win32", reason="links and pipes need other rights there")


@needs_rights
@pytest.mark.parametrize("mode", [0, 0o300])
def test_a_folder_that_cannot_be_read_does_not_look_empty(rules, ds, tmp_path, mode):
    rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    write(tmp_path / "other", {})
    version = rules.version
    with closed(rules.folder / "people", mode):
        for found in (rules, LabelSet(rules.folder)):
            found.refresh()
            assert "people cannot be read (Permission denied)" in found.problems[0]
            assert "They are still there" in found.problems[0] and not found.writable
            assert len(found.problems) == 1  # and not that lines are missing
            with pytest.raises(vz.labels.NotSaved, match="could not be written: Permission denied"):
                found.add_column("Rules", "choice", by="lt")
        with pytest.raises(vz.labels.LabelError, match="cannot be merged.*Permission denied"):
            vz.labels.open(tmp_path / "other").merge(rules.folder)
    assert rules.refresh() and rules.labels == 1 and not rules.problems and rules.writable
    assert rules.version != version or rules.version == LabelSet(rules.folder).version


def test_an_open_file_with_other_times_than_its_name_is_not_taken_for_a_changed_one(rules, ds, monkeypatch):
    """As on Windows. Then nothing would be read only once, and two programs would never agree on the version."""
    flights = [flight for (flight,) in ds.sql("SELECT flight_id FROM flights ORDER BY 1 LIMIT 2").fetchall()]
    rules.set(ds, flights[0], "rules", "vfr", by="lt")
    real = os.fstat

    def other_times(opened):
        facts = real(opened)
        return SimpleNamespace(st_size=facts.st_size, st_mode=facts.st_mode, st_mtime_ns=1, st_ctime_ns=1)

    monkeypatch.setattr(os, "fstat", other_times)
    others = LabelSet(rules.folder)
    assert others.version == rules.version and not others.refresh()
    others.set(ds, flights[1], "rules", "ifr", by="ab")
    assert rules.refresh() and rules.version == others.version and not rules.refresh()


@needs_rights
def test_a_file_that_can_be_read_again_is_read_again(rules):
    file = rules.folder / "people" / "lt.aaaaaa.jsonl"
    with closed(file):
        rules.refresh()
        assert any("lt.aaaaaa.jsonl cannot be read (Permission denied)" in text for text in rules.problems)
        assert rules.columns == {}
    assert rules.refresh() and not rules.problems and "rules" in rules.columns


@needs_rights
def test_a_folder_that_only_tells_the_names_of_its_files_does_not_look_empty(rules, ds):
    rules.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    with closed(rules.folder / "people", 0o600):
        for found in (rules, LabelSet(rules.folder)):
            found.refresh()
            assert found.problems and not found.writable
            assert all("cannot be read (Permission denied)" in text for text in found.problems)
    assert rules.refresh() and rules.labels == 1 and not rules.problems


@needs_rights
def test_a_place_that_cannot_be_read_is_named(tmp_path):
    write(tmp_path / "in" / "set", {})
    vz.labels.use_folders([tmp_path / "in"])
    try:
        for folder in (tmp_path / "in", tmp_path / "in" / "set"):
            with closed(folder):
                assert vz.labels.sets() == {}
                assert f"{folder} cannot be read (Permission denied)" in vz.labels.problems()[0]
        assert list(vz.labels.sets()) == ["set"] and not vz.labels.problems()
    finally:
        vz.labels.use_folders([])


@needs_links
def test_a_pipe_with_the_name_of_a_file_keeps_nobody_waiting(rules, ds):
    os.mkfifo(rules.folder / "people" / "x.jsonl")
    (rules.folder / "labels.json").unlink()
    os.mkfifo(rules.folder / "labels.json")
    code = "import sys, visualizair as vz; print(*vz.labels.open(sys.argv[1]).problems, sep='\\n')"
    ran = subprocess.run(
        [sys.executable, "-c", code, rules.folder], capture_output=True, text=True, timeout=120
    )
    assert "people/x.jsonl cannot be read (it is no file)" in ran.stdout
    assert "labels.json cannot be read (it is no file)" in ran.stdout
    # Nothing is written into one either.
    file = next(file for file in (rules.folder / "people").iterdir() if len(file.name) > len("x.jsonl"))
    os.mkfifo(file.with_name("own.jsonl"))
    with pytest.raises(vz.labels.NotSaved, match="it is no file"):
        files.append(file.with_name("own.jsonl"), ["{}"])


@needs_links
def test_nothing_is_written_through_a_link_to_another_folder(rules, ds, tmp_path):
    (rules.folder / "people").rename(tmp_path / "elsewhere")
    before = {file.name: file.read_bytes() for file in (tmp_path / "elsewhere").iterdir()}
    (rules.folder / "people").symlink_to(tmp_path / "elsewhere")
    found = LabelSet(rules.folder)
    assert not found.writable and "people is a link to another place" in found.problems[0]
    with pytest.raises(vz.labels.NotSaved, match="is a link"):
        found.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    assert {file.name: file.read_bytes() for file in (tmp_path / "elsewhere").iterdir()} == before


@pytest.mark.parametrize("id", ["ru\x00les", '=HYPERLINK("http://x","y")', "Rules", "a b", "", 5])
def test_ids_that_no_column_can_have_are_named_and_do_not_count(tmp_path, ds, id):
    lines = [
        *(column_line(id="c"), value_line("vfr", id="v"), value_line("v\x00", id="w")),
        *(column_line(id="d", column=id), value_line("vfr", id="x", column=id)),
        label_line("vfr", id="1", column=id),
    ]
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": lines})
    found = LabelSet(tmp_path / "set")
    assert list(found.columns) == ["rules"] and list(found.columns["rules"].titles()) == ["vfr"]
    text = "\n".join(found.problems)
    assert "3 lines about columns and values cannot be used" in text and "which nobody has made" in text
    assert "\x00" not in text


def test_titles_with_strange_signs_are_cleaned(tmp_path, ds):
    line = column_line(id="c", title="Ru\x1b[31mles\n\x00", description="What\nit is")
    write(tmp_path / "set", {"lt.aaaaaa.jsonl": [line, value_line("vfr", id="v", title="V\x00FR")]})
    about = tmp_path / "set" / "labels.json"
    text = json.dumps(
        json.loads(about.read_text()) | {"title": "S\ud800et\x00", "id": "a\ud800", "note": "\ud800"}
    )
    about.write_text(text)
    found = LabelSet(tmp_path / "set")
    assert (found.title, found.id, found.note) == ("S?et", "a?", "?")
    assert found.columns["rules"].title == "Ru [31mles" and found.columns["rules"].titles() == {"vfr": "V FR"}
    assert found.columns["rules"].description == "What\nit is"
    found.set(ds, first_flight(ds), "rules", "vfr", by="lt")
    vz.export(ds, tmp_path / "out", labels=found, points=False)
    assert vz.labels.open(tmp_path / "out" / "labels").title == "S?et"


def test_messages_can_always_be_written(rules, ds):
    with pytest.raises(vz.labels.LabelError, match="has no column") as failed:
        rules.set(ds, first_flight(ds), "\ud800", "vfr", by="lt")
    str(failed.value).encode()
