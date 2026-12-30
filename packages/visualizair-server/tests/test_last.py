"""What was open last: over a restart, damaged, on a disk that is full or gone, and with a start without a folder."""

import json
import os
import re
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import BEARER, HOST, not_on_windows
from starlette.testclient import TestClient
from test_command import start, stop

from visualizair_server import command
from visualizair_server.app import MAX_BODY, create_app
from visualizair_server.last import Last
from visualizair_server.library import Library
from visualizair_server.sessions import Sessions, _digest, dataset_digest

DAY = "small-day-342b42"
NOTHING = {"place": None, "dataset": None, "general": None}
GENERAL = {"version": 1, "view": "3d", "aero": {"sets": ["a"]}}
STATE = {"version": 1, "filter": {"text": "Köln"}, "camera": {"zoom": 7.5}}


def opened(client):
    """What was open last, without the number of this start."""
    answer = client.get("/api/last").json()
    assert re.fullmatch("[0-9a-f]{16}", answer.pop("run"))
    return answer


def put(client, dataset=DAY, general=GENERAL, state=STATE):
    return client.put("/api/last", json={"dataset": dataset, "general": general, "state": state})


@pytest.fixture
def restarted(settings):
    """Another server with the same folder, for example tomorrow."""
    opened = []

    def client(folders=None, **options):
        library = Library(folders) if folders else settings.library
        new = replace(settings, library=library, last=Last(settings.last._folder, **options))
        opened.append(new)
        return TestClient(create_app(new), base_url=f"http://{HOST}", headers=BEARER)

    return client


# --- HTTP -------------------------------------------------------------------------------------------------------


def test_at_first_nothing_is_known(client, settings):
    assert opened(client) == NOTHING
    for path in ("/api/last/state", f"/api/last/state?dataset={DAY}"):
        answer = client.get(path)
        assert answer.status_code == 200 and answer.json() is None
    assert not settings.last._folder.exists()  # reading writes nothing


def test_the_next_start_goes_on(client, restarted, data):
    answer = put(client)
    assert answer.status_code == 204 and answer.content == b""
    for each in (client, restarted()):
        assert opened(each) == {"place": "recording", "dataset": DAY, "general": GENERAL}
        assert each.get(f"/api/last/state?dataset={DAY}").json() == STATE
        assert each.get("/api/last/state").json() is None


def test_every_recording_and_the_airspaces_have_their_own_state(client, settings, data):
    shutil.copytree(data / "small day", data / "another")
    settings.library.refresh()
    put(client)
    put(client, "another", {"version": 1}, {"a": 1})
    put(client, None, {"version": 2}, {"a": 2})
    assert opened(client) == {"place": "airspace", "dataset": None, "general": {"version": 2}}
    assert client.get(f"/api/last/state?dataset={DAY}").json() == STATE
    assert client.get("/api/last/state?dataset=another").json() == {"a": 1}
    assert client.get("/api/last/state").json() == {"a": 2}


def test_nothing_of_it_is_in_the_folder_of_the_recording(client, settings, data):
    before = sorted(data.rglob("*"))
    put(client)
    assert sorted(data.rglob("*")) == before
    names = [file.name for file in settings.last._folder.iterdir()]
    assert len(names) == 2 and "start.json" in names


def test_a_recording_that_is_not_served_now(client, restarted, data, tmp_path):
    put(client)
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(data / "small day", elsewhere / "small day")
    other = restarted([elsewhere])
    assert opened(other) == {"place": "recording", "dataset": None, "general": GENERAL}
    assert other.get(f"/api/last/state?dataset={DAY}").json() is None  # the same name, but another recording


@not_on_windows
def test_the_recording_is_found_on_another_way(client, restarted, data, tmp_path):
    put(client)
    (tmp_path / "link").symlink_to(data)
    linked = restarted([tmp_path / "link"])
    assert opened(linked)["dataset"] == DAY
    assert linked.get(f"/api/last/state?dataset={DAY}").json() == STATE
    other = restarted([data / ".." / data.name])
    assert other.get("/api/last").json()["dataset"] == DAY
    assert other.get(f"/api/last/state?dataset={DAY}").json() == STATE


def test_views_are_found_when_the_folder_is_named_from_next_door(data, tmp_path):
    views, typed = Sessions(tmp_path / "views"), data / ".." / data.name / "small day"
    old = tmp_path / "views" / dataset_digest(data / "small day")
    views.save(typed, "x", {"a": 1})
    assert views.load(data / "small day", "x") == {"a": 1} and old.is_dir()


