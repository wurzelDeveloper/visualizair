"""Exports with labels: flights for teaching and testing a classifier."""

import csv
import hashlib
import json
import shutil

import pyarrow.parquet as pq
import pytest
from conftest import T0
from label_lines import ids, label_line, recording

import visualizair as vz
from visualizair import cli, disk, exports, labels
from visualizair.labels import LabelError
from visualizair.labels.labelset import LabelSet
from visualizair.plugins import ParameterError


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    flights = [
        *(
            ("aa0001", 0, 30, "AAA1"),
            ("aa0001", 60, 30, "AAA2"),
            ("bb0002", 0, 90, "BBB1"),
            ("cc0003", 5, 40, "CCC1"),
        ),
        *(
            ("dd0004", 0, 20, "DDD1"),
            ("ee0005", 0, 20, "EEE1"),
            ("ff0006", 0, 20, "FFF1"),
            ("a00007", 0, 20, "GGG1"),
        ),
    ]
    own = {"rules": "own", "remark": "x"}
    return recording(
        tmp_path_factory.mktemp("gold"), [(*flight, own) for flight in flights], licence="CC-BY-4.0"
    )


@pytest.fixture
def flight(ds):
    found = ids(ds)
    names = ["two", "leg", "one", "differ", "decided", "rule", "route", "none"]
    return dict(zip(names, (found[key] for key in KEYS), strict=True))


KEYS = [(key, 0) for key in ("aa0001", "bb0002", "cc0003", "dd0004", "ee0005", "ff0006", "a00007")]
KEYS.insert(1, ("aa0001", 1))


@pytest.fixture
def rules(tmp_path, ds, flight):
    made = labels.create("EDDH rules", folder=tmp_path / "sets", by="lt")
    made.add_column("Rules", "choice", ["VFR", "IFR"], description="What the pilot has filed", by="lt")
    made.add_column("Route", "choices", ["N", "E"], ordered=True, by="lt")
    made.add_column("Secret", "text", by="zoe")
    for by in ("lt", "ab"):
        made.set(ds, flight["two"], "rules", "vfr", by=by, seen=[], note=f"note of {by}")
    made.set(ds, flight["one"], "rules", "vfr", by="lt")
    made.set(ds, flight["one"], "rules", "ifr", by="lt")
    for name in ("differ", "decided"):
        made.set(ds, flight[name], "rules", "vfr", by="lt")
        made.set(ds, flight[name], "rules", "ifr", by="ab")
    made.decide(ds, flight["decided"], "rules", "ifr", by="cd")
    made.set(ds, flight["leg"], "rules", "ifr", by="lt")
    made.set(ds, flight["route"], "route", ["n", "e"], by="lt")
    made.set(ds, flight["two"], "secret", "hidden", by="zoe")
    table = [{"icao24": "ee0005", "start": T0, "end": T0.replace(minute=20), "is": "VFR"}]
    import pyarrow as pa

    made.import_labels(pa.Table.from_pylist(table), {"is": "Rules"}, by="ab", by_rule="speed")
    return made


def flights_in(folder):
    return {row["flight_id"]: row for row in pq.read_table(folder / "flights.parquet").to_pylist()}


def about(folder):
    return json.loads((folder / "about.json").read_text())["labels"]


def test_only_flights_with_a_value_are_in_it_and_the_rest_is_counted(rules, ds, flight, tmp_path):
    files = vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], points=False)
    found = flights_in(tmp_path / "out")
    assert {
        id: (row["rules"], row["rules_agreement"], row["rules_people"], row["rules_carried"])
        for id, row in found.items()
    } == {
        flight["two"]: ("vfr", "agreed", 2, False),
        flight["leg"]: ("ifr", "one", 1, False),
        flight["one"]: ("ifr", "one", 1, False),
        flight["decided"]: ("ifr", "decided", 3, False),
    }
    # The recording had a column of the same name.
    assert all(row["rules_source"] == "own" for row in found.values())
    names = [file.relative_to(tmp_path / "out").as_posix() for file in files]
    people = sorted(name for name in names if name.startswith("labels/people/"))
    assert names == sorted(names) and people == [
        f"labels/people/{by}.export.jsonl" for by in ("ab", "cd", "lt")
    ]
    assert set(names) - set(people) == {
        *(
            "README.txt",
            "SHA256SUMS",
            "about.json",
            "flights.parquet",
            "labels/.gitattributes",
            "labels/labels.json",
        )
    }
    (column,) = about(tmp_path / "out")["columns"]
    assert column["values"] == {"ifr": 3, "vfr": 1} and column["agreement"] == {
        "one": 2,
        "agreed": 1,
        "decided": 1,
    }
    assert column["agreed_by_two_without_influence"] == 1 and "only_one_person" not in column
    assert column["without_value"] == {"none": 2, "rule": 1, "differ": 1}
    assert (
        about(tmp_path / "out")["flights_left_out"] == 4
        and about(tmp_path / "out")["version"] == rules.version
    )


