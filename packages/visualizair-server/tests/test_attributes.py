"""Attributes of flights: calculated once for the whole recording, stored like the result of an analysis."""

import shutil
import threading
from dataclasses import replace

import pyarrow as pa
import pytest
from conftest import HOST
from test_analyses import DS, PLUGINS, change, run, serve, until, wait_until

from visualizair_server.library import Library
from visualizair_server.results import Results


@pytest.fixture(scope="module")
def shared(imported, tmp_path_factory):
    """One server for all tests that change no files."""
    from visualizair_server.app import Settings

    folder = tmp_path_factory.mktemp("shared")
    shutil.copytree(imported, folder / "data" / "small day")
    settings = Settings(
        library=Library([folder / "data"]),
        token="a-token-for-the-tests",
        style=folder / "style.toml",
        plugins=(PLUGINS / "events",),
        results=Results(folder / "results"),
    )
    with serve(settings) as client:
        yield client


@pytest.fixture
def own(settings, tmp_path, monkeypatch):
    """Settings with a copy of the plugin that the test may change, and a store that no other test has filled."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("EVENTS_GO", str(tmp_path / "go"))
    shutil.copytree(PLUGINS / "events", tmp_path / "plugins" / "events")
    return replace(settings, plugins=(tmp_path / "plugins",))


def ask(client, name, dataset=DS) -> dict:
    answer = client.post("/api/attributes", json={"dataset": dataset, "name": name})
    assert answer.status_code == 200, answer.text
    return answer.json()


def table(client, job) -> tuple[dict, pa.RecordBatch]:
    assert job["state"] == "done", job
    info = client.get(f"/api/results/{job['result']}").json()
    (entry,) = info["tables"]
    content = client.get(f"/api/results/{job['result']}/tables/{entry['name']}.arrow").content
    (batch,) = pa.ipc.open_stream(content)
    return info, batch


def test_the_page_knows_the_attributes_of_plugins(shared):
    plugins = {plugin["id"]: plugin for plugin in shared.get("/api/plugins").json()["plugins"]}
    assert plugins["events"]["attributes"][0] == {
        "id": "halves",
        "title": "Some events",
        "description": "Two rows for each flight but the first.",
        "labels": False,
    }
    assert plugins["density"]["attributes"] == []


def test_a_table_is_stored_and_found_again(shared):
    first = until(shared, ask(shared, "events.halves"))
    assert (first["kind"], first["title"], first["progress"]) == ("attributes", "Some events", 1)
    info, batch = table(shared, first)
    assert (info["analysis"], info["dataset"], info["scope"]["flights"]) == ("events.halves", DS, 4)
    assert info["datasetVersion"] == shared.get(f"/api/datasets/{DS}").json()["version"]
    assert info["tables"][0]["columns"][-1]["title"] == "Height"
    assert [column["event"] for column in info["tables"][0]["columns"]] == [False] * 3
    rows = batch.to_pylist()
    ids = [row["flight_id"] for row in rows]
    assert len(rows) == 6 and ids == sorted(ids) and len(set(ids)) == 3
    assert {(row["half"], row["height"]) for row in rows if row["flight_id"] == ids[0]} == {
        ("first", 1500),
        ("second", 1500),
    }
    again = ask(shared, "events.halves")
    assert (again["state"], again["result"]) == ("done", first["result"]) and again["id"] != first["id"]


def test_a_job_is_done_as_a_whole_also_while_the_server_still_tidies_up(own, monkeypatch):
    asked, answered = threading.Event(), threading.Event()
    discard = own.results.discard

    def slow(work):
        asked.set()
        answered.wait(20)
        discard(work)

    monkeypatch.setattr(own.results, "discard", slow)
    with serve(own) as client:
        job = ask(client, "events.halves")
        assert asked.wait(20)
        now = client.get(f"/api/jobs/{job['id']}").json()
        answered.set()
        assert (now["state"], now["progress"], now["text"]) == ("done", 1, "") and now["result"]


def test_the_page_gets_all_rows(shared):
    """Unlike the tables of analyses, which are cut at two million rows."""
    info, batch = table(shared, until(shared, ask(shared, "events.many")))
    assert (batch.num_rows, info["tables"][0]["truncated"]) == (2_100_000, False)


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("too-many", "5,000,000"),
        ("unknown-flight", "99"),
        ("mistake", "KeyError: 'missing' (plugin.py, line"),
    ],
)
def test_mistakes_end_in_a_failed_job(shared, name, message):
    job = until(shared, ask(shared, f"events.{name}"))
    assert job["state"] == "failed" and message in job["error"]["message"], job
    assert job["result"] is None


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"name": "events.nothing"}, 404, "There are no attributes 'events.nothing'"),
        ({"name": "events.uses"}, 404, "There are no attributes 'events.uses'"),  # that one is an analysis
        ({"name": "events.halves", "dataset": "none"}, 404, "There is no dataset 'none'"),
        ({"name": "events.halves", "scope": {}}, 422, "scope"),
        ({}, 422, "name"),
        ({"name": "points." + "a" * 300}, 422, "name"),
        ({"name": "points.nothing"}, 404, "nothing"),
        ({"name": "points.time"}, 404, "time"),  # a column, but no value to filter by
        ({"name": "points"}, 404, "points"),
        ({"name": "labels.rules.rules"}, 404, "Labels are not calculated"),
    ],
)
def test_wrong_requests(shared, body, status, message):
    answer = shared.post("/api/attributes", json={"dataset": DS} | body)
    assert answer.status_code == status and message in answer.json()["detail"], answer.text


def test_a_column_of_the_positions(shared):
    """Calculated when it is asked for, stored like the attributes of plugins."""
    first = until(shared, ask(shared, "points.squawk"))
    assert (first["kind"], first["title"]) == ("attributes", "Squawk")
    info, batch = table(shared, first)
    assert info["analysis"] == "points.squawk"
    assert [column["name"] for column in info["tables"][0]["columns"]] == ["flight_id", "value", "share"]
    assert all(0 < share <= 100 for share in batch.column("share").to_pylist())
    assert ask(shared, "points.squawk")["result"] == first["result"]


def test_the_same_request_twice_at_once_is_one_job(own, tmp_path):
    with serve(own) as client:
        first = ask(client, "events.wait")
        assert ask(client, "events.wait")["id"] == first["id"]
        until(client, first, "running")
        assert ask(client, "events.wait")["id"] == first["id"]
        (tmp_path / "go").touch()
        assert until(client, first)["state"] == "done"
        assert ask(client, "events.wait")["state"] == "done"


def test_a_cancel_and_a_new_try(own, tmp_path):
    with serve(own) as client:
        first = ask(client, "events.wait")
        wait_until(lambda: client.get(f"/api/jobs/{first['id']}").json()["progress"] == 0.25)
        client.delete(f"/api/jobs/{first['id']}")
        assert until(client, first)["state"] == "cancelled"
        (tmp_path / "go").touch()
        second = until(client, ask(client, "events.wait"))
        assert second["state"] == "done" and second["id"] != first["id"]


def test_a_plugin_that_was_changed_calculates_anew(own, tmp_path):
    (tmp_path / "go").touch()
    with serve(own) as client, client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        first = until(client, ask(client, "events.wait"))
        used = run(client, "events.uses")
        change(tmp_path / "plugins" / "events" / "plugin.py", "'old' AS value", "'new' AS value")
        second = until(client, ask(client, "events.wait"))
        assert second["result"] != first["result"]
        assert table(client, second)[1].to_pylist()[0]["value"] == "new"
        # An analysis can use the attributes, so its result is out of date too.
        assert run(client, "events.uses")["result"] != used["result"]
        while socket.receive_json()["type"] != "plugins":
            pass


def test_a_dataset_that_was_replaced(own, data, tmp_path):
    with serve(own) as client:
        job = ask(client, "events.wait")
        until(client, job, "running")
        version = client.get(f"/api/datasets/{DS}").json()["version"]
        (data / "small day" / "manifest.json").touch()
        (tmp_path / "go").touch()
        ended = until(client, job)
        assert ended["state"] == "failed" and "was replaced" in ended["error"]["message"]
        wait_until(lambda: client.get(f"/api/datasets/{DS}").json()["version"] != version)
        again = until(client, ask(client, "events.wait"))
        info, _ = table(client, again)
        assert info["datasetVersion"] == client.get(f"/api/datasets/{DS}").json()["version"]