@not_on_windows
def test_views_are_found_through_a_link_also_those_of_older_versions(data, tmp_path):
    views, link = Sessions(tmp_path / "views"), tmp_path / "link"
    link.symlink_to(data)
    views.save(data / "small day", "x", {"a": 1})
    new = tmp_path / "views" / dataset_digest(data / "small day")
    new.rename(tmp_path / "views" / _digest(str(link / "small day")))
    assert views.load(link / "small day", "x") == {"a": 1} == views.load(data / "small day", "x")


def test_a_view_of_other_files_is_not_kept(client, restarted, data, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(data / "small day", elsewhere / "small day")
    other = restarted([elsewhere])
    old, new = (each.get(f"/api/datasets/{DAY}").json()["version"] for each in (client, other))
    late = {"dataset": DAY, "general": GENERAL, "state": STATE, "version": old}
    # The page of the first server, which has ended.
    answer = other.put("/api/last", json=late)
    assert answer.status_code == 409 and "replaced" in answer.json()["detail"]
    assert opened(other) == NOTHING and other.get(f"/api/last/state?dataset={DAY}").json() is None
    assert other.put("/api/last", json=late | {"version": new}).status_code == 204
    assert other.get(f"/api/last/state?dataset={DAY}").json() == STATE


def test_mistakes_in_a_request(client):
    assert put(client, "none").status_code == 404
    assert client.get("/api/last/state?dataset=none").status_code == 404
    assert client.get("/api/last/state?dataset=").status_code == 404
    whole = {"dataset": DAY, "general": {}, "state": {}}
    for wrong in (
        *({name: value for name, value in whole.items() if name != left} for left in whole),
        *(whole | {"state": value} for value in ([], "x")),
        whole | {"path": "/etc"},
        whole | {"general": 5},
    ):
        answer = client.put("/api/last", json=wrong)
        assert answer.status_code == 422 and isinstance(answer.json()["detail"], str)
    for number in ("NaN", "1e999"):
        body = json.dumps(whole | {"state": {"a": 5}}).replace("5", number)
        answer = client.put("/api/last", content=body, headers={"content-type": "application/json"})
        assert answer.status_code == 422 and "cannot be kept" in answer.json()["detail"]
    assert opened(client) == NOTHING


def test_thousands_of_brackets(client):
    body = json.dumps({"dataset": DAY, "general": {}, "state": {"a": 5}}).replace(
        "5", "[" * 100_000 + "]" * 100_000
    )
    answer = client.put("/api/last", content=body, headers={"content-type": "application/json"})
    if answer.status_code == 204:  # Python 3.14 takes as many as there is room for on the stack
        assert client.get(f"/api/last/state?dataset={DAY}").status_code == 200
        assert opened(client)["dataset"] == DAY
    else:
        assert answer.status_code in (400, 422) and isinstance(answer.json()["detail"], str)
        assert opened(client) == NOTHING
    assert put(client, state={"a": 1}).status_code == 204
    assert client.get(f"/api/last/state?dataset={DAY}").json() == {"a": 1}


def test_a_long_list_of_flights(client):
    state = {"filter": {"flights": list(range(100_000, 230_000))}}
    assert put(client, state=state).status_code == 204
    assert client.get(f"/api/last/state?dataset={DAY}").json() == state
    assert put(client, state={"a": "x" * MAX_BODY}).status_code == 413
    assert client.get(f"/api/last/state?dataset={DAY}").json() == state


def test_half_a_character_comes_back(client):
    """JavaScript cuts an emoji in two, and JSON can say that. UTF-8 cannot."""
    body = json.dumps({"dataset": DAY, "general": {"a": "\ud83d"}, "state": {"text": "\ud83d"}})
    answer = client.put("/api/last", content=body, headers={"content-type": "application/json"})
    assert answer.status_code == 204
    assert client.get("/api/last").json()["general"] == {"a": "\ud83d"}
    assert client.get(f"/api/last/state?dataset={DAY}").json() == {"text": "\ud83d"}


def test_fresh(client, restarted, settings, data):
    shutil.copytree(data / "small day", data / "another")
    settings.library.refresh()
    put(client)
    put(client, "another")
    put(client, None)
    kept = {file: file.read_bytes() for file in settings.last._folder.iterdir()}
    fresh = restarted(fresh=True)
    assert opened(fresh) == NOTHING
    for path in ("/api/last/state", f"/api/last/state?dataset={DAY}"):
        assert fresh.get(path).json() is None
    assert {file: file.read_bytes() for file in settings.last._folder.iterdir()} == kept
    put(fresh, DAY, {}, {"new": 1})
    assert opened(fresh) == {"place": "recording", "dataset": DAY, "general": {}}
    assert fresh.get(f"/api/last/state?dataset={DAY}").json() == {"new": 1}
    assert fresh.get("/api/last/state?dataset=another").json() is None
    # Only opened, and not changed: what is kept of it stays.
    put(fresh, "another", None, None)
    assert opened(fresh) == {"place": "recording", "dataset": "another", "general": {}}
    assert fresh.get("/api/last/state?dataset=another").json() is None
    # Only what was used since is another one.
    later = restarted()
    assert later.get("/api/last/state?dataset=another").json() == STATE
    assert later.get(f"/api/last/state?dataset={DAY}").json() == {"new": 1}


def test_fresh_and_only_looked_at(client, restarted, settings):
    put(client)
    kept = {file: file.read_bytes() for file in settings.last._folder.iterdir()}
    fresh = restarted(fresh=True)
    assert put(fresh, DAY, None, None).status_code == 204
    assert opened(fresh) == NOTHING
    assert {file: file.read_bytes() for file in settings.last._folder.iterdir()} == kept
    # A filter takes the place of the filters, and the colours stay for the next start.
    put(fresh, DAY, None, {"new": 1})
    assert opened(fresh) == {"place": "recording", "dataset": DAY, "general": None}
    assert opened(restarted()) == {"place": "recording", "dataset": DAY, "general": GENERAL}


def test_what_has_not_changed_stays(client):
    put(client)
    put(client, None, None, None)
    assert opened(client) == {"place": "airspace", "dataset": None, "general": GENERAL}
    assert client.get("/api/last/state").json() is None
    put(client, DAY, {"new": 1}, None)
    assert opened(client) == {"place": "recording", "dataset": DAY, "general": {"new": 1}}
    assert client.get(f"/api/last/state?dataset={DAY}").json() == STATE


def test_every_start_has_a_number(client, restarted):
    run = client.get("/api/last").json()["run"]
    assert client.get("/api/last").json()["run"] == run != restarted().get("/api/last").json()["run"]


def test_a_folder_that_was_not_there_shows_its_recording_and_not_the_airspaces(
    client, restarted, data, tmp_path
):
    put(client, None)  # from a folder without any recording
    assert opened(client) == {"place": None, "dataset": None, "general": GENERAL}
    empty = tmp_path / "empty"
    empty.mkdir()
    assert opened(restarted([empty]))["place"] == "airspace"
    put(client)
    put(client, None)
    assert opened(client)["place"] == opened(restarted())["place"] == "airspace"
    shutil.copytree(data / "small day", empty / "day")
    assert opened(restarted([empty]))["place"] is None


# --- Files ------------------------------------------------------------------------------------------------------

DAMAGED = ["", "{", "[]", "null", "[" * 100_000, "\0" * 50, '{"version": 1', '"x"', "{}"]


@pytest.mark.parametrize("content", DAMAGED)
def test_damaged_files_are_as_good_as_none(client, settings, content):
    put(client)
    for file in settings.last._folder.iterdir():
        file.write_text(content)
    assert opened(client) == NOTHING
    assert client.get(f"/api/last/state?dataset={DAY}").json() is None
    assert put(client).status_code == 204  # and are replaced
    assert client.get("/api/last").json()["dataset"] == DAY


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"version": 2}, NOTHING),
        ({"place": "moon"}, {**NOTHING, "general": GENERAL}),
        ({"place": ["recording"]}, {**NOTHING, "general": GENERAL}),
        ({"dataset": 5}, {"place": "recording", "dataset": None, "general": GENERAL}),
        ({"dataset": "small day"}, {"place": "recording", "dataset": None, "general": GENERAL}),
        ({"dataset": "a\0b"}, {"place": "recording", "dataset": None, "general": GENERAL}),
        ({"general": [1]}, {"place": "recording", "dataset": DAY, "general": None}),
        ({"general": {"a": float("nan")}}, NOTHING),
    ],
)
def test_a_start_that_somebody_has_changed(client, settings, change, expected):
    put(client)
    file = settings.last._folder / "start.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | change))
    assert opened(client) == expected