def test_the_choices(rules, ds, flight, tmp_path):
    def export(**options):
        shutil.rmtree(tmp_path / "out", ignore_errors=True)
        options = {"label_columns": ["rules"], "points": False} | options
        vz.export(ds, tmp_path / "out", labels=rules, **options)
        preview = exports.preview(ds, labels=rules, **options)
        found = flights_in(tmp_path / "out")
        assert preview.flights == len(found) and preview.without_labels == 8 - len(found)
        assert preview.label_columns == [
            {"column": column["id"], "without_value": column["without_value"]}
            for column in about(tmp_path / "out")["columns"]
        ]
        return found

    assert export(checked=True).keys() == {flight["two"], flight["decided"]}
    (column,) = about(tmp_path / "out")["columns"]
    assert column["only_one_person"] == {"ifr": 2} and column["without_value"]["one"] == 2
    assert "CHECKED FLIGHTS ARE THE EASY ONES" in (tmp_path / "out" / "README.txt").read_text()
    # A value in every column is needed.
    assert export(label_columns=["rules", "route"]) == {}
    assert about(tmp_path / "out")["columns"][0]["without_value"]["other"] == 4
    everything = export(label_columns=None, unlabelled=True)
    assert len(everything) == 8
    assert everything[flight["route"]]["route"] == ["n", "e"] and everything[flight["route"]]["rules"] is None
    # No value where it does not count, but why is there.
    assert {name: everything[flight[name]]["rules_agreement"] for name in ("rule", "differ", "none")} == {
        **{"rule": "rule", "differ": "differ", "none": None}
    }
    assert everything[flight["rule"]]["rules"] is None and everything[flight["two"]]["secret"] == "hidden"
    rules.change_column("secret", "lt", hidden=True)
    assert "secret" not in export(label_columns=None, unlabelled=True)[flight["two"]]
    assert "secret" in export(label_columns="secret", unlabelled=True)[flight["two"]]


def test_carried_values_only_if_wanted(rules, ds, tmp_path):
    cut = recording(tmp_path, [("bb0002", 0, 40, "BBB1"), ("bb0002", 55, 35, "BBB1")])
    # The label is for both together, which are one flight in the other recording.
    options = {"labels": rules, "label_columns": ["rules"], "points": False}
    assert exports.preview(cut, **options) == exports.Preview(
        0, 0, 0, 2, [{"column": "rules", "without_value": {"carried": 2}}]
    )
    vz.export(cut, tmp_path / "out", **options)
    assert about(tmp_path / "out")["columns"][0]["without_value"] == {"carried": 2}
    vz.export(cut, tmp_path / "carried", **options, carried=True)
    assert [row["rules_carried"] for row in flights_in(tmp_path / "carried").values()] == [True, True]
    assert about(tmp_path / "carried")["columns"][0]["from_longer_or_shorter_flights"] == 2


