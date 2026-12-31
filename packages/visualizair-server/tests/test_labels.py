"""Labels through the interface that the page uses: nothing is lost, nobody is told anything wrong or twice."""

import errno
import io
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import visualizair as vz
from conftest import HOST, not_on_windows
from test_analyses import DS, facts, run, serve, until, wait_until
from test_analyses import start as start_analysis
from test_command import start as start_command
from test_command import stop as stop_command
from test_exports import body as export_body
from test_exports import files as files_of
from test_exports import start as start_export
from test_guard import TRICKS, raw_request
from visualizair.labels import files
from visualizair.labels.labelset import LabelSet

from visualizair_server.labels import Labels
from visualizair_server.models import FlightLabels, LabelChange, LabelsAnswer, LabelSetInfo, LabelSummary

JSON = {"content-type": "application/json"}
PLUGINS = Path(__file__).parent / "label_plugins"
VALUES = [{"title": "VFR", "color": "#338ced"}, {"title": "IFR"}, {"title": "Unclear", "key": "u"}]


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch) -> Path:
    """Where new sets go: a data folder that no other test uses."""
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "own"))
    monkeypatch.delenv("VISUALIZAIR_LABELS", raising=False)
    yield vz.labels.folder()
    vz.labels.use_folders([])


@pytest.fixture
def rules(client):
    """A set with a column of each kind."""
    ask(client, "POST", "/api/labels", title="Rules", by="lt")
    columns = [
        *({"title": "Rules", "kind": "choice", "values": VALUES},),
        {"title": "Route", "kind": "choices", "ordered": True, "values": [{"title": "N"}, {"title": "E"}]},
        *({"title": "Towing", "kind": "yesno"}, {"title": "Level", "kind": "number", "unit": "FL"}),
        {"title": "Remark", "kind": "text", "description": "What is special"},
    ]
    for column in columns:
        ask(client, "POST", "/api/labels/rules/columns", by="lt", **column)
    return "rules"


def ask(client, method, address, status=200, **body) -> dict:
    answer = client.request(method, address, json=body)
    assert answer.status_code == status, answer.text
    return answer.json()


def version_of(client) -> str:
    return client.get(f"/api/datasets/{DS}").json()["version"]


def id_of(client, set="rules") -> str:
    sets = client.get("/api/labels").json()["sets"]
    return next((found["id"] for found in sets if found["name"] == set), "")


def flights_of(client) -> list[int]:
    (batch,) = pa.ipc.open_stream(client.get(f"/api/datasets/{DS}/flights.arrow").content)
    return [int(id) for id in batch.column("flight_id").to_pylist()]


def label(client, flights, value, column="rules", set="rules", status=200, **more) -> dict:
    flights = flights if isinstance(flights, list) else [flights]
    known = {"flights": flights, "column": column, "value": value, "by": "lt", "seen": []}
    if "version" not in more:
        more["version"] = version_of(client)
    if "setId" not in more:
        more["setId"] = id_of(client, set)
    body = {**known, **more}
    return ask(client, "POST", f"/api/datasets/{DS}/labels/{set}", status, **body)


def table(client, column="rules", set="rules", **headers) -> httpx.Response:
    answer = client.get(f"/api/datasets/{DS}/labels/{set}/{column}.arrow", headers=headers)
    assert answer.status_code in (200, 304), answer.text
    return answer


def rows(answer: httpx.Response) -> list[dict]:
    (batch,) = pa.ipc.open_stream(answer.content)
    return batch.to_pylist()


def as_in_the_table(answer: dict) -> list[dict]:
    names = {"flightId": "flight_id", "labelledAt": "labelled_at"}
    return [{names.get(name, name): value for name, value in row.items()} for row in answer["rows"]]


# --- Sets and columns -------------------------------------------------------------------------------------------


def test_a_set_from_nothing(client, folder):
    empty = client.get("/api/labels")
    assert empty.headers["cache-control"] == "no-store"
    found = empty.json()
    assert LabelsAnswer.model_validate(found)
    assert (found["me"], found["sets"], found["problems"]) == (None, [], [])
    assert found["folder"] == str(folder)
    made = ask(client, "POST", "/api/labels", title="EDDH flight rules", by="LT")
    assert LabelSetInfo.model_validate(made)
    assert (made["name"], made["title"], made["columns"]) == ("eddh-flight-rules", "EDDH flight rules", [])
    assert made["writable"] and Path(made["folder"]) == folder / "eddh-flight-rules"
    address = "/api/labels/eddh-flight-rules/columns"
    made = ask(client, "POST", address, by="lt", title="Flight rules", kind="choice", values=VALUES)
    (column,) = made["columns"]
    assert (column["id"], column["title"], column["kind"]) == ("flight-rules", "Flight rules", "choice")
    assert [(value["id"], value["color"], value["key"]) for value in column["values"]] == [
        *(("vfr", "#338ced", None), ("ifr", None, None), ("unclear", None, "u"))
    ]
    assert ask(client, "PUT", "/api/labels/me", name="LT") == {"name": "lt"}
    again = client.get("/api/labels").json()
    assert LabelsAnswer.model_validate(again)
    assert again["me"] == "lt" and again["sets"] == [made] and again["version"] != found["version"]