def test_folders_that_somebody_has_changed(tmp_path, data):
    kept = Last(tmp_path / "last")
    kept.save(data / "small day", [data], {}, {})
    file = tmp_path / "last" / "start.json"
    whole = json.loads(file.read_text())
    for folders in (None, "x", 5, [5, None], ["", ".", "data", "~"], {"a": 1}):
        file.write_text(json.dumps(whole | {"folders": folders}))
        assert kept.folders() == ([], [])
    gone = str(tmp_path / "gone")
    file.write_text(
        json.dumps(whole | {"folders": [gone, str(data), str(data / "small day" / "manifest.json")]})
    )
    assert kept.folders() == ([data], [Path(gone), data / "small day" / "manifest.json"])


@not_on_windows
def test_nobody_else_can_read_it(client, settings):
    put(client)
    client.put(f"/api/sessions/{DAY}/mine", json=STATE)
    for folder in (settings.last._folder, settings.sessions._folder):
        for path in (folder, *folder.rglob("*")):
            assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)


@not_on_windows
@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="root may write everywhere")
def test_a_folder_that_cannot_be_written_to(client, settings):
    put(client)
    settings.last._folder.chmod(0o500)
    try:
        answer = put(client, state={"new": 1})
        assert answer.status_code == 500
        assert answer.json()["detail"] == "The view cannot be kept for the next start: Permission denied"
        assert client.get(f"/api/last/state?dataset={DAY}").json() == STATE
        settings.last._folder.chmod(0)
        assert opened(client) == NOTHING
        assert client.get(f"/api/last/state?dataset={DAY}").json() is None
    finally:
        settings.last._folder.chmod(0o700)