def test_whole_flights_are_the_default_with_labels(rules, ds, flight, tmp_path):
    scope = vz.Scope(start=T0.replace(minute=10), end=T0.replace(minute=15))
    options = {"scope": scope, "labels": rules, "label_columns": ["rules"]}
    whole, part = exports.preview(ds, **options), exports.preview(ds, **options, whole_flights=False)
    assert whole.flights == part.flights == 3 and whole.rows > 5 * part.rows
    assert exports.preview(ds, scope=scope).rows < whole.rows
    vz.export(ds, tmp_path / "out", **options, whole_flights=False)
    points = pq.read_table(tmp_path / "out" / "points.parquet")
    assert len(points) == part.rows and set(points["rules"].to_pylist()) == {"vfr", "ifr"}
    limits = [T0.replace(minute=minute) for minute in (10, 15)]
    assert (
        min(points["timestamp"].to_pylist()) >= limits[0]
        and max(points["timestamp"].to_pylist()) <= limits[1]
    )


@pytest.mark.parametrize("format", ["parquet", "csv", "traffic", "geojson"])
def test_labels_survive_every_format_and_an_import(rules, ds, flight, tmp_path, format):
    vz.export(ds, tmp_path / "out", labels=rules, format=format, unlabelled=True)
    if format == "geojson":
        features = json.loads((tmp_path / "out" / "flights.geojson").read_text())["features"]
        found = {feature["id"]: feature["properties"] for feature in features}
    else:
        units = {"altitude": "ft"} if format == "traffic" else {}  # too even to be recognised
        again = vz.import_tracks(tmp_path / "out", tmp_path / "again", units=units)
        rows = again.sql("SELECT * FROM flights").to_arrow_table().to_pylist()
        by_time = {(row["icao24"], row["start"]): row for row in rows}
        old = {
            (row[1], row[2]): row[0]
            for row in ds.sql("SELECT flight_id, icao24, start FROM flights").fetchall()
        }
        assert by_time.keys() == old.keys()
        found = {old[key]: row for key, row in by_time.items()}
        notes = vz.inspect(tmp_path / "out").notes
        assert sum("The labels were not imported as positions" in note for note in notes) == 1
    two, route = found[flight["two"]], found[flight["route"]]
    assert (two["rules"], two["rules_agreement"], two["rules_people"], two["rules_carried"]) == (
        "vfr",
        "agreed",
        2,
        False,
    )
    assert route["route"] == ["n", "e"] and two["secret"] == "hidden" and two["rules_source"] == "own"
    assert found[flight["none"]]["rules"] is None


def test_the_label_set_in_it_gives_the_same_and_can_be_merged_back(rules, ds, flight, tmp_path):
    vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], points=False)
    inside = labels.open(tmp_path / "out" / "labels")
    assert (inside.id, inside.title, list(inside.columns)) == (rules.id, "EDDH rules", ["rules"])
    assert inside.note.startswith("This data may be passed on under the terms of its licence.")
    for id in flights_in(tmp_path / "out"):
        assert inside.rows(ds, id, ["rules"]) == rules.rows(ds, id, ["rules"])
        assert inside.history(ds, id) == [
            entry for entry in rules.history(ds, id) if entry["column"] == "rules"
        ]
    assert "Nothing new" in str(rules.merge(inside))
    # Somebody checks a flight there.
    inside.set(ds, flight["one"], "rules", "vfr", by="ef", seen=["others"])
    with pytest.raises(ParameterError, match="have changed since the export.*visualizair labels merge"):
        vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], overwrite=True)
    assert rules.merge(inside).labels == {"rules": 1}
    assert rules.rows(ds, flight["one"], ["rules"])[0]["agreement"] == "differ"


def test_an_export_that_nobody_has_touched_is_replaced(rules, ds, tmp_path):
    options = {"labels": rules, "label_columns": ["rules"], "points": False}
    vz.export(ds, tmp_path / "out", **options)
    labels.open(tmp_path / "out" / "labels")
    with pytest.raises(ParameterError, match="already exists"):
        vz.export(ds, tmp_path / "out", **options)
    vz.export(ds, tmp_path / "out", **options, overwrite=True)
    (tmp_path / "out" / "labels" / "people" / "new.jsonl").write_text("")
    with pytest.raises(ParameterError, match="have changed"):
        vz.export(ds, tmp_path / "out", **options, overwrite=True)
    (tmp_path / "out" / "labels" / "people" / "new.jsonl").unlink()
    (tmp_path / "out" / "mine.txt").write_text("")
    with pytest.raises(ParameterError, match="holds more than the older export"):
        vz.export(ds, tmp_path / "out", **options, overwrite=True)
    (tmp_path / "out" / "mine.txt").unlink()
    vz.export(ds, tmp_path / "out", overwrite=True, points=False)  # one without labels takes its place
    assert not (tmp_path / "out" / "labels").exists()