def test_a_column_is_changed_only_where_somebody_says_so(client, rules):
    address = "/api/labels/rules/columns/rules"
    values = [{"id": "vfr", "title": "Visual"}, {"id": "ifr", "retired": True}, {"title": "Mixed"}]
    made = ask(client, "PUT", address, by="ab", title="Flight rules", values=values)
    column = made["columns"][0]
    assert (column["id"], column["title"], column["hidden"]) == ("rules", "Flight rules", False)
    assert [(v["id"], v["title"], v["color"], v["retired"]) for v in column["values"]] == [
        ("vfr", "Visual", "#338ced", False),
        ("ifr", "IFR", None, True),
        ("unclear", "Unclear", None, False),
        ("mixed", "Mixed", None, False),
    ]
    # Null is a colour that the page chooses, and no colour named leaves the one there is.
    column = ask(client, "PUT", address, by="ab", values=[{"id": "vfr", "color": None}])["columns"][0]
    assert column["values"][0]["color"] is None and column["title"] == "Flight rules"
    assert ask(client, "PUT", address, by="ab", hidden=True)["columns"][0]["hidden"]
    before = client.get("/api/labels").json()["sets"][0]["version"]
    assert ask(client, "PUT", address, by="ab", hidden=True)["version"] == before
    assert ask(client, "PUT", address, by="ab")["version"] == before


# --- Labels -----------------------------------------------------------------------------------------------------


def test_a_label_of_each_kind(client, rules, folder):
    flight, other = flights_of(client)[:2]
    given = {
        **{"rules": "vfr", "route": ["n", "e", "n"], "towing": False, "level": 65, "remark": " “Zoë” 😀\n"},
    }
    before = client.get("/api/labels").json()["sets"][0]["version"]
    for column, value in given.items():
        moment = time.time()
        answer = label(client, flight, value, column, note="for a reason")
        assert LabelChange.model_validate(answer)
        assert answer["before"] == before and answer["version"] != before
        assert answer["datasetVersion"] == version_of(client) and answer["flights"] == [flight]
        before = answer["version"]
        found = table(client, column)
        assert found.headers["x-labels-version"] == before
        assert found.headers["x-dataset-version"] == version_of(client)
        assert rows(found) == as_in_the_table(answer)
        first = rows(found)[0]
        assert abs(first["labelled_at"] - moment) < 60
        assert (first["agreement"], first["people"], first["blind"]) == ("one", 1, 1)
        assert (first["how"], first["carried"]) == ("hand", False)
    assert [(row["value"], row["place"]) for row in rows(table(client, "route"))] == [
        ("n", 1),
        ("e", 2),
        ("n", 3),
    ]
    values = [rows(table(client, column))[0]["value"] for column in ("rules", "towing", "level", "remark")]
    assert values == ["vfr", False, 65.0, "“Zoë” 😀"]
    lines = (folder / "rules" / "people").glob("lt.*.jsonl")
    assert sum(b'"note":"for a reason"' in line for file in lines for line in file.open("rb")) == 5
    answer = label(client, [flight, other], None, "remark")
    assert (answer["flights"], answer["rows"]) == ([flight], [])  # nothing was said about the other one
    assert rows(table(client, "remark")) == []


def test_a_table_is_sent_only_if_it_is_another(client, rules):
    flight = flights_of(client)[0]
    first = table(client)
    assert first.headers["content-type"] == "application/vnd.apache.arrow.stream"
    assert first.headers["cache-control"] == "private, no-cache" and "content-encoding" not in first.headers
    (batch,) = pa.ipc.open_stream(first.content)
    assert batch.num_rows == 0 and batch.schema.field("labelled_at").type == pa.float64()
    same = table(client, **{"if-none-match": first.headers["etag"]})
    assert (same.status_code, same.content) == (304, b"")
    assert same.headers["x-labels-version"] == first.headers["x-labels-version"]
    assert table(client, "route").headers["etag"] != first.headers["etag"]
    label(client, flight, "vfr")
    second = table(client, **{"if-none-match": first.headers["etag"]})
    assert second.status_code == 200 and rows(second)[0]["value"] == "vfr"


def history(client, flight, set="rules") -> dict:
    address = f"/api/datasets/{DS}/flights/{flight}/labels/{set}?version={version_of(client)}"
    answer = client.get(address)
    assert answer.status_code == 200, answer.text
    assert FlightLabels.model_validate(answer.json())
    return answer.json()


def test_two_people_differ_and_a_third_decides(client, rules):
    flight = flights_of(client)[1]
    assert history(client, flight)["labels"] == []
    label(client, flight, "vfr", seen=["others"])  # nobody else has said anything
    second = label(client, flight, "ifr", by="ab", seen=["others"])
    assert [(row["value"], row["agreement"], row["people"]) for row in second["rows"]] == [
        (None, "differ", 2)
    ]
    found = history(client, flight)
    assert found["version"] == second["version"] and found["datasetVersion"] == version_of(client)
    assert found["rows"] == [{"column": "rules", **second["rows"][0]}]
    new, old = found["labels"]
    assert (new["by"], new["value"], new["how"], new["seen"]) == ("ab", "ifr", "check", ["others"])
    assert (old["by"], old["value"], old["how"], old["seen"]) == ("lt", "vfr", "hand", [])
    assert (old["fit"], old["counts"], old["from"], old["over"]) == ("exact", True, "", None)
    shown = [new["id"], old["id"]]
    decided = label(client, flight, "vfr", by="cd", over=shown)
    assert [(row["value"], row["agreement"]) for row in decided["rows"]] == [("vfr", "decided")]
    assert history(client, flight)["labels"][0]["over"] == shown
    undone = label(client, flight, None, by="cd", over=[])
    assert [(row["value"], row["agreement"]) for row in undone["rows"]] == [(None, "differ")]
    # A value that is none for a label counts for a decision, because somebody has given it before.
    ask(client, "PUT", "/api/labels/rules/columns/rules", by="lt", values=[{"id": "ifr", "retired": True}])
    assert "retired" in label(client, flight, "ifr", status=422)["detail"]
    assert label(client, flight, "ifr", over=shown)["rows"][0]["value"] == "ifr"