def test_a_file_where_the_folder_should_be(client, settings):
    settings.last._folder.write_text("x")
    assert opened(client) == NOTHING
    answer = put(client)
    assert answer.status_code == 500 and "cannot be kept" in answer.json()["detail"]


def test_a_full_disk_leaves_the_old_state(client, settings, monkeypatch):
    put(client)

    def full(*_):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr("visualizair.patient.replace", full)
        assert "No space left" in put(client, state={}).json()["detail"]
    assert client.get(f"/api/last/state?dataset={DAY}").json() == STATE
    assert len(list(settings.last._folder.iterdir())) == 2  # nothing is left lying about


def test_two_servers_write_at_once_and_nobody_reads_half(tmp_path):
    servers, states = (
        [Last(tmp_path / "last") for _ in range(2)],
        [{"a": letter * 100_000} for letter in "xy"],
    )
    servers[0].save(None, [], states[0], states[0])

    def work(number):
        for _ in range(30):
            servers[number].save(None, [], states[number], states[number])
            assert servers[1 - number].state(None) in states
            assert servers[number].start().general in states

    with ThreadPoolExecutor() as pool:
        list(pool.map(work, (0, 1, 0, 1)))
    assert sorted(file.name for file in (tmp_path / "last").iterdir()) == ["airspace.json", "start.json"]


def test_what_a_crash_has_left_is_removed_later(tmp_path):
    folder = tmp_path / "last"
    folder.mkdir()
    old, young = folder / ".start-1.new", folder / ".start-2.new"
    for file in (old, young):
        file.write_text("{")
    os.utime(old, (time.time() - 7200,) * 2)
    Last(folder).save(None, [], {}, {})
    assert not old.exists() and young.exists()


# --- Start without a folder -------------------------------------------------------------------------------------


@pytest.fixture
def empty(tmp_path, monkeypatch):
    """The current folder has no recording."""
    folder = tmp_path / "empty"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


@pytest.fixture
def kept(tmp_path, data):
    last = Last(tmp_path / "kept")
    last.save(data / "small day", [data], {}, {})
    return last


def served(last):
    return command._usual_library(last).folders


def test_without_a_folder_those_of_last_time_are_shown(empty, kept, data, capsys):
    assert served(kept) == [data]
    printed = capsys.readouterr().err
    assert str(data) in printed and "visualizair serve ." in printed


def test_the_current_folder_wins_if_it_has_a_recording(empty, kept, data, monkeypatch, capsys):
    shutil.copytree(data / "small day", empty / "day")
    assert served(kept) == [empty]
    monkeypatch.chdir(empty / "day")
    assert served(kept) == [empty / "day"]
    monkeypatch.chdir(empty)
    (empty / "day" / "manifest.json").write_text("{")  # damaged, or still on its way
    assert served(kept) == [empty]
    assert capsys.readouterr() == ("", "")


def test_a_file_of_the_same_name_is_no_recording(empty, kept, data):
    (empty / "website").mkdir()
    (empty / "website" / "manifest.json").write_text("{")
    (empty / "manifest.json").write_text('{"name": "website"}')
    assert served(kept) == [data]


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="root may read everything")
def test_a_folder_that_nobody_may_look_into_is_no_recording(empty, kept, data):
    (empty / "lost+found").mkdir(mode=0)
    assert served(kept) == [data]