@pytest.mark.parametrize(
    "options", [{}, {"anonymous": True}, {"format": "csv"}, {"format": "geojson"}, {"format": "traffic"}]
)
def test_the_same_input_gives_the_same_bytes_and_the_sums_are_right(rules, ds, tmp_path, options):
    for name in "ab":
        vz.export(ds, tmp_path / name, labels=rules, label_columns=["rules"], **options)

    def read(name):
        return {
            file.relative_to(tmp_path / name).as_posix(): file.read_bytes()
            for file in (tmp_path / name).rglob("*")
            if file.is_file()
        }

    a, b = read("a"), read("b")
    assert a.keys() == b.keys() and {n for n in a if a[n] != b[n]} <= {
        "about.json",
        "README.txt",
        "SHA256SUMS",
    }
    sums = dict(reversed(line.split("  ")) for line in a["SHA256SUMS"].decode().splitlines())
    assert sums == {
        name: hashlib.sha256(content).hexdigest() for name, content in a.items() if name != "SHA256SUMS"
    }


def test_without_names(rules, ds, flight, tmp_path):
    vz.export(ds, tmp_path / "out", labels=rules, unlabelled=True, anonymous=True, points=False)
    everything = b"".join(
        file.read_bytes()
        for file in (tmp_path / "out").rglob("*")
        if file.is_file() and file.suffix != ".parquet"
    )
    for word in (b'"lt"', b'"ab"', b"zoe", b"note of", b'"speed"', b"lt."):
        assert word not in everything, word
    known = {line.id for line in rules._state.content.lines.values()}
    inside = labels.open(tmp_path / "out" / "labels")
    assert inside.anonymous and set(inside.people) <= {"p1", "p2", "p3", "p4"} and len(inside.people) == 4
    assert not known & set(inside._state.content.lines)
    for id in flight.values():
        assert inside.rows(ds, id) == rules.rows(ds, id)
    with pytest.raises(LabelError, match="export without names"):
        rules.merge(inside)
    with pytest.raises(LabelError, match="nothing can be added"):
        inside.set(ds, flight["one"], "rules", "vfr", by="lt")
    # An export of it does not get names either.
    vz.export(ds, tmp_path / "again", labels=inside, unlabelled=True, points=False)
    assert LabelSet(tmp_path / "again" / "labels").anonymous and about(tmp_path / "again")["anonymous"]
    readme = (tmp_path / "out" / "README.txt").read_text()
    assert "names of the people are not in it" in readme and "free text stand here" in " ".join(
        readme.split()
    )


def test_what_the_readme_and_about_say(rules, ds, tmp_path):
    vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], points=False)
    text = " ".join((tmp_path / "out" / "README.txt").read_text().split())
    for part in (
        "The labels are from the label set EDDH rules",
        "rules: 4 flights with a value (ifr 3, vfr 1). One person: 2, at least two who agree: 1 (of which 1 have two",
        "Left out: 2 because nobody has given a label; 1 because only a rule or model",
        "at least 90 % of their time in common",
        "split by icao24",
        "These columns must not be features",
        'label "Rules": What the pilot has filed. Values: vfr = VFR, ifr = IFR',
        "The recording has a column rules itself. It is called rules_source here",
        "Filters: flights with a label: Rules.",
    ):
        assert part in text, part
    found = about(tmp_path / "out")
    assert {"rules", "rules_agreement", "rules_people", "rules_carried", "rules_source", "icao24"} <= set(
        found["not_features"]
    )
    assert found["split_by"] == "icao24" and found["id"] == rules.id