def test_the_summary_counts_labels_that_meet_no_flight(client, rules, folder):
    """They are in no table, so only this answer tells of them."""
    flight = flights_of(client)[0]
    label(client, flight, "vfr")
    address = f"/api/datasets/{DS}/labels/rules/summary"
    first = client.get(address).json()
    assert LabelSummary.model_validate(first)
    assert (first["datasetVersion"], first["version"]) == (version_of(client), vz.labels.versions()["rules"])
    assert [column["column"] for column in first["columns"]] == [
        "rules",
        "route",
        "towing",
        "level",
        "remark",
    ]
    assert set(first["columns"][0].values()) == {"rules", 0}
    assert client.get(address).json() == first
    line = next((folder / "rules" / "people").glob("lt.*")).read_text().splitlines()[-1]
    lost = json.loads(line) | {"id": "lost", "aircraft": "ffffff"}
    (folder / "rules" / "people" / "zz.aaaaaa.jsonl").write_text(json.dumps(lost) + "\n")
    second = client.get(address).json()
    assert second["columns"][0]["noFlight"] == 1 and second["version"] != first["version"]
    assert client.get(address.replace("rules", "none")).status_code == 404


def test_what_is_wrong_is_refused_in_words_and_nothing_is_written(client, rules, folder):
    flights = flights_of(client)
    one = flights[0]
    label(client, one, "vfr")
    before = {file: file.read_bytes() for file in folder.rglob("*") if file.is_file()}
    recording = f"/api/datasets/{DS}"
    wrong = [
        (lambda: label(client, one, "vfr", set="rulse", status=404), 'did you mean "rules"'),
        (lambda: label(client, one, "vfr", "rute", status=404), 'did you mean "route"'),
        (lambda: label(client, one, "vfr", version="old", status=409), "Reload the page"),
        (lambda: label(client, 99, "vfr", status=422), "no flight 99"),
        (lambda: label(client, [one, 99], "vfr", status=422), "no flight 99"),
        (lambda: label(client, [], "vfr", status=422), "Say which flights"),
        (lambda: label(client, list(range(1001)), "vfr", status=422), "at most 1,000 flights at once"),
        (lambda: label(client, [True], "vfr", status=422), "integer"),
        (lambda: label(client, flights[:2], "vfr", over=[], status=422), "about one flight"),
        (lambda: label(client, one, "vfr", over=["none"], status=422), "ids of labels"),
        (lambda: label(client, one, "VFR", status=422), "has no value 'VFR'"),
        (lambda: label(client, one, True, status=422), "needs the id of one value"),
        (lambda: label(client, one, 1, "towing", status=422), "needs true or false"),
        (lambda: label(client, one, "x" * 2001, "remark", status=422), "at most 2,000 characters"),
        (lambda: label(client, one, "vfr", note="x" * 2001, status=422), "at most 2,000 characters"),
        (lambda: label(client, one, "vfr", by="", status=422), "short name"),
        (lambda: label(client, one, "vfr", by="../lt", status=422), "short name"),
        (lambda: label(client, one, "vfr", by="con", status=422), "short name"),
        (lambda: label(client, one, "vfr", seen=["others", "others"], status=422), "seen"),
        (lambda: label(client, one, "vfr", seen=["mine"], status=422), "seen"),
        (lambda: ask(client, "POST", "/api/labels", 422, title=" ", by="lt"), "is missing"),
        (lambda: ask(client, "POST", "/api/labels", 422, title="RULES", by="lt"), "already a label set"),
        (lambda: ask(client, "POST", "/api/labels", 422, title="New", by="l t"), "short name"),
        (lambda: ask(client, "PUT", "/api/labels/me", 422, name="ä"), "short name"),
        (
            lambda: ask(
                client, "POST", "/api/labels/rules/columns", 422, title="Rules", kind="text", by="lt"
            ),
            "already a column",
        ),
        (
            lambda: ask(client, "POST", "/api/labels/none/columns", 404, title="A", kind="text", by="lt"),
            'no label set "none"',
        ),
        (
            lambda: ask(client, "PUT", "/api/labels/rules/columns/none", 404, title="A", by="lt"),
            'no column "none"',
        ),
        (lambda: client.get(f"{recording}/labels/rules/none.arrow").json(), 'no column "none"'),
        (lambda: client.get(f"{recording}/flights/{one}/labels/rules").json(), "version"),
        (lambda: client.get(f"{recording}/flights/{one}/labels/rules?version=x").json(), "Reload"),
        (
            lambda: client.get(f"{recording}/flights/99/labels/rules?version={version_of(client)}").json(),
            "no flight 99",
        ),
    ]
    for request, message in wrong:
        detail = request()["detail"]
        assert message in detail, detail
    # Halves of characters, which JSON can carry and no file. Numbers that are none.
    known = (
        f'"flights":[{one}],"version":"{version_of(client)}","setId":"{id_of(client)}","by":"lt","seen":[]'
    )
    for value in ('"\\ud83d"', "NaN", "1e999", "1" + "0" * 400):
        column = "remark" if value.startswith('"') else "level"
        text = f'{{"column":"{column}","value":{value},{known}}}'
        answer = client.post(f"{recording}/labels/rules", content=text, headers=JSON)
        assert answer.status_code == 422 and "valid dictionary" not in answer.json()["detail"], value
    assert {file: file.read_bytes() for file in folder.rglob("*") if file.is_file()} == before