def test_folders_that_are_gone(empty, tmp_path, data, capsys):
    other = tmp_path / "other"
    other.mkdir()
    last = Last(tmp_path / "kept")
    last.save(data / "small day", [other, data], {}, {})
    other.rmdir()
    assert served(last) == [data]
    assert f"not there any more since last time: {other}" in capsys.readouterr().err
    shutil.rmtree(data)
    assert served(last) == [empty]
    printed = capsys.readouterr().err
    assert str(data) in printed and "this shows" not in printed


def test_a_folder_that_is_there_again(empty, tmp_path, data, capsys):
    """Such as a disk that was not plugged in for a day."""
    disk, day = tmp_path / "disk", data / "small day"
    disk.mkdir()
    last = Last(tmp_path / "kept")
    last.save(day, [data, disk], {}, {})
    disk.rmdir()
    last.save(day, served(last), {}, {})
    disk.mkdir()
    assert served(last) == [data, disk]
    # Whoever names folders means only them.
    last = Last(tmp_path / "kept")
    last.save(day, [data], {}, {})
    assert served(last) == [data]


def test_airspaces_alone_leave_the_folders_as_they_were(empty, kept, data):
    kept.save(None, [empty], {}, {})
    assert kept.start().place == "airspace" and served(kept) == [data]


def test_nothing_is_said_if_it_is_the_same_folder(empty, kept, data, capsys):
    kept.save(empty / "deleted", [empty], {}, {})
    assert served(kept) == [empty]
    assert capsys.readouterr() == ("", "")


def test_fresh_and_in_a_container_it_is_always_the_current_folder(empty, kept, tmp_path, monkeypatch, capsys):
    assert served(Last(tmp_path / "kept", fresh=True)) == [empty]
    monkeypatch.setenv("VISUALIZAIR_CONTAINER", "1")
    assert served(kept) == [empty]
    assert capsys.readouterr() == ("", "")


def test_the_page_may_import_from_the_same_folders_as_if_they_were_typed(empty, kept, data):
    typed, remembered = Library([data]), command._usual_library(kept)
    assert (
        remembered.folders == typed.folders and remembered.folder_for_new() == typed.folder_for_new() == data
    )


def test_the_real_command_remembers(data, tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    variables = {"XDG_DATA_HOME": str(tmp_path / "home"), "VISUALIZAIR_TOKEN": "a-token-for-the-tests"}

    def ask(printed, path, body=None):
        origin = re.search(r"Open (http://\S+)/\?", printed)[1]
        content = None if body is None else json.dumps(body).encode()
        headers = BEARER | {"content-type": "application/json"}
        request = urllib.request.Request(
            origin + path, content, headers, method="GET" if body is None else "PUT"
        )
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.loads(answer.read() or "null")

    def run(*arguments, work):
        process, printed = start(*arguments, **variables)
        try:
            result = work(printed)
        finally:
            errors = stop(process)
        return printed, errors, result

    monkeypatch.chdir(data.parent)
    body = {"dataset": DAY, "general": GENERAL, "state": STATE}
    run(data.name, work=lambda printed: ask(printed, "/api/last"))  # a start alone is not remembered
    monkeypatch.chdir(empty)
    printed, errors, _ = run(work=lambda printed: None)
    assert "no dataset here yet" in printed and errors.strip() == "Stopped."
    monkeypatch.chdir(data.parent)
    run(data.name, work=lambda printed: ask(printed, "/api/last", body))
    monkeypatch.chdir(empty)
    printed, errors, answers = run(
        work=lambda printed: (ask(printed, "/api/last"), ask(printed, f"/api/last/state?dataset={DAY}"))
    )
    assert f"Datasets: {DAY}" in printed and f"last time: {data}\n" in errors
    assert "goes on where you stopped" in printed and "--fresh" in printed
    assert answers[0].pop("run") and answers == (
        {"place": "recording", "dataset": DAY, "general": GENERAL},
        STATE,
    )
    for arguments in (["."], ["--fresh"]):
        printed, errors, answer = run(*arguments, work=lambda printed: ask(printed, "/api/last"))
        assert "no dataset here yet" in printed and "last time" not in errors
        assert answer.pop("run") and ("goes on" in printed) == (arguments == ["."])
        assert answer["dataset"] is None and (answer == NOTHING) == (arguments == ["--fresh"])
    printed, _, answer = run(data, "--fresh", work=lambda printed: ask(printed, "/api/last"))
    assert answer.pop("run") and answer == NOTHING and DAY in printed