def test_two_people_who_agree_are_never_called_one(rules, ds, flight, tmp_path):
    """After a new import with a cut at a landing: both have labelled the whole flight, and nobody one of its parts."""
    for by in ("lt", "ab"):
        rules.set(ds, flight["one"], "rules", "ifr", by=by)
    cut = recording(
        tmp_path,
        [("aa0001", 0, 14, "AAA1"), ("aa0001", 16.5, 13, "AAA1"), ("bb0002", 0, 90, "BBB1")],
        gap_s=100,
    )
    whole = ids(cut)["bb0002", 0]
    rules.set(cut, ids(cut)["aa0001", 0], "rules", "vfr", by="lt")  # one of two has looked at the part
    options = {"labels": rules, "label_columns": ["rules"], "points": False, "carried": True}
    vz.export(cut, tmp_path / "out", **options)
    (column,) = about(tmp_path / "out")["columns"]
    assert (
        column["agreement"] == {"one": 2, "agreed": 1, "decided": 0} and column["one_but_several_people"] == 2
    )
    text = " ".join((tmp_path / "out" / "README.txt").read_text().split())
    assert (
        "One person: 0, several of whom at most one has labelled exactly this flight: 2, at least two" in text
    )
    vz.export(cut, tmp_path / "checked", **options, checked=True)
    (column,) = about(tmp_path / "checked")["columns"]
    assert column["without_value"] == {"together": 2} and "only_one_person" not in column
    text = " ".join((tmp_path / "checked" / "README.txt").read_text().split())
    assert "2 because several people agree, but at most one of them has labelled exactly this" in text
    assert "because only one person" not in text and flights_in(tmp_path / "checked").keys() == {whole}


def test_a_set_of_all_flights_does_not_say_that_some_are_missing(rules, ds, tmp_path):
    options = {"labels": rules, "label_columns": ["rules"], "points": False, "checked": True}
    vz.export(ds, tmp_path / "out", **options, unlabelled=True)
    text = " ".join((tmp_path / "out" / "README.txt").read_text().split())
    assert "ARE THE EASY ONES" not in text and "Values are here only where at least two people" in text


@pytest.mark.parametrize("format", ["parquet", "csv", "geojson", "traffic"])
@pytest.mark.parametrize("points", [True, False])
def test_the_columns_that_it_names_are_there(rules, tmp_path, format, points):
    if not points and format in ("geojson", "traffic"):
        pytest.skip("only with positions")
    other = recording(tmp_path, [("no0001", 0, 30, "NNN1", {"icao24": None}), ("aa0001", 0, 30, "AAA1")])
    rules.set(other, list(ids(other).values()), "rules", "vfr", by="lt")
    options = {"labels": rules, "label_columns": ["rules"], "points": points, "format": format}
    vz.export(other, tmp_path / "out", **options)
    whole = json.loads((tmp_path / "out" / "about.json").read_text())
    columns = {column["name"] for file in whole["files"] for column in file["columns"]}
    found = whole["labels"]
    assert found["split_by"] == ("icao24" if format == "traffic" else "track_key")
    assert {found["split_by"], *found["not_features"]} <= columns
    assert {"rules", "rules_agreement", "icao24", "callsign", "flight_id"} <= set(found["not_features"])


def test_the_readme_says_how_to_check_the_files_and_what_that_does_not_see(rules, ds, tmp_path):
    vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], points=False)
    text = " ".join((tmp_path / "out" / "README.txt").read_text().split())
    assert "sha256sum --check SHA256SUMS" in text and "does not see files that were added" in text
    assert "labels/people has 3 files if nobody has" in text
    assert len(list((tmp_path / "out" / "labels" / "people").iterdir())) == 3


def test_no_file_has_the_name_of_a_device(rules, ds, flight, tmp_path):
    """Windows would write the labels nowhere. Such a name can only come from a file that was not made here."""
    lines = (rules.folder / "people" / "x.jsonl", [])
    for by in ("con", "com1", "nul"):
        made = label_line("vfr", id=by, by=by, aircraft="bb0002")
        lines[1].append(
            json.dumps(made | {"start": T0.isoformat(), "end": T0.replace(minute=30).isoformat()})
        )
    lines[0].write_text("\n".join(lines[1]) + "\n")
    vz.export(ds, tmp_path / "out", labels=rules, label_columns=["rules"], points=False, unlabelled=True)
    names = {file.name for file in (tmp_path / "out" / "labels" / "people").iterdir()}
    assert {"con_.export.jsonl", "com1_.export.jsonl", "nul_.export.jsonl", "lt.export.jsonl"} <= names
    assert not any(disk.is_device(name) for name in names)
    assert {"con", "com1", "nul"} <= labels.open(tmp_path / "out" / "labels").people.keys()