@pytest.mark.parametrize("trick", TRICKS)
def test_no_name_leads_out_of_the_sets(client, rules, folder, tmp_path, trick):
    """Only names of sets that were found are ever used."""
    outside = tmp_path / "outside"
    shutil.copytree(folder / "rules", outside / "secret")
    before = sorted(tmp_path.rglob("*"))
    content = [(b"content-type", b"application/json")]
    column = json.dumps({"title": "New", "kind": "text", "by": "lt"}).encode()
    for method, address in (
        ("POST", f"/api/labels/{trick}/columns"),
        ("PUT", f"/api/labels/{trick}/columns/rules"),
        ("GET", f"/api/datasets/{DS}/labels/{trick}/rules.arrow"),
        ("GET", f"/api/datasets/{DS}/flights/1/labels/{trick}?version={version_of(client)}"),
        ("GET", f"/api/datasets/{DS}/labels/..%2f..%2foutside%2fsecret/rules.arrow"),
    ):
        status, answer = raw_request(client, method, address, column, content)
        assert status in (307, 404, 405, 422), (address, status, answer)
    assert sorted(tmp_path.rglob("*")) == before


# --- Many at once -----------------------------------------------------------------------------------------------


def test_requests_that_come_at_once_lose_nothing(client, rules, folder):
    """Every answer is a step from one version to the next, so a page can put them together in any order of arrival."""
    ask(client, "POST", "/api/labels", title="Second", by="lt")
    ask(client, "POST", "/api/labels/second/columns", by="lt", title="Remark", kind="text")
    flights, version = flights_of(client), version_of(client)
    begin = {found["name"]: found["version"] for found in client.get("/api/labels").json()["sets"]}

    def one(number: int) -> tuple[str, dict]:
        r = random.Random(number)
        set, by = r.choice(["rules", "rules", "second"]), r.choice(["lt", "ab", "cd"])
        chosen = r.sample(flights, r.randrange(1, 4))
        if number % 10 == 0:
            table(client, "remark", set)
        more = {"note": f"n{number}", "by": by, "version": version}
        return set, label(client, chosen, f"text {number}", "remark", set, **more)

    with ThreadPoolExecutor(16) as pool:
        answers = list(pool.map(one, range(120)))
    for set, now in begin.items():
        steps = {answer["before"]: answer["version"] for name, answer in answers if name == set}
        assert len(steps) == sum(name == set for name, _ in answers)
        for _ in range(len(steps)):
            now = steps.pop(now)
        assert table(client, "remark", set).headers["x-labels-version"] == now
        fresh = LabelSet(folder / set)
        assert not fresh.problems
        written = {line.data["note"] for line in fresh._state.content.lines.values() if line.type is None}
        assert len(written) == sum(name == set for name, _ in answers)
        with_ds = fresh.table("remark", vz.open(client.recording)).arrow.drop(["labelled_at"]).to_pylist()
        assert [
            {k: v for k, v in row.items() if k != "labelled_at"} for row in rows(table(client, "remark", set))
        ] == with_ds


@pytest.fixture(autouse=True)
def _recording(request, data):
    if "client" in request.fixturenames:
        request.getfixturevalue("client").recording = data / "small day"


