"""Importing from the page: choosing files, what they are, and the import itself."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
import visualizair as vz
from conftest import BEARER, HOST, KILL, OUTSIDE, SYSTEM_FILE, TOP, not_on_windows, write_csv
from starlette.testclient import TestClient
from test_analyses import DS, PLUGINS, is_alive, serve, until, wait_until
from test_command import start as start_command
from test_command import stop as stop_command
from visualizair import cli

from visualizair_server import jobs
from visualizair_server.app import create_app
from visualizair_server.container import example_command
from visualizair_server.imports import Imports, Refused
from visualizair_server.library import Library

UNITS = {"units": {"altitude": "m", "groundspeed": "m/s"}}
AREA = {"west": 9, "south": 53.05, "east": 11, "north": 54}


@pytest.fixture
def files(tmp_path) -> Path:
    """A folder with a recording, from which may be imported."""
    folder = tmp_path / "recordings"
    folder.mkdir()
    write_csv(folder / "tracks.csv")
    for text in (
        "wait",
        "stubborn",
        "leave",
        "good",
        "mistake",
        "in use",
        "left open",
        "wait for inspection",
    ):
        (folder / f"{text}.slow").write_text(text)
    return folder


@pytest.fixture
def client(settings, data, files):
    allowed = Imports.allowed(data, [data], True, [files])
    with serve(replace(settings, imports=allowed, plugins=(PLUGINS / "slow-reader",))) as client:
        yield client


def ask(client: TestClient, file: Path, name="new", options=None, **more) -> dict:
    body = {"paths": [str(file)], "options": options or {}, "name": name} | more
    answer = client.post("/api/imports", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def unfinished(data: Path) -> list[str]:
    return [path.name for path in data.iterdir() if path.name.startswith(".")]


# --- Import -----------------------------------------------------------------------------------------------------


def test_the_same_dataset_as_from_the_command_line(client, data, files, tmp_path):
    inspected = client.post(
        "/api/imports/inspect", json={"paths": [str(files / "tracks.csv")], "options": {}}
    )
    assert inspected.status_code == 200, inspected.text
    found = inspected.json()
    assert (found["reader"], found["files"], found["rows"]) == ("tables", 1, pytest.approx(480, abs=5))
    assert {column["role"] for column in found["columns"]} >= {"time", "latitude", "altitude"}
    assert ("units", "altitude") in [(q["option"], q["key"]) for q in found["questions"]]

    unanswered = until(client, ask(client, files / "tracks.csv"))
    assert unanswered["state"] == "failed" and "units={" not in unanswered["error"]["message"]
    assert found["questions"][0]["text"] in unanswered["error"]["message"]
    assert unanswered["error"]["detail"] is None

    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        job = ask(client, files / "tracks.csv", "My import", UNITS | {"area": AREA, "gap_s": 900})
        assert (job["kind"], job["title"]) == ("import", "Import My import")
        ended = until(client, job)
        assert ended["state"] == "done", ended
        kinds = []
        while "datasets" not in kinds:
            kinds.append(socket.receive_json()["type"])
    assert client.get(f"/api/datasets/{ended['result']}").json()["title"] == "My import"

    arguments = ["import", str(files / "tracks.csv"), "--out", str(tmp_path / "My import"), "--gap-s", "900"]
    arguments += ["--unit", "altitude=m", "--unit", "groundspeed=m/s", "--area", "9,53.05,11,54"]
    assert cli.main(arguments) == 0
    ours, theirs = (json.loads((f / "My import" / "manifest.json").read_text()) for f in (data, tmp_path))
    assert ours.pop("created") and theirs.pop("created")
    assert ours == theirs
    for file in ours["files"]:
        content = [(f / "My import" / file["path"]).read_bytes() for f in (data, tmp_path)]
        assert content[0] == content[1]
    assert unfinished(data) == []


def test_readers_of_plugins_work_too(client, files):
    found = client.post("/api/imports/inspect", json={"paths": [str(files / "good.slow")], "options": {}})
    assert found.json()["reader"] == "slow"
    ended = until(client, ask(client, files / "good.slow"))
    assert ended["state"] == "done" and ended["result"] == "new"
    # The process of an import ends with it, because it may have used a lot of memory.
    pid = int(client.get("/api/datasets/new").json()["sources"][0]["name"])
    wait_until(lambda: not is_alive(pid))


def test_a_mistake_in_a_reader(client, data, files):
    ended = until(client, ask(client, files / "mistake.slow"))
    assert ended["state"] == "failed" and ended["error"]["message"] == "KeyError: 'missing'"
    assert "in read" in ended["error"]["detail"]
    assert unfinished(data) == []


def test_overwriting(client, data, files):
    refused = client.post(
        "/api/imports", json={"paths": [str(files / "good.slow")], "options": {}, "name": "small day"}
    )
    assert refused.status_code == 409 and "already something called small day" in refused.json()["detail"]
    ended = until(client, ask(client, files / "good.slow", "small day", overwrite=True))
    assert (ended["state"], ended["result"]) == ("done", DS)
    assert client.get(f"/api/datasets/{DS}").json()["flights"] == 1
    (data / "folder").mkdir()
    (data / "folder" / "thesis.txt").write_text("important")
    ended = until(client, ask(client, files / "good.slow", "folder", overwrite=True))
    assert ended["state"] == "failed" and "not a visualizair dataset" in ended["error"]["message"]
    assert (data / "folder" / "thesis.txt").exists()


def progress_of(client, job) -> str:
    wait_until(lambda: "Slow" in client.get(f"/api/jobs/{job['id']}").json()["text"])
    return client.get(f"/api/jobs/{job['id']}").json()["text"]


def test_one_import_at_a_time_and_cancel(client, data, files):
    first, second = ask(client, files / "wait.slow", "one"), ask(client, files / "good.slow", "two")
    progress_of(client, first)
    assert client.get(f"/api/jobs/{second['id']}").json()["state"] == "waiting"
    assert len(unfinished(data)) == 1
    again = {"paths": [str(files / "good.slow")], "options": {}, "name": "one"}
    assert client.post("/api/imports", json=again).status_code == 423  # 409 is for a name that is taken
    # Looking at other files does not wait for the import.
    found = client.post("/api/imports/inspect", json={"paths": [str(files / "good.slow")], "options": {}})
    assert found.status_code == 200
    client.delete(f"/api/jobs/{first['id']}")
    ended = until(client, first)
    assert (ended["state"], ended["error"]) == ("cancelled", None)
    assert until(client, second)["state"] == "done"
    assert unfinished(data) == [] and not (data / "one").exists()


@pytest.mark.parametrize("trouble", ["stubborn", "leave"])
def test_an_import_whose_process_has_to_be_ended_leaves_nothing(client, data, files, trouble, monkeypatch):
    monkeypatch.setattr(jobs, "CANCEL_IMPORT_SECONDS", 1)
    before = {file: file.read_bytes() for file in (data / "small day").rglob("*") if file.is_file()}
    job = ask(client, files / f"{trouble}.slow", "small day", overwrite=True)
    if trouble == "stubborn":
        progress_of(client, job)
        assert len(unfinished(data)) == 1
        client.delete(f"/api/jobs/{job['id']}")
    ended = until(client, job)
    assert ended["state"] == ("cancelled" if trouble == "stubborn" else "failed")
    assert trouble == "stubborn" or "exit code 4" in ended["error"]["message"]
    assert unfinished(data) == []
    assert all(file.read_bytes() == content for file, content in before.items())


def test_what_a_reader_keeps_open_is_removed_when_its_process_has_ended(client, data, files):
    ended = until(client, ask(client, files / "left open.slow"))
    assert ended["state"] == "failed" and ended["error"]["message"] == "ValueError: a mistake"
    assert unfinished(data) == []


def test_a_finished_import_that_cannot_take_its_place_is_kept(client, data, files):
    """Windows moves no folder while another program has a file in it open. The message names where the new one is."""
    ended = until(client, ask(client, files / "in use.slow", "small day", overwrite=True))
    assert ended["state"] == "failed" and "could not be replaced" in ended["error"]["message"], ended
    (kept,) = unfinished(data)
    assert kept in ended["error"]["message"] and list((data / kept).glob("*/manifest.json"))
    assert client.get(f"/api/datasets/{DS}").json()["flights"] == 4


def test_the_old_dataset_comes_back_if_the_end_was_in_between(data):
    work = data / ".small day.import-x"
    (work / "dataset").mkdir(parents=True)
    (data / "small day").rename(work / "replaced")
    jobs._clean_up(work, data / "small day")
    assert (data / "small day" / "manifest.json").exists() and not work.exists()


def test_what_a_killed_server_has_left_is_removed_a_day_later(settings, data):
    for name, age in (("small day", 2), ("other", 2), ("new", 0)):
        work = data / f".{name}.import-x"
        (work / "dataset").mkdir(parents=True)
        if name == "small day":
            (data / name).rename(work / "replaced")
        os.utime(work, (time.time() - age * 24 * 3600,) * 2)
    with TestClient(create_app(settings), base_url=f"http://{HOST}", headers=BEARER) as client:
        wait_until(lambda: len(unfinished(data)) == 1)
        assert client.get("/api/datasets").status_code == 200
    assert (data / "small day" / "manifest.json").exists() and unfinished(data) == [".new.import-x"]


def test_a_finished_dataset_is_never_removed(settings, data):
    """An import that could not swap its dataset in has told the user where it is."""
    for name in ("small day", "new"):
        shutil.copytree(data / "small day", data / f".{name}.import-x" / "dataset")
    (data / "small day").rename(data / ".small day.import-x" / "replaced")
    (data / ".half.import-x" / "dataset").mkdir(parents=True)
    (data / ".half.import-x" / "dataset" / "manifest.json").write_text('{"format": "visu')
    for name in unfinished(data):
        os.utime(data / name, (time.time() - 48 * 3600,) * 2)
    jobs.Jobs(settings.library, None, None, settings.results, settings.imports, None, None).clean()
    assert sorted(unfinished(data)) == [".new.import-x", ".small day.import-x"]
    for folder in (".new.import-x/dataset", ".small day.import-x/dataset", "small day"):
        assert vz.open(data / folder).manifest["counts"]


def real_server(data: Path, files: Path) -> tuple[subprocess.Popen, str]:
    server, printed = start_command(
        *(data, "--import-from", files, "--plugins", PLUGINS / "slow-reader"),
        VISUALIZAIR_TOKEN="a-token-for-the-tests",
    )
    return server, re.search(r"Open (http://[^/]+)", printed)[1]


def test_an_inspection_that_nobody_waits_for_is_ended(data, files):
    server, address = real_server(data, files)
    try:
        with httpx.Client(base_url=address, headers=BEARER, timeout=20) as client:
            body = {"paths": [str(files / "wait for inspection.slow")], "options": {}}
            with pytest.raises(httpx.ReadTimeout):
                client.post("/api/imports/inspect", json=body, timeout=2.5)
            # The next one can only be answered if the place is free again.
            body["paths"] = [str(files / "good.slow")]
            assert client.post("/api/imports/inspect", json=body).json()["reader"] == "slow"
    finally:
        stop_command(server)


def test_a_server_that_ends_or_is_killed_leaves_no_unfinished_import(data, files):
    for how in (KILL,) if sys.platform == "win32" else (signal.SIGINT, KILL):
        server, address = real_server(data, files)
        try:
            with httpx.Client(base_url=address, headers=BEARER) as client:
                job = ask(client, files / "wait.slow", "one")
                pid = int(progress_of(client, job).split()[1])
            assert len(unfinished(data)) == 1 and is_alive(pid)
            server.send_signal(how)
            server.wait(20)
        finally:
            server.kill()  # does nothing if it has ended
        wait_until(lambda pid=pid: not is_alive(pid), 5)
        assert unfinished(data) == []


# --- Choosing files ---------------------------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path) -> Path:
    home = tmp_path / "home"
    (home / "data" / "day").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "key").write_text("SECRET")
    (home / "data" / "b.csv").write_text("12345")
    (home / "data" / "A.csv").write_text("")
    (home / "data" / ".hidden.csv").write_text("")
    (tmp_path / "home2").mkdir()
    (tmp_path / "home2" / "key").write_text("SECRET")
    (home / "data" / "inside").symlink_to(home / "data" / "day")
    (home / "data" / "outside").symlink_to(tmp_path / "home2")
    (home / "data" / "secret").symlink_to(home / ".ssh" / "key")
    (home / "data" / "circle").symlink_to(home / "data" / "circle")
    (home / "data" / "nowhere").symlink_to(home / "data" / "gone")
    if hasattr(os, "mkfifo"):
        os.mkfifo(home / "data" / "pipe")
    return home


def test_what_is_listed(tree):
    allowed = Imports.allowed(tree, [], True, [tree])
    top = allowed.listing(None)
    assert (top.path, top.parent) == (str(tree), None)
    assert [folder.name for folder in top.folders] == ["data"]
    data = allowed.listing(top.folders[0].path)
    assert data.parent == str(tree)
    assert [folder.name for folder in data.folders] == ["day", "inside"]
    assert [(file.name, file.bytes) for file in data.files] == [("A.csv", 0), ("b.csv", 5)]
    assert allowed.listing(str(tree / "data" / "inside")).path == str(tree / "data" / "day")


def test_links_in_a_circle_in_older_versions_of_python(tree, monkeypatch):
    """Before Python 3.13, ``resolve`` raises. The folder with such a link must still be listed."""
    resolve = Path.resolve

    def older(path, strict=False):
        if path.name == "circle":
            raise RuntimeError(f"Symlink loop from {path}")
        return resolve(path, strict)

    monkeypatch.setattr(Path, "resolve", older)
    allowed = Imports.allowed(tree, [], True, [tree])
    assert [folder.name for folder in allowed.listing(str(tree / "data")).folders] == ["day", "inside"]
    with pytest.raises(Refused, match="is a link to a place"):
        allowed.files([str(tree / "data")])


@pytest.mark.parametrize(
    ("path", "status"),
    [
        *(("{home}/..", 403), ("{home}2", 403), (str(TOP), 403), (OUTSIDE, 403)),
        (str(TOP / "nothing" / "there"), 403),
        *(("{home}/.ssh", 403), ("{home}/data/outside", 403), ("{home}/data/outside/key", 403)),
        *(("{home}/data/secret", 403), ("{home}/data/../../home2", 403)),
        ("~nobody-has-this-name" if os.name == "nt" else "~root", 403),
        *(("{home}/data/none", 404), ("{home}/data/nowhere", 404), ("data", 422), ("..", 422)),
        *(("{home}/a\0b", 422), ("{home}/data/circle", 404)),
        # Windows takes it for a folder beside that of the user.
        pytest.param("~nobody-has-this-name", 422, marks=not_on_windows),
        ("{home}/data/b.csv", 422),
    ],
)
def test_paths_that_are_refused(tree, path, status):
    with pytest.raises(Refused) as refused:
        Imports.allowed(tree, [], True, [tree]).listing(path.format(home=tree))
    # Before Python 3.13, links in a circle are an unusable path and not a missing one.
    assert refused.value.status == status or (path.endswith("circle") and refused.value.status == 422)
    assert "SECRET" not in str(refused.value)


def test_links_behind_a_link_lead_nowhere_either(tree):
    chosen, linked = tree / "chosen", tree / "data" / "day"
    chosen.mkdir()
    (chosen / "linked").symlink_to(linked)
    (linked / "back").symlink_to(chosen)  # a circle must not be followed forever
    allowed = Imports.allowed(tree, [], True, [tree])
    assert allowed.files([str(chosen)]) == [chosen]
    (linked / ".venv").mkdir()  # nothing in there is imported
    (linked / ".venv" / "python").symlink_to(tree.parent / "home2" / "key")
    (chosen / "above").symlink_to(tree)  # with the link "outside" somewhere in it, but nobody goes there
    assert allowed.files([str(chosen)]) == [chosen]
    (tree / "disk" / "day").mkdir(parents=True)
    (tree / "disk" / "day" / "up").symlink_to(tree / "disk")  # this one leads to something new
    (chosen / "disk").symlink_to(tree / "disk" / "day")
    assert allowed.files([str(chosen)]) == [chosen]
    (tree / "disk" / "out").symlink_to(tree.parent / "home2")
    with pytest.raises(Refused, match="out is a link to a place"):
        allowed.files([str(chosen)])


def test_links_in_chosen_folders_and_wildcards_lead_nowhere(tree):
    allowed = Imports.allowed(tree, [], True, [tree])
    with pytest.raises(Refused, match="is a link to a place"):
        allowed.files([str(tree / "data")])
    assert allowed.files([str(tree / "data" / "day"), str(tree / "data" / "inside")]) == [
        tree / "data" / "day"
    ]
    for path in (tree / "data" / "*.csv", tree / "data" / "b.csv" / "x"):
        with pytest.raises(Refused):
            allowed.files([str(path)])


def test_large_folders_are_cut(tree, monkeypatch):
    monkeypatch.setattr("visualizair_server.imports.MAX_ENTRIES", 1)
    found = Imports.allowed(tree, [], True, [tree]).listing(str(tree / "data"))
    assert found.truncated and (len(found.folders), len(found.files)) == (1, 1)


def test_from_where_and_whereto(tree, data, monkeypatch):
    monkeypatch.setenv("USERPROFILE" if os.name == "nt" else "HOME", str(tree))
    here = Imports.allowed(data, [data], True)
    assert here.folders == (tree, data) and here.reason is None
    others = Imports.allowed(data, [data], False)
    assert "--import-from" in others.reason and others.folders == ()
    assert Imports.allowed(data, [data], False, [tree]).folders == (tree,)
    assert "single datasets" in Imports.allowed(None, [data], True).reason
    with pytest.raises(Refused) as refused:
        others.listing(None)
    assert refused.value.status == 403
    assert Library([data / "small day"]).folder_for_new() is None
    assert Library([data / "small day", tree, data]).folder_for_new() == tree
    if os.name == "nt":  # there it is still possible to write
        return
    data.chmod(0o500)
    try:
        assert "cannot be written" in Imports.allowed(data, [data], True).reason
    finally:
        data.chmod(0o700)


# --- Names and options ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "",
        " ",
        ".",
        "..",
        ".x",
        "a/b",
        "../x",
        "a\\b",
        "/tmp/x",
        "a\0",
        "a\nb",
        "x" * 81,
        "c:",
        "~",
        "a?",
        "aux",
    ],
)
def test_names_that_are_no_folders(client, files, data, name):
    before = sorted(data.parent.rglob("*"))
    body = {"paths": [str(files / "good.slow")], "options": {}, "name": name}
    assert client.post("/api/imports", json=body).status_code == 422
    assert sorted(data.parent.rglob("*")) == before


def test_a_name_that_is_a_link(client, files, data, tmp_path):
    shutil.copytree(data / "small day", tmp_path / "elsewhere")
    (data / "link").symlink_to(tmp_path / "elsewhere")
    body = {"paths": [str(files / "good.slow")], "options": {}, "name": "link", "overwrite": True}
    refused = client.post("/api/imports", json=body)
    assert refused.status_code == 422 and "is a link" in refused.json()["detail"]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"threads": 1}, "'threads' is not an import option of the page"),
        ({"memory_limit": "1GB"}, "'memory_limit' is not"),
        ({"overwrite": True}, "'overwrite' is not"),
        ({"profile": "/etc/passwd"}, "not the name of a table profile"),
        ({"profile": "../x.toml"}, "not the name of a table profile"),
        ({"profile": ["x"]}, "not the name of a table profile"),
        ({"gap_s": -1}, "gap_s"),
        ({"area": [1, 2, 3]}, "four numbers"),
        ({"start": 20250710}, "needs a time"),
    ],
)
@pytest.mark.parametrize("address", ["/api/imports", "/api/imports/inspect"])
def test_options_that_the_page_cannot_set(client, files, address, options, message):
    body = {"paths": [str(files / "tracks.csv")], "options": options, "name": "x"}
    answer = client.post(address, json=body)
    assert answer.status_code == 422 and message in answer.json()["detail"], answer.text


def test_files_that_nobody_can_read_are_explained(client, files):
    (files / "text.csv").write_text("no table at all")
    body = {"paths": [str(files / "text.csv")], "options": {}}
    answer = client.post("/api/imports/inspect", json=body)
    assert answer.status_code == 422 and "Traceback" not in answer.text
    outside = client.post("/api/imports/inspect", json={"paths": [SYSTEM_FILE], "options": {}})
    assert outside.status_code == 403
    assert client.post("/api/imports/inspect", json={"paths": [], "options": {}}).status_code == 422


def test_the_page_knows_where_it_may_import_from(client, data, files):
    assert client.get("/api/config").json()["imports"] == {
        "enabled": True,
        "reason": None,
        "folders": [str(files)],
        "container": False,
        "example": example_command(data),
    }