def test_flights_without_an_address_are_split_by_their_track(rules, tmp_path):
    other = recording(tmp_path, [("no0001", 0, 30, "NNN1", {"icao24": None}), ("aa0001", 0, 30, "AAA1")])
    rules.set(other, list(ids(other).values()), "rules", "vfr", by="lt")
    vz.export(other, tmp_path / "out", labels=rules, label_columns=["rules"], points=False)
    assert about(tmp_path / "out")["split_by"] == "track_key"
    inside = labels.open(tmp_path / "out" / "labels")
    assert inside.table("rules", other).arrow.equals(rules.table("rules", other).arrow)


def test_lines_that_do_not_count_go_along_but_not_without_names(rules, ds, flight, tmp_path):
    first = rules.history(ds, flight["two"])
    line = {"at": "2026-01-01T00:00:00Z", "by": "zed", "aircraft": "aa0001", "start": T0.isoformat()}
    line |= {"end": T0.replace(minute=30).isoformat(), "column": "rules", "how": "hand"}
    with open(rules.folder / "people" / "x.jsonl", "w") as file:
        file.write(json.dumps(line | {"id": "u1", "value": "undefined"}) + "\n")
        file.write(json.dumps(line | {"id": "u2", "value": "vfr", "type": "cut"}) + "\n")
        file.write(json.dumps(line | {"id": "u3", "value": "vfr", "aircraft": "123456"}) + "\n")
        file.write(json.dumps(line | {"id": first[-1]["id"], "value": "ifr", "at": "2030-01-01"}) + "\n")
    options = {"labels": rules, "label_columns": ["rules"], "points": False}
    vz.export(ds, tmp_path / "out", **options)
    inside = labels.open(tmp_path / "out" / "labels")
    assert {"u1", "u2"} <= inside._state.content.lines.keys() and "u3" not in inside._state.content.lines
    assert len(inside._state.content.others) == 1
    vz.export(ds, tmp_path / "anonymous", **options, anonymous=True)
    text = " ".join((tmp_path / "anonymous" / "README.txt").read_text().split())
    assert "are not in labels: 2." in text
    assert "zed" not in text


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"checked": True}, "checked is about labels"),
        ({"label_columns": ["rules"]}, "label_columns is about labels"),
        ({"labels": "nowhere"}, "no label set"),
        ({"labels": "set", "label_columns": ["rule"]}, 'no column "rule"'),
    ],
)
def test_what_cannot_be_exported(rules, ds, tmp_path, options, message):
    if options.get("labels") == "set":
        options = options | {"labels": str(rules.folder)}
    for call in (lambda: vz.export(ds, tmp_path / "out", **options), lambda: exports.preview(ds, **options)):
        with pytest.raises((ParameterError, LabelError), match=message):
            call()
    assert not (tmp_path / "out").exists()


def test_the_command(rules, ds, tmp_path, capsys):
    arguments = ["export", str(ds.path), "--out", str(tmp_path / "out"), "--format", "csv", "--flights-only"]
    arguments += ["--labels", "eddh-rules", "--label-column", "rules", "--checked", "--anonymous"]
    assert cli.main(arguments) == 2 and "no label set" in capsys.readouterr().err
    assert cli.main([*arguments, "--labels-from", str(rules.folder.parent)]) == 0
    said = capsys.readouterr().out
    assert "labels/people/p1.export.jsonl" in said.replace("\\", "/")
    # Why flights are missing is what somebody needs who gets none.
    assert "Left out: 6 flights" in said and "2 because only one person has given a label" in said
    with (tmp_path / "out" / "flights.csv").open(newline="") as stream:
        assert [row["rules"] for row in csv.DictReader(stream)] == ["vfr", "ifr"]
    labels.use_folders([])