@pytest.mark.parametrize("seed", range(6))
def test_a_page_that_follows_the_rule_always_shows_what_the_server_has(
    client, rules, folder, seed, monkeypatch
):
    """It puts the rows of an answer into its table if ``before`` is its version, and reads the table again if not. Others
    write into the folder at any time, also at the very moment."""
    r, flights = random.Random(seed), flights_of(client)
    other = LabelSet(folder / "rules")
    ds = vz.open(client.recording)
    numbers = iter(range(1000))

    def others_write() -> None:
        line = json.loads(json.dumps(one_line))
        line |= {"id": f"other{next(numbers)}", "by": "zz", "value": r.choice(["vfr", "ifr", None])}
        line["at"] = vz.labels.model.time_text(time.time_ns() // 1_000_000)
        with open(folder / "rules" / "people" / f"zz.{r.choice(['aaaaaa', 'bbbbbb'])}.jsonl", "a") as stream:
            stream.write(json.dumps(line) + "\n")

    other.set(ds, flights[0], "rules", "vfr", by="lt")
    one_line = next(line.data for line in other._state.content.lines.values() if line.type is None)

    def append(file, lines, real=files.append):
        if r.random() < 0.3:
            others_write()
        added = real(file, lines)
        if r.random() < 0.3:
            others_write()
        return added

    monkeypatch.setattr(files, "append", append)
    found = table(client)
    version, mine, read = found.headers["x-labels-version"], rows(found), 0
    for _ in range(25):
        if r.random() < 0.2:
            others_write()
        chosen, by = r.sample(flights, r.randrange(1, 3)), r.choice(["lt", "ab"])
        answer = label(client, chosen, r.choice(["vfr", "ifr", "unclear", None]), by=by)
        if answer["before"] == version:
            mine = [row for row in mine if row["flight_id"] not in answer["flights"]]
            mine = sorted(mine + as_in_the_table(answer), key=lambda row: row["flight_id"])
            version = answer["version"]
        else:
            found = table(client)
            version, mine, read = found.headers["x-labels-version"], rows(found), read + 1
        truth = table(client)
        if truth.headers["x-labels-version"] == version:
            assert rows(truth) == mine
        else:  # somebody has written after the answer, and the watcher will tell
            assert vz.labels.versions()["rules"] != version
    assert 0 < read < 25


# --- Open pages -------------------------------------------------------------------------------------------------


def test_what_a_page_changes_is_told_once_and_what_others_change_is_noticed(settings, folder, client, rules):
    told = []
    labels = Labels((), told.append)
    recording = settings.library.get(DS)
    flight = flights_of(client)[0]
    from visualizair_server.models import NewLabel, NewLabelColumn

    def give(value, column="rules") -> dict:
        new = {"flights": [flight], "column": column, "value": value, "by": "lt", "seen": []}
        return labels.add("rules", recording, NewLabel(version="", set_id=id_of(client), **new))

    answer = give("vfr")
    assert told == [{"type": "labels", "set": "rules", "columns": ["rules"], "version": answer["version"]}]
    labels.look()
    give("vfr", "remark"), give(None, "route")  # the second one changes nothing
    assert [message["columns"] for message in told] == [["rules"], ["remark"]]
    made = labels.create("Second", "lt")
    column = labels.add_column("second", NewLabelColumn(by="lt", title="A", kind="yesno"))
    assert made["version"] != column["version"]
    assert [(message["set"], message["columns"]) for message in told[2:]] == [(None, None), ("second", None)]
    assert told[-1]["version"] == column["version"]
    labels.look()
    assert len(told) == 4
    # A notebook, a merge, a cloud drive.
    other = LabelSet(folder / "rules")
    other.set(vz.open(recording.path), flight, "rules", "ifr", by="ab")
    labels.look()
    labels.look()
    assert told[4:] == [{"type": "labels", "set": "rules", "columns": None, "version": other.version}]
    # Somebody else and this server between two looks: nobody knows any more in which columns.
    other.set(vz.open(recording.path), flight, "towing", True, by="ab")
    answer = give("ifr")
    assert told[5:] == [{"type": "labels", "set": "rules", "columns": None, "version": answer["version"]}]
    # A disk that says later when a file was written, as some volumes of containers do: one look too many, nothing worse.
    file = next((folder / "rules" / "people").glob("lt.*"))
    os.utime(file, (1_800_000_000, 1_800_000_000))
    labels.look()
    labels.look()
    assert len(told) == 7 and labels.table("rules", "rules", recording).batch.num_rows == 1
    del told[6:]
    shutil.copytree(folder / "second", folder / "third")
    labels.look()
    shutil.rmtree(folder / "third")
    labels.look()
    labels.look()
    assert [(message["set"], message["columns"]) for message in told[6:]] == [(None, None)] * 2


def test_what_was_away_between_two_looks_comes_back_in_a_page_that_saw_it(settings, folder, rules, tmp_path):
    """Such as a network drive that is gone for a second, while the page reads the sets."""
    told = []
    labels = Labels((), told.append)
    news = {"type": "labels", "set": None, "columns": None, "version": vz.labels.version()}
    (folder / "rules").rename(tmp_path / "away")
    assert labels.overview()["sets"] == []
    (tmp_path / "away").rename(folder / "rules")
    labels.look()
    assert told == [news]
    file = next((folder / "rules" / "people").iterdir())
    file.rename(tmp_path / "away")
    labels.overview()
    (tmp_path / "away").rename(file)
    labels.look()
    assert [(message["set"], message["columns"]) for message in told] == [(None, None)] * 2
    # The page reads again, and that is the end of it.
    assert [found["name"] for found in labels.overview()["sets"]] == ["rules"]
    labels.look()
    assert len(told) == 2


def test_open_pages_hear_of_labels(client, rules, folder):
    flight = flights_of(client)[0]
    with client.websocket_connect(f"ws://{HOST}/api/events") as page:
        answer = label(client, flight, "vfr")
        assert page.receive_json() == {
            **{"type": "labels", "set": "rules", "columns": ["rules"], "version": answer["version"]}
        }
        other = LabelSet(folder / "rules")
        other.set(vz.open(client.recording), flight, "rules", "ifr", by="ab")
        assert page.receive_json() == {
            **{"type": "labels", "set": "rules", "columns": None, "version": other.version}
        }
    assert rows(table(client))[0]["agreement"] == "differ"


@pytest.fixture
def times_of_windows(monkeypatch):
    """There a copy keeps the time of the last change, and nothing else tells it from the file that it replaces."""
    monkeypatch.setattr(files, "facts_of", lambda found: (found.st_size, found.st_mtime_ns, 0))


def test_an_older_file_with_its_old_times_is_news(times_of_windows, client, rules, folder):
    first, second = flights_of(client)[:2]
    with client.websocket_connect(f"ws://{HOST}/api/events") as page:
        older = label(client, first, "vfr")["version"]
        (file,) = (folder / "rules" / "people").iterdir()
        content, times = file.read_bytes(), file.stat()
        newer = label(client, second, "ifr")["version"]
        assert len(rows(table(client))) == 2
        copy = file.with_suffix(".copy")
        copy.write_bytes(content)
        os.utime(copy, ns=(times.st_atime_ns, times.st_mtime_ns))
        os.replace(copy, file)
        told = [page.receive_json()["version"] for _ in range(3)]
    assert told == [older, newer, older] and older != newer
    assert [row["value"] for row in rows(table(client))] == ["vfr"]
    (problem,) = ask(client, "GET", "/api/labels")["sets"][0]["problems"]
    assert "1 line that was here before is missing" in problem


# --- When something goes wrong ----------------------------------------------------------------------------------


def ends_well(client, flight) -> None:
    label(client, flight, "ifr")
    assert [row["value"] for row in rows(table(client))] == ["ifr"]


def test_a_full_disk(client, rules, folder, monkeypatch):
    flight = flights_of(client)[0]
    before = {file: file.read_bytes() for file in folder.rglob("*.jsonl")}

    def full(opened, text, write=os.write):
        if not bytes(text).startswith(
            (b'{"id"', b"\n")
        ):  # not one of ours: the server writes other things too
            return write(opened, text)
        write(opened, bytes(text)[:50])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(files.os, "write", full)
    assert "the disk is full" in label(client, flight, "vfr", status=507)["detail"]
    monkeypatch.undo()
    monkeypatch.setenv("XDG_DATA_HOME", str(folder.parent.parent))
    assert {file: file.read_bytes() for file in folder.rglob("*.jsonl")} == before
    assert rows(table(client)) == []
    ends_well(client, flight)


@not_on_windows
def test_a_folder_that_must_not_be_written(client, rules, folder):
    if os.geteuid() == 0:
        pytest.skip("nothing is forbidden to root")
    flight = flights_of(client)[0]
    people = folder / "rules" / "people"
    people.chmod(0o500)
    for file in people.iterdir():
        file.chmod(0o400)
    try:
        assert "Permission denied" in label(client, flight, "vfr", status=500)["detail"]
        (found,) = client.get("/api/labels").json()["sets"]
        assert not found["writable"] and rows(table(client)) == []
        detail = ask(client, "POST", "/api/labels/rules/columns", 500, title="A", kind="text", by="lt")
        assert "not saved" in detail["detail"]
    finally:
        people.chmod(0o700)
        for file in people.iterdir():
            file.chmod(0o600)
    ends_well(client, flight)


def test_a_folder_that_goes_and_comes_back(client, rules, folder):
    flight = flights_of(client)[0]
    label(client, flight, "vfr")
    away = folder.parent / "away"
    folder.rename(away)
    assert "no other one yet" in label(client, flight, "ifr", status=404)["detail"]
    assert client.get("/api/labels").json()["sets"] == []
    assert not folder.exists()
    away.rename(folder)
    assert [row["value"] for row in rows(table(client))] == ["vfr"]
    ends_well(client, flight)


def test_another_program_that_writes_without_end(client, rules, monkeypatch):
    flight = flights_of(client)[0]
    monkeypatch.setattr(files, "_WAIT_S", 0.1)
    go, on = threading.Event(), threading.Event()

    def write() -> None:
        with files.writing():
            on.set()
            go.wait(20)

    other = threading.Thread(target=write)
    other.start()
    on.wait(20)
    try:
        assert "Another program" in label(client, flight, "vfr", status=503)["detail"]
    finally:
        go.set()
        other.join()
    ends_well(client, flight)


def test_damaged_files_and_strange_names_do_not_close_the_rest(client, rules, folder):
    flight = flights_of(client)[0]
    file = next((folder / "rules" / "people").glob("lt.*"))
    with open(file, "ab") as stream:
        stream.write(
            b'{"id":"x","at":"2026-01-01T00:00:00Z","by":"lt","note":"\\ud800"}\n\xff\xfe\n{"id":"half'
        )
    (folder / "rules" / "labels.json").write_text(
        '{"format":"visualizair-labels","version":1,"id":"1","title":"\\ud800 a"}'
    )
    (folder / "newer").mkdir()
    (folder / "newer" / "labels.json").write_text('{"format":"visualizair-labels","version":9}')
    if sys.platform == "linux":
        shutil.copytree(folder / "rules", folder / os.fsdecode(b"caf\xe9"))
    answer = client.get("/api/labels")
    assert answer.status_code == 200, answer.text
    found = {one["name"]: one for one in answer.json()["sets"]}
    assert "newer version" in " ".join(answer.json()["problems"])
    assert "damaged" in " ".join(found["rules"]["problems"])
    assert len(found) == (2 if sys.platform == "linux" else 1)
    ends_well(client, flight)
    detail = label(client, flight, "vfr", set="newer", status=422)["detail"]
    assert "newer version of visualizAIR" in detail


@pytest.mark.parametrize("used_before", [True, False])
def test_a_recording_that_was_replaced_gets_no_labels_for_other_flights(settings, data, folder, used_before):
    """Between the replacement and the moment in which the server notices it, the numbers of the page mean other flights."""
    with serve(settings) as client:
        ask(client, "POST", "/api/labels", title="Rules", by="lt")
        ask(client, "POST", "/api/labels/rules/columns", by="lt", title="Rules", kind="choice", values=VALUES)
        entry = settings.library.get(DS)
        # Without opening the recording in the server, which happens when somebody first asks for a flight.
        flight = vz.open(entry.path).sql("SELECT min(flight_id) FROM flights").fetchall()[0][0]
        if used_before:
            label(client, flight, "vfr", version=entry.version)
        before = {file: file.read_bytes() for file in folder.rglob("*.jsonl")}
        settings.library.refresh = lambda: False
        os.utime(data / "small day" / "manifest.json")
        answer = label(client, flight, "ifr", version=entry.version, status=409)
        # The page has to know it at once: asked for the recording, the server still names the old version.
        assert "Reload the page" in answer["detail"] and answer["field"] == "version"
        address = f"/api/datasets/{DS}/labels/rules/rules.arrow"
        assert client.get(address).status_code == 409
        address = f"/api/datasets/{DS}/flights/{flight}/labels/rules?version={entry.version}"
        assert client.get(address).status_code == 409
        assert {file: file.read_bytes() for file in folder.rglob("*.jsonl")} == before


def test_a_label_never_goes_to_another_set_of_the_same_name(settings, tmp_path):
    """A page sends a label again by itself when the server is back, which may have been started with other folders."""
    mine, others = (
        vz.labels.create("Rules", folder=tmp_path / name, by="lt") for name in ("my sets", "other sets")
    )
    for made in (mine, others):
        made.add_column("Rules", "choice", ["VFR", "IFR"], by="lt")
    assert (mine.name, list(mine.columns)) == (others.name, list(others.columns))
    with serve(replace(settings, labels=(mine.folder,))) as client:
        shown, version, flight = id_of(client), version_of(client), flights_of(client)[0]
        assert shown == mine.id
        label(client, flight, "vfr", setId=shown)
    before = {file: file.read_bytes() for file in tmp_path.rglob("*.jsonl")}
    with serve(replace(settings, labels=(others.folder,))) as client:
        assert version_of(client) == version  # of the recording, which says nothing about the set
        for over in (None, []):
            answer = label(client, flight, "ifr", setId=shown, over=over, status=409)
            assert "is another one now" in answer["detail"] and "field" not in answer
        assert {file: file.read_bytes() for file in tmp_path.rglob("*.jsonl")} == before
        ends_well(client, flight)
    with serve(replace(settings, labels=(mine.folder,))) as client:
        assert label(client, flight, "ifr", setId=shown)["rows"][0]["value"] == "ifr"


def test_a_server_that_is_killed_right_after_its_answers_has_lost_nothing(data, folder):
    confirmed = []
    for _ in range(3):
        process, printed = start_command(data)
        address, token = re.search(r"Open (http://127\.0\.0\.1:\d+)/\?token=(\S{32})\n", printed).groups()
        headers = {"authorization": f"Bearer {token}"}
        with httpx.Client(base_url=address, headers=headers, timeout=20) as client:
            if not confirmed:
                ask(client, "POST", "/api/labels", title="Rules", by="lt")
                ask(client, "POST", "/api/labels/rules/columns", by="lt", title="Remark", kind="text")
            flight, stop = flights_of(client)[0], threading.Event()
            known = {"version": version_of(client), "setId": id_of(client)}

            def give(person, client=client, known=known, stop=stop, flight=flight) -> None:
                number = 0
                while not stop.is_set():
                    text = f"{person} {len(confirmed)} {number}"
                    try:
                        label(client, flight, text, "remark", by=person, **known)
                    except httpx.TransportError:
                        return
                    confirmed.append(text)
                    number += 1

            people = [threading.Thread(target=give, args=(name,)) for name in ("lt", "ab", "cd")]
            for person in people:
                person.start()
            enough = len(confirmed) + 20
            wait_until(lambda enough=enough: len(confirmed) > enough)
            process.kill()
            process.communicate()
            for person in people:
                person.join()
            stop.set()
    found = LabelSet(folder / "rules")
    written = {line.data["value"] for line in found._state.content.lines.values() if line.type is None}
    assert len(confirmed) > 60 and set(confirmed) <= written
    assert len(written) <= len(confirmed) + 9  # written, but killed before the answer
    # And the next start shows them.
    process, printed = start_command(data)
    address, token = re.search(r"Open (http://127\.0\.0\.1:\d+)/\?token=(\S{32})\n", printed).groups()
    try:
        with httpx.Client(base_url=address, headers={"authorization": f"Bearer {token}"}) as client:
            assert client.get("/api/labels").json()["sets"][0]["labels"] == found.labels
    finally:
        stop_command(process)


# --- Where the sets are -----------------------------------------------------------------------------------------


def test_folders_from_the_command_line_and_the_environment(data, tmp_path):
    (tmp_path / "shared").mkdir()
    made = vz.labels.create("Single", folder=tmp_path / "shared", by="lt")
    (tmp_path / "team").mkdir()
    options = ("--labels-from", made.folder, "--labels-from", tmp_path / "later")
    process, printed = start_command(data, *options, VISUALIZAIR_LABELS=str(tmp_path / "team"))
    address, token = re.search(r"Open (http://127\.0\.0\.1:\d+)/\?token=(\S{32})\n", printed).groups()
    try:
        with httpx.Client(base_url=address, headers={"authorization": f"Bearer {token}"}) as client:
            found = client.get("/api/labels").json()
            assert [one["name"] for one in found["sets"]] == ["single"]
            assert found["folder"] == str(tmp_path / "team")
            shutil.copytree(made.folder, tmp_path / "later" / "copy")
            assert [one["name"] for one in client.get("/api/labels").json()["sets"]] == ["copy", "single"]
    finally:
        errors = stop_command(process)
    assert f"--labels-from: {tmp_path / 'later'} is not a folder" in errors


# --- Analyses and exports ---------------------------------------------------------------------------------------


@pytest.fixture
def plugged(settings, tmp_path, monkeypatch):
    """With sets in a folder that only the options of the server name, so that the workers have to be told."""
    monkeypatch.setenv("LABELS_GO", str(tmp_path / "go"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "team").mkdir()
    with serve(replace(settings, plugins=(PLUGINS,), labels=(tmp_path / "team",))) as client:
        ask(client, "POST", "/api/labels", title="Rules", by="lt")
        ask(client, "POST", "/api/labels/rules/columns", by="lt", title="Rules", kind="choice", values=VALUES)
        assert (tmp_path / "team" / "rules").is_dir()
        yield client


def test_stored_results_with_labels_are_out_of_date_after_a_label_and_others_are_not(plugged, tmp_path):
    (tmp_path / "go").touch()
    flights = flights_of(plugged)
    first, plain = run(plugged, "reads-labels.count"), run(plugged, "reads-labels.plain")
    assert facts(plugged, first) == {"VFR": 0}
    assert start_analysis(plugged, "reads-labels.count")["result"] == first["result"]
    label(plugged, flights[:2], "vfr")
    second = run(plugged, "reads-labels.count")
    assert second["result"] != first["result"] and facts(plugged, second) == {"VFR": 2}
    assert start_analysis(plugged, "reads-labels.count")["result"] == second["result"]
    assert start_analysis(plugged, "reads-labels.plain")["result"] == plain["result"]
    described = {plugin["id"]: plugin for plugin in plugged.get("/api/plugins").json()["plugins"]}
    declared = {found["id"]: found["labels"] for found in described["reads-labels"]["analyses"]}
    assert declared == {"count": True, "plain": False}


def test_a_label_during_the_calculation(plugged, tmp_path):
    """The result shows what it has read, and nobody finds it under a name that means other labels."""
    flights = flights_of(plugged)
    job = start_analysis(plugged, "reads-labels.count")
    wait_until(lambda: plugged.get(f"/api/jobs/{job['id']}").json()["progress"] == 0.25)
    label(plugged, flights[0], "vfr")
    (tmp_path / "go").touch()
    first = until(plugged, job)
    assert facts(plugged, first) == {"VFR": 1}
    assert re.fullmatch("[0-9a-f]{32}", first["result"])
    label(plugged, flights[0], None)
    second = run(plugged, "reads-labels.count")
    assert facts(plugged, second) == {"VFR": 0} and re.fullmatch("[0-9a-f]{64}", second["result"])
    assert facts(plugged, first) == {"VFR": 1}


def test_a_refusal_can_repeat_half_a_character(plugged, tmp_path, half="\ud800"):
    """JavaScript cuts an emoji in two, and JSON can say that. UTF-8 cannot, and the answer is in UTF-8."""
    flight = flights_of(plugged)[0]
    recording = f"/api/datasets/{DS}"
    known = {"version": version_of(plugged), "setId": id_of(plugged), "flights": [flight]}
    given = {**known, "column": "rules", "value": "vfr", "by": "lt", "seen": []}
    (tmp_path / "go").touch()
    result = run(plugged, "reads-labels.plain")["result"]
    for address, body, status, message in (
        (f"{recording}/labels/rules", {**given, "column": half}, 404, 'has no column "?"'),
        (f"{recording}/labels/rules", {**given, "by": half}, 422, "short name"),
        (f"{recording}/labels/rules", {**given, "value": half}, 422, "has no value"),
        (f"{recording}/labels/rules", {**given, half: 1}, 422, "Invalid request"),
        (f"/api/results/{result}/show", {"dataset": half}, 404, "the dataset ?"),
    ):
        answer = plugged.post(address, content=json.dumps(body), headers=JSON)
        assert (answer.status_code, message in answer.json()["detail"]) == (status, True), answer.text


WISH = {"set": "rules", "columns": None, "checked": False, "carried": False, "anonymous": False}


def preview(client, status=200, **change) -> dict:
    return ask(client, "POST", f"/api/datasets/{DS}/exports/preview", status, **export_body(client, **change))


def test_an_export_with_labels(plugged, tmp_path):
    flights = flights_of(plugged)
    label(plugged, flights[:3], "vfr", note="Private")
    label(plugged, flights[:2], "vfr", by="ab")
    found = preview(plugged)
    assert (found["withoutLabels"], found["labelColumns"]) == (None, None)
    found = preview(plugged, labels=WISH, wholeFlights=True)
    assert (found["flights"], found["withoutLabels"]) == (3, 1)
    assert found["labelColumns"] == [{"column": "rules", "withoutValue": {"none": 1}}]
    checked = {**WISH, "checked": True, "columns": ["rules"]}
    found = preview(plugged, labels=checked, wholeFlights=True)
    assert (found["flights"], found["withoutLabels"]) == (2, 2)
    assert found["labelColumns"] == [{"column": "rules", "withoutValue": {"none": 1, "one": 1}}]

    job = until(plugged, start_export(plugged, labels=WISH, wholeFlights=True))
    content = files_of(plugged, job)
    assert {"labels/labels.json", "SHA256SUMS", "flights.parquet", "points.parquet"} <= set(content)
    assert {re.sub(r"[0-9a-f]{6}", "*", name) for name in content if name.startswith("labels/people/")} == {
        *("labels/people/lt.*.jsonl", "labels/people/ab.*.jsonl")
    } or sum(name.startswith("labels/people/") for name in content) == 2
    table = pq.read_table(io.BytesIO(content["flights.parquet"])).to_pylist()
    assert {row["rules"] for row in table} == {"vfr"}
    assert sorted(row["rules_agreement"] for row in table) == ["agreed", "agreed", "one"]
    assert json.loads(content["about.json"])["labels"]["set"] == "rules"
    # The label set of the export can be opened as it comes out of the zip file.
    with zipfile.ZipFile(io.BytesIO(plugged.get(f"/api/exports/{job['result']}.zip").content)) as archive:
        archive.extractall(tmp_path / "unpacked")
    ((inner),) = (tmp_path / "unpacked").iterdir()
    copy = LabelSet(inner / "labels")
    assert copy.people == {"ab": 2, "lt": 3} and not copy.problems

    job = until(plugged, start_export(plugged, labels={**checked, "anonymous": True}, wholeFlights=True))
    content = files_of(plugged, job)
    text = b"".join(content[name] for name in content if name.startswith("labels/") or name.endswith("txt"))
    assert b"Private" not in text and b'"by":"lt"' not in text and b'"by":"p1"' in text


def test_wishes_for_labels_that_cannot_be_met(plugged, tmp_path):
    detail = preview(plugged, 404, labels={**WISH, "set": "rulse"})["detail"]
    assert 'did you mean "rules"' in detail
    assert "no column" in preview(plugged, 404, labels={**WISH, "columns": ["none"]})["detail"]
    for name in (str(tmp_path / "team" / "rules"), "../rules", "", "."):
        preview(plugged, 422, labels={**WISH, "set": name})
    # Nobody has labelled anything: an export without a flight has its own sentence, or none at all.
    found = preview(plugged, labels=WISH)
    assert (found["flights"], found["withoutLabels"]) == (0, 4)
