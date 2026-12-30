"""Recordings from sources: the invented ones of ``download_plugins``, which never use the network."""

import base64
import json
import os
import platform
import re
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pytest
from conftest import BEARER, HOST, not_on_windows, words, write_csv
from starlette.testclient import TestClient
from test_analyses import PLUGINS, is_alive, until, wait_until
from test_command import start as start_command
from test_command import stop as stop_command
from visualizair import cli, keys

from visualizair_server import container, downloads, jobs, workers
from visualizair_server.app import create_app
from visualizair_server.imports import Imports
from visualizair_server.library import Library

INVENTED = Path(__file__).parent / "download_plugins"
HERE = ("127.0.0.1", 50000)
AREA = {"west": 9, "south": 53, "east": 11, "north": 54}
#: With letters that change in an address, in JSON and in Base64.
SECRET = 'geheim/+"schlüssel" 7&x='
USER = "somebody@example.org"
SIGN_IN = "https://invented.example.org/sign-in/one-time-7f3a9c21d4"


@pytest.fixture
def invented(tmp_path, monkeypatch) -> Path:
    """The folder in which the sources look for what they shall do. No key of another test is known."""
    folder = tmp_path / "invented"
    folder.mkdir()
    monkeypatch.setenv("INVENTED_DOWNLOADS", str(folder))
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    for name in ("INVENTED_USER", "INVENTED_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(keys, "_seen", set())
    monkeypatch.setattr(keys, "_variables", set())
    return folder


@pytest.fixture
def own(settings, invented):
    return replace(settings, plugins=(INVENTED, PLUGINS / "slow-reader"))


def serve(settings, client=HERE) -> TestClient:
    app = create_app(settings)
    return TestClient(
        app, base_url=f"http://{HOST}", headers=BEARER, raise_server_exceptions=False, client=client
    )


@pytest.fixture
def client(own):
    with serve(own) as client:
        yield client


def behave(folder: Path, text: str) -> None:
    (folder / "behaviour.txt").write_text(text)


def asked(folder: Path) -> list[dict]:
    file = folder / "asked.jsonl"
    return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []


def request(client, source="invented-days", **more):
    body = {"options": {}, "area": None, "name": "new", "overwrite": False, "terms": False} | more
    return client.post(f"/api/sources/{source}/download", json=body)


def download(client, source="invented-days", **more) -> dict:
    answer = request(client, source, **more)
    assert answer.status_code == 200, answer.text
    return answer.json()


def live(client, **more) -> dict:
    return download(client, "invented-live", **{"area": AREA, "terms": True} | more)


def set_keys(client, user=USER, key=SECRET):
    answer = client.put("/api/keys", json={"INVENTED_USER": user, "INVENTED_KEY": key})
    assert (answer.status_code, answer.content) == (204, b""), answer.text


def states(client) -> dict:
    sources = client.get("/api/sources").json()["sources"]
    return {key["variable"]: key["state"] for source in sources for key in source["keys"]}


def hidden(data: Path) -> list[str]:
    return [path.name for path in data.iterdir() if path.name.startswith(".")]


# --- What there is ----------------------------------------------------------------------------------------------


def test_without_a_plugin_there_is_no_source(settings, invented):
    """The program itself knows none."""
    with serve(settings) as client:
        answer = client.get("/api/sources").json()
        assert answer["sources"] == [] and answer["enabled"] and answer["online"]
        assert request(client).status_code == 404


def test_what_is_on_offer(client):
    answer = client.get("/api/sources").json()
    assert {name: answer[name] for name in ("online", "enabled", "reason", "keysHere", "keysProblem")} == {
        **{"online": True, "enabled": True, "reason": None, "keysHere": True, "keysProblem": None}
    }
    days, live = sorted(answer["sources"], key=lambda source: source["id"])
    assert (days["id"], days["area"], days["terms"], days["keys"]) == ("invented-days", "optional", "", [])
    assert days["licence"] == {
        **{"name": "CC0-1.0", "attribution": "The inventor of the flights", "url": None}
    }
    assert days["schema"]["properties"]["date"]["format"] == "date" and days["plugin"] == "invented"
    assert live["keysUrl"] == "https://invented.example.org/keys" and "tests only" in live["terms"]
    assert live["keys"][1] == {
        **{"variable": "INVENTED_KEY", "title": "Key", "hint": "Without the word wrong"},
        **{"secret": True, "state": None},
    }
    assert live["keys"][0]["secret"] is False


def test_a_default_that_is_yesterday_stays_so(own, tmp_path, invented, monkeypatch):
    """Also on a server that nobody ends for weeks."""
    folder = tmp_path / "plugins" / "invented"
    folder.mkdir(parents=True)
    text = (INVENTED / "invented" / "plugin.py").read_text(encoding="utf-8")
    fresh = "json_schema_extra=lambda schema: schema.update(default=str(time.time_ns()))"
    text = text.replace('title="Day (UTC)"', f'title="Day (UTC)", {fresh}')
    (folder / "plugin.py").write_text(text, encoding="utf-8")

    def default() -> str:
        source = client.get("/api/sources").json()["sources"][0]
        return source["schema"]["properties"]["date"]["default"]

    with serve(replace(own, plugins=(tmp_path / "plugins",))) as client:
        first = default()
        assert default() == first
        later = time.time() + 3 * 86_400
        monkeypatch.setattr(downloads, "time", SimpleNamespace(time=lambda: later))
        second = default()
        assert second != first and default() == second


def test_an_estimate(client, invented):
    def estimate(options, area=None, source="invented-days"):
        return client.post(f"/api/sources/{source}/estimate", json={"options": options, "area": area})

    assert estimate({"flights": 10, "quality": "fine"}).json() == {
        **{"text": "About 30 MB, which nobody sends.", "size": 30_000, "name": "invented-days-2026-05-01"}
    }
    # Without keys and terms, because nobody is asked.
    assert estimate({}, AREA, "invented-live").json()["name"] == "invented-live-2026-05-01"
    for options, area, source, field, message in (
        ({"date": "2027-01-01"}, None, "invented-days", "date", "end on 2026-12-31"),
        ({"flights": 99}, None, "invented-days", "flights", "flights"),
        ({"start": "25:00"}, None, "invented-days", "start", "14:30"),
        ({"nothing": 1}, None, "invented-days", None, "nothing"),
        ({}, None, "invented-live", "area", "needs an area"),
        ({}, AREA | {"south": 95}, "invented-days", "area", "four numbers"),
    ):
        answer = estimate(options, area, source)
        assert answer.status_code == 422 and message in answer.json()["detail"], answer.text
        assert answer.json()["field"] == field
    assert estimate({}, source="nobody").status_code == 404
    assert asked(invented) == [] and client.get("/api/jobs").json() == []


# --- A download -------------------------------------------------------------------------------------------------


def test_a_recording_from_the_source_to_the_page(client, data, invented):
    job = download(client, options={"flights": 6}, area=AREA)
    assert (job["kind"], job["title"], job["source"]) == ("import", "Download new", "Invented days")
    ended = until(client, job)
    assert (ended["state"], ended["result"], ended["progress"]) == ("done", "new", 1), ended
    detail = client.get("/api/datasets/new").json()
    assert detail["flights"] == 6
    assert detail["sources"][0]["attribution"] == "The inventor of the flights"
    facts = detail["manifest"]["download"]
    assert (facts["source"], facts["area"], facts["options"]["flights"]) == ("invented-days", AREA, 6)
    assert facts["notes"] == ["The invented hour 03:00 is missing."]
    assert hidden(data) == []
    # The process has had keys in its hands, or could have.
    wait_until(lambda: not is_alive(asked(invented)[0]["pid"]))

    again = request(client)
    assert again.status_code == 409 and "already something called new" in again.json()["detail"]
    replaced = until(client, download(client, overwrite=True))
    assert replaced["state"] == "done" and client.get("/api/datasets/new").json()["flights"] == 4


def test_the_progress_of_both_halves(client, invented):
    behave(invented, "until go")
    job = download(client)
    wait_until(lambda: "second half" in client.get(f"/api/jobs/{job['id']}").json()["text"])
    assert client.get(f"/api/jobs/{job['id']}").json()["progress"] == pytest.approx(0.4)
    (invented / "go").touch()
    assert until(client, job)["state"] == "done"


@pytest.mark.parametrize(
    ("source", "body", "status", "field", "message"),
    [
        ("nobody", {}, 404, None, "There is no source 'nobody'"),
        ("invented-days", {"options": {"date": "never"}}, 422, "date", "day such as"),
        ("invented-days", {"name": "../x"}, 422, "name", "cannot contain"),
        ("invented-days", {"name": ".x"}, 422, "name", "dot"),
        ("invented-days", {"url": "https://evil.example"}, 422, None, "url"),
        ("invented-days", {"options": {"key": "x"}}, 422, None, "key"),
        ("invented-live", {}, 422, "terms", "agree"),
        ("invented-live", {"terms": True, "area": AREA}, 422, None, "Not set yet: Name of the user, Key."),
    ],
)
def test_what_is_refused_before_there_is_a_job(client, invented, source, body, status, field, message):
    answer = request(client, source, **body)
    assert answer.status_code == status and message in answer.json()["detail"], answer.text
    assert answer.json().get("field") == field
    assert client.get("/api/jobs").json() == [] and asked(invented) == []


def test_offline(own, invented):
    with serve(replace(own, offline=True)) as client:
        answer = client.get("/api/sources").json()
        assert (answer["online"], answer["enabled"]) == (False, False) and "--offline" in answer["reason"]
        assert len(answer["sources"]) == 2
        estimate = client.post("/api/sources/invented-days/estimate", json={"options": {}, "area": None})
        assert estimate.status_code == 200
        refused = request(client)
        assert refused.status_code == 403 and "--offline" in refused.json()["detail"]
        assert client.get("/api/jobs").json() == [] and asked(invented) == []


def test_a_download_needs_a_folder_but_no_import_from(own, data, invented):
    """Whoever listens to all computers has to name the folders with files. A download reads none."""
    with serve(replace(own, imports=Imports.allowed(data, [data], False))) as client:
        assert client.get("/api/config").json()["imports"]["enabled"] is False
        assert client.get("/api/sources").json()["enabled"] is True
        assert (
            client.post("/api/imports", json={"paths": ["/x"], "options": {}, "name": "x"}).status_code == 403
        )
        assert until(client, download(client))["state"] == "done"
    single = Library([data / "small day"])
    with serve(replace(own, library=single, imports=Imports.allowed(None, [], True))) as client:
        answer = client.get("/api/sources").json()
        assert answer["enabled"] is False and "no folder for new ones" in answer["reason"]
        assert request(client).status_code == 403


def test_a_disk_that_is_too_small(own, data, tmp_path, invented):
    """Before anybody is asked."""
    folder = tmp_path / "plugins" / "huge"
    folder.mkdir(parents=True)
    (folder / "plugin.py").write_text("""
import visualizair as vz
from pydantic import BaseModel
plugin = vz.Plugin(id="huge", api=1, title="Huge")
@plugin.trajectory_source
class Huge:
    id = "huge"; title = "Huge"; note = "Too much."; licence = vz.Licence("CC0-1.0")
    url = "https://huge.example.org"; hosts = ("huge.example.org",); area = "none"
    class Options(BaseModel):
        pass
    def estimate(self, options, area):
        return vz.Estimate("Everything.", size=10**18)
    def fetch(self, ctx, options):
        raise SystemExit("asked")
""")
    with serve(replace(own, plugins=(tmp_path / "plugins",))) as client:
        ended = until(client, download(client, "huge"))
        assert ended["state"] == "failed"
        assert "The download needs 1000000000.0 GB more" in ended["error"]["message"]
        assert hidden(data) == []


# --- Turns, cancel, continue ------------------------------------------------------------------------------------


def test_a_second_download_waits_and_imports_go_on(client, invented, tmp_path):
    behave(invented, "until go")
    first = download(client)
    until(client, first, "running")
    same = request(client)
    assert same.status_code == 423 and same.json()["detail"] == "new is being downloaded already."
    second, third = download(client, name="second"), download(client, name="third")
    assert until(client, second, "waiting")["text"] == "Waits for another download"
    client.delete(f"/api/jobs/{third['id']}")
    assert until(client, third)["state"] == "cancelled"

    write_csv(tmp_path / "tracks.csv")
    options = {"units": {"altitude": "m", "groundspeed": "m/s"}}
    body = {"paths": [str(tmp_path / "tracks.csv")], "options": options, "name": "own"}
    assert until(client, client.post("/api/imports", json=body).json())["state"] == "done"
    assert client.get(f"/api/jobs/{first['id']}").json()["state"] == "running"

    (invented / "go").touch()
    assert [until(client, job)["state"] for job in (first, second)] == ["done", "done"]
    assert len(asked(invented)) == 2


def test_a_finished_download_waits_for_another_import(client, data, invented, tmp_path):
    (tmp_path / "wait.slow").write_text("wait")
    slow = {"paths": [str(tmp_path / "wait.slow")], "options": {}, "name": "slow"}
    importing = client.post("/api/imports", json=slow).json()
    until(client, importing, "running")
    job = download(client)
    wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["text"] == "Waits for another import")
    now = client.get(f"/api/jobs/{job['id']}").json()
    assert (now["state"], now["progress"]) == ("waiting", pytest.approx(0.8))
    client.delete(f"/api/jobs/{job['id']}")
    assert until(client, job, seconds=1)["state"] == "cancelled"
    client.delete(f"/api/jobs/{importing['id']}")
    until(client, importing)
    assert not (data / "new").exists()
    # What was downloaded waits for the next try.
    assert until(client, download(client))["state"] == "done"
    assert [line["continued"] for line in asked(invented)] == [False, True]


def test_a_cancel_and_the_same_download_again(client, data, invented):
    behave(invented, "wait")
    job = download(client)
    wait_until(lambda: "second half" in client.get(f"/api/jobs/{job['id']}").json()["text"])
    client.delete(f"/api/jobs/{job['id']}")
    assert until(client, job, seconds=5)["state"] == "cancelled"
    assert not (data / "new").exists() and len(hidden(data)) == 1
    assert (
        client.get("/api/datasets").json()[0]["title"] == "small day"
        and len(client.get("/api/datasets").json()) == 1
    )
    behave(invented, "")
    assert until(client, download(client))["state"] == "done"
    assert [line["continued"] for line in asked(invented)] == [False, True] and hidden(data) == []


def test_a_source_that_does_not_listen_is_ended(client, invented, monkeypatch):
    monkeypatch.setattr(jobs, "CANCEL_IMPORT_SECONDS", 0.5)
    behave(invented, "stubborn")
    job = download(client)
    wait_until(lambda: asked(invented) and "second" in client.get(f"/api/jobs/{job['id']}").json()["text"])
    client.delete(f"/api/jobs/{job['id']}")
    assert until(client, job, seconds=5)["state"] == "cancelled"
    wait_until(lambda: not is_alive(asked(invented)[0]["pid"]))


@pytest.mark.parametrize(
    ("behaviour", "message", "detail"),
    [
        ("break", "The connection to invented.example.org broke. What was downloaded is kept", None),
        ("mistake", "KeyError: 'missing' (plugin.py, line ", "in _behave"),
        ("leave", "exit code 4", None),
    ],
)
def test_a_download_that_fails_continues_later(client, invented, behaviour, message, detail):
    behave(invented, behaviour)
    ended = until(client, download(client))
    assert ended["state"] == "failed" and message in ended["error"]["message"], ended
    assert (detail or "") in (ended["error"]["detail"] or "")
    behave(invented, "")
    assert until(client, download(client))["state"] == "done"
    assert [line["continued"] for line in asked(invented)] == [False, True]


def test_old_downloads_are_cleaned_at_the_start(own, data, invented):
    for name, days in ((".old.download-0123456789ab", 8), (".new.download-0123456789ab", 1)):
        (data / name).mkdir()
        for file in ("in-use.lock", "half"):
            (data / name / file).touch()
        for place in (data / name / "in-use.lock", data / name / "half", data / name):
            os.utime(place, (time.time() - days * 86_400,) * 2)
    with serve(own):
        wait_until(lambda: hidden(data) == [".new.download-0123456789ab"])


#: Behind the plugin of a test: the recording is in its place, and what comes after that takes long.
SLOW_END = """
import os, time
from pathlib import Path
from visualizair.ingest import run

def publish(*given):
    original(*given)
    folder = Path(os.environ["INVENTED_DOWNLOADS"])
    (folder / "published").touch()
    while not (folder / "go").exists():
        time.sleep(0.01)

original, run.publish = run.publish, publish
"""


def own_plugin(tmp_path, more="", behaviour="") -> Path:
    """The invented sources with more code: ``behaviour`` for what is between the two halves."""
    folder = tmp_path / "plugins" / "invented"
    folder.mkdir(parents=True, exist_ok=True)
    text = (INVENTED / "invented" / "plugin.py").read_text(encoding="utf-8")
    lines = "\n".join(f"    {line}" for line in behaviour.splitlines())
    begin = '    """Between the two halves. Returns a note, usually none."""\n'
    assert begin in text
    (folder / "plugin.py").write_text(text.replace(begin, begin + lines + "\n") + more, encoding="utf-8")
    return tmp_path / "plugins"


@pytest.mark.parametrize("kind", ["download", "import"])
@pytest.mark.parametrize("patience", [15, 0.2])
def test_a_cancel_that_comes_too_late(own, data, invented, tmp_path, monkeypatch, kind, patience):
    """The old recording is replaced already, so the job must not say that it was cancelled."""
    monkeypatch.setattr(jobs, "CANCEL_IMPORT_SECONDS", patience)
    file = tmp_path / "tracks.csv"
    write_csv(file)
    with serve(replace(own, plugins=(own_plugin(tmp_path, SLOW_END),))) as client:
        (invented / "go").touch()
        assert until(client, download(client))["state"] == "done"
        there = [*data.iterdir()]
        for name in ("go", "published"):
            (invented / name).unlink()
        if kind == "download":
            job = download(client, overwrite=True, options={"flights": 6})
        else:
            options = {"units": {"altitude": "m", "groundspeed": "m/s"}}
            body = {"paths": [str(file)], "options": options, "name": "new", "overwrite": True}
            job = client.post("/api/imports", json=body).json()
        wait_until((invented / "published").exists)
        client.delete(f"/api/jobs/{job['id']}")
        time.sleep(3 * patience if patience < 1 else 0)  # nobody ends the process either
        (invented / "go").touch()
        ended = until(client, job)
        assert (ended["state"], ended["result"], ended["error"]) == ("done", "new", None)
        manifest = client.get("/api/datasets/new").json()["manifest"]
        assert manifest.get("download", {"options": {"flights": 0}})["options"]["flights"] != 4
        assert hidden(data) == [] and [*data.iterdir()] == there
        assert until(client, download(client, name="next"))["state"] == "done"


def test_a_cancel_in_the_last_moment(monkeypatch):
    """Of two things that happen at once, one is first: either the cancel, or the recording."""
    from visualizair.plugins import Cancelled

    from visualizair_server.worker import Connection

    def check():
        if connection._cancelled == connection._current != connection._finishing:
            raise Cancelled

    said = []
    connection = Connection.__new__(Connection)
    connection._check, connection.send = check, said.append
    connection._current, connection._cancelled, connection._finishing = 3, 3, None
    with pytest.raises(Cancelled):
        connection.finish()
    assert said == []
    connection._cancelled = None
    connection.finish()
    connection._cancelled = 3
    connection._check()
    assert said == [{"type": "finishing", "id": 3}]


def test_what_a_cancelled_download_says(own, invented, tmp_path):
    """As opensky-history does if it cannot end its query."""
    code = """
try:
    ctx.progress(0.5, "Waiting for a cancel")
    time.sleep(60)
finally:
    import sys
    print("The query could not be ended. Look at https://invented.example.org/ui/", file=sys.stderr)
"""
    with serve(replace(own, plugins=(own_plugin(tmp_path, behaviour=code),))) as client:
        job = download(client)
        waiting = download(client, name="other")
        wait_until(lambda: "for a cancel" in client.get(f"/api/jobs/{job['id']}").json()["text"])
        until(client, waiting, "waiting")
        client.delete(f"/api/jobs/{waiting['id']}")
        client.delete(f"/api/jobs/{job['id']}")
        assert until(client, waiting)["text"] == ""  # and not "Waits for another download"
        ended = until(client, job)
        assert ended["state"] == "cancelled"
        assert ended["text"] == "The query could not be ended. Look at https://invented.example.org/ui/"


def test_kept_files_in_the_page(client, data, invented, tmp_path):
    """Whoever has added --keep in the terminal is not asked for what the source has said."""
    assert until(client, download(client))["state"] == "done"
    kept = tmp_path / "kept"
    arguments = ["download", "invented-days", "--plugins", str(INVENTED), "--out", str(kept), "--keep"]
    assert cli.main(arguments) == 0
    for path in ("kept-download", "kept-download/first.csv"):
        body = {"paths": [str(tmp_path / path)], "options": {}}
        found = client.post("/api/imports/inspect", json=body).json()
        assert found["questions"] == [], found
        assert "import-options.json beside them" in found["notes"][0]
        assert (found["sourceName"], found["licence"]) == ("Invented days", "CC0-1.0")
        answer = client.post("/api/imports", json={**body, "name": "again", "overwrite": True})
        assert until(client, answer.json())["state"] == "done"
        detail = client.get("/api/datasets/again").json()
        assert detail["manifest"]["download"]["source"] == "invented-days"
        assert "import-options.json" in json.dumps(detail["manifest"]["sources"][0]["notes"])


# --- Sign-in ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("end", ["signed in", "cancelled", "died"])
def test_a_sign_in(client, data, invented, capfd, end):
    behave(invented, "sign in done")
    job = download(client)
    wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["signIn"])
    now = client.get(f"/api/jobs/{job['id']}").json()
    assert now["signIn"] == {"url": SIGN_IN, "text": "Invented asks you to sign in."}
    assert "one-time" not in now["text"]
    if end == "signed in":
        (invented / "done").touch()
    elif end == "cancelled":
        assert client.delete(f"/api/jobs/{job['id']}").json()["signIn"] is None
    else:
        os.kill(asked(invented)[0]["pid"], 9 if os.name == "posix" else 15)
    ended = until(client, job)
    states = {"signed in": "done", "cancelled": "cancelled", "died": "failed"}
    assert ended["state"] == states[end] and ended["signIn"] is None
    # Nowhere but in the job, and there only as long as it is of use.
    assert "one-time" not in client.get("/api/jobs").text + "".join(capfd.readouterr())
    if end == "signed in":
        assert client.get("/api/datasets/new").json()["manifest"]["download"]["notes"] == ["Signed in at ***"]
    for file in data.rglob("*"):
        assert not file.is_file() or b"one-time" not in file.read_bytes()


def test_only_an_address_of_the_source_becomes_a_link(own, tmp_path, invented):
    folder = tmp_path / "plugins" / "invented"
    folder.mkdir(parents=True)
    text = (INVENTED / "invented" / "plugin.py").read_text()
    behave(invented, "sign in done")
    for address in ("https://evil.example.org/x", "http://invented.example.org/x", "javascript:alert(1)//"):
        (folder / "plugin.py").write_text(text.replace(SIGN_IN, address))
        with serve(replace(own, plugins=(tmp_path / "plugins",))) as client:
            ended = until(client, download(client))
            assert ended["state"] == "failed" and ended["signIn"] is None
            assert "but it" in ended["error"]["message"]


# --- Keys -------------------------------------------------------------------------------------------------------


def forms(key: str) -> list[str]:
    """How a key can look in a text."""
    data = key.encode()
    pair = base64.b64encode(f"{USER}:{key}".encode()).decode()
    return [
        key,
        quote(key),
        quote(key, safe=""),
        json.dumps(key)[1:-1],
        base64.b64encode(data).decode(),
        pair,
    ]


def test_keys_are_saved_and_forgotten(client, invented, monkeypatch):
    assert states(client) == {"INVENTED_USER": None, "INVENTED_KEY": None}
    set_keys(client)
    assert states(client) == {"INVENTED_USER": "file", "INVENTED_KEY": "file"}
    assert keys.find("INVENTED_KEY") == SECRET
    if os.name == "posix":
        assert keys.file().stat().st_mode & 0o777 == 0o600
    # It holds from the next download on, without a new start.
    assert until(client, live(client))["state"] == "done"
    set_keys(client, key="the wrong one")
    ended = until(client, live(client, name="other"))
    assert "does not accept your key" in ended["error"]["message"]
    assert client.put("/api/keys", json={"INVENTED_KEY": None}).status_code == 204
    assert states(client) == {"INVENTED_USER": "file", "INVENTED_KEY": None}
    refused = request(client, "invented-live", area=AREA, terms=True, name="other")
    assert refused.status_code == 422 and "Not set yet: Key." in refused.json()["detail"]
    monkeypatch.setenv("INVENTED_KEY", "of the environment")
    assert states(client)["INVENTED_KEY"] == "environment"
    assert client.request("GET", "/api/keys").status_code in (404, 405)


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"INVENTED_USER": "x", "INVENTED_KEY": SECRET * 400}),
        json.dumps({"INVENTED_USER": "x", "INVENTED_KEY": f"{SECRET}\n{SECRET}"}),
        json.dumps({"INVENTED_USER": "x", "INVENTED_KEY": "  "}),
        json.dumps({"INVENTED_USER": "x", "INVENTED_KEY": [SECRET]}),
        json.dumps({"INVENTED_USER": "x", "PATH": SECRET}),
        json.dumps({"INVENTED_USER": "x", SECRET: "INVENTED_KEY"}),
        json.dumps([SECRET]),
        json.dumps(SECRET),
        '{"INVENTED_KEY": "' + SECRET,
        "[" * 100_000 + SECRET,
        b"\xff\xfe" + SECRET.encode(),
        "",
    ],
)
def test_a_wrong_key_is_refused_without_repeating_it(client, invented, capfd, body):
    answer = client.put("/api/keys", content=body)
    assert answer.status_code == 422, answer.text
    said = answer.text + "".join(capfd.readouterr())
    assert "geheim" not in said and "schl" not in said
    assert states(client) == {"INVENTED_USER": None, "INVENTED_KEY": None}  # nothing, also not the good one


def test_who_may_save_keys(own, monkeypatch):
    """Only a page on the computer of the server, and only if no other one can reach it."""
    far = replace(own, host="0.0.0.0")
    for settings, client in ((own, ("192.168.1.7", 50000)), (own, None), (far, HERE)):
        with serve(settings, client or ("testclient", 1)) as page:
            answer = page.get("/api/sources").json()
            assert answer["keysHere"] is False
            command = words(answer["keyCommand"])
            assert command[:2] == ["visualizair", "keys"] and command[-2:] == ["set", "VARIABLE"]
            assert str(INVENTED) in command  # the other command does not know the folder
            refused = page.put("/api/keys", json={"INVENTED_KEY": SECRET})
            assert refused.status_code == 403 and answer["keyCommand"] in refused.json()["detail"]
            assert "geheim" not in refused.text
    monkeypatch.setenv(container.VARIABLE, "1")
    with serve(replace(own, plugins=())) as page:
        answer = page.get("/api/sources").json()
        assert answer["keyCommand"] == f"docker exec -it {platform.node()} visualizair keys set VARIABLE"
        refused = page.put("/api/keys", json={"INVENTED_KEY": SECRET})
        assert refused.status_code == 403 and "docker exec -it" in refused.json()["detail"]
    assert keys.stored() == []


def test_another_website_cannot_save_keys(client):
    evil = {"origin": "https://evil.example", "authorization": ""}
    assert client.put("/api/keys", json={"INVENTED_KEY": SECRET}, headers=evil).status_code == 403
    assert keys.stored() == []


def test_a_damaged_file_with_keys(client, invented):
    keys.file().parent.mkdir(parents=True)
    keys.file().write_text(f'{{"INVENTED_KEY": "{USER}')
    answer = client.get("/api/sources")
    assert "is damaged" in answer.json()["keysProblem"] and USER not in answer.text
    assert until(client, download(client))["state"] == "done"  # this one needs no key
    assert request(client, "invented-live", area=AREA, terms=True).status_code == 422
    set_keys(client)
    assert client.get("/api/sources").json()["keysProblem"] is None


CARELESS = """
import sys
if how == "write past Python":
    os.write(2, f"GET /data?key={key}\\n".encode())
    raise RuntimeError("Look at what was printed")
if how == "die":
    os.write(2, f"GET /data?key={key}\\n".encode())
    os._exit(3)
if how == "exit":
    sys.exit(f"bad key {key}")
if how == "pair":
    import base64
    raise vz.DownloadError("Basic " + base64.b64encode(f"somebody@example.org:{key}".encode()).decode())
if how == "encoded":
    from urllib.parse import quote, quote_plus
    raise OSError(f"{quote(key)} {quote_plus(key)} {json.dumps(key)} {key!r}")
if how == "redirect":
    ctx.sign_in(f"https://evil.example.org/?key={key}")
if how == "sign-in text":
    ctx.sign_in("https://invented.example.org/x", f"Your key is {key}")
    ctx.progress(0.7, key)
    time.sleep(0.5)
    raise KeyError(key)
if how == "options":
    return key
"""
WAYS = ["message", "traceback", "print", "progress", "note"]
MORE_WAYS = re.findall(r'how == "([^"]+)"', CARELESS)


@pytest.mark.parametrize("place", ["file", "environment"])
@pytest.mark.parametrize("how", [*WAYS, *MORE_WAYS])
def test_a_key_appears_nowhere_however_a_source_fails(
    own, data, invented, tmp_path, monkeypatch, capfd, place, how
):
    folder = tmp_path / "plugins" / "invented"
    folder.mkdir(parents=True)
    text = (INVENTED / "invented" / "plugin.py").read_text(encoding="utf-8")
    more = "\n".join(f"    {line}" for line in CARELESS.splitlines())
    text = text.replace('    raise ValueError(f"_leak knows', f'{more}\n    raise ValueError(f"_leak knows')
    (folder / "plugin.py").write_text(text, encoding="utf-8")
    if place == "environment":
        monkeypatch.setenv("INVENTED_USER", USER)
        monkeypatch.setenv("INVENTED_KEY", SECRET)
    said: list[str] = []
    with serve(replace(own, plugins=(tmp_path / "plugins",))) as client:
        if place == "file":
            set_keys(client)
        behave(invented, f"leak {how}")
        sent = []
        original = jobs.Jobs._tell

        def tell(self, job):
            sent.append(job.answer().model_dump_json(by_alias=True))
            original(self, job)

        monkeypatch.setattr(jobs.Jobs, "_tell", tell)
        job = live(client)
        ended = until(client, job)
        assert ended["state"] == ("done" if how in ("progress", "note", "options") else "failed"), ended
        said += sent
        paths = ["/api/jobs", f"/api/jobs/{job['id']}", "/api/sources", "/api/plugins", "/api/datasets"]
        paths += ["/api/datasets/new", "/api/config", "/api/last"]
        said += [client.get(path).text for path in paths]
    out = capfd.readouterr()
    said += [out.out, out.err]
    everything = "\n".join(said)
    if how not in ("exit", "redirect"):
        assert "***" in everything  # else the source has not leaked at all
    for file in [*data.rglob("*"), *invented.rglob("*")]:
        if file.is_file():
            everything += file.read_bytes().decode("latin-1") + str(file)
            everything += file.read_bytes().decode("utf-8", "replace")
    for form in [*forms(SECRET), USER]:
        assert form not in everything
    assert "geheim" not in everything and "schl" not in everything


OTHERS = """
import subprocess, sys
token = "q8Zk47Lw-pV2xT9-mB5nC1-hJ6"
ctx.hide(token)
name = "the key" if values else "nothing"
secret = values[-1] if values else ""
for before in range(960, 1001, 5):  # a line is cut after 1,000 characters, in the middle of it
    text = "x" * before + secret + token + "y" * 2000
    subprocess.run([sys.executable, "-c", "import sys; print(sys.argv[1])", text])
os.write(2, ("z" * 300_000 + secret + token + "z" * 199_990).encode())  # the beginning of this one is dropped
if (_folder() / "die").exists():
    os._exit(3)
raise vz.DownloadError("Look at what was printed")
"""


@not_on_windows
@pytest.mark.parametrize("dies", [False, True])
def test_what_other_programs_print_is_masked_before_it_is_cut(own, invented, tmp_path, capfd, dies):
    """Nothing of Python masks it, and half a key is not recognised any more. The server learns the token from the worker."""
    if dies:
        (invented / "die").touch()
    with serve(replace(own, plugins=(own_plugin(tmp_path, behaviour=OTHERS),))) as client:
        set_keys(client)
        ended = until(client, live(client))
        assert ended["state"] == "failed"
        said = ended["error"]["detail"] + client.get("/api/jobs").text + "".join(capfd.readouterr())
    assert "xxx***" in said and "zzz" in said
    for form in (SECRET, "q8Zk47Lw-pV2xT9-mB5nC1-hJ6"):
        pieces = {form[i : i + 6] for i in range(len(form) - 5)}
        assert not [piece for piece in pieces if piece in said]


def test_the_last_lines_of_a_process(invented):
    """What is shown of long lines, and of those without an end."""
    text = workers.Text()
    assert text.last() == ""
    text.add(b"".join(b"line %d\n" % number for number in range(500)))
    assert text.last().split("\n") == [f"line {number}" for number in range(400, 500)]
    text.clear()
    text.add(b"a" * 5_000 + b"\n\n  10%" + b"." * 2_000 + b"\r  20%")
    first, second, third = text.last().split("\n")
    assert (first, second) == ("a" * workers.MAX_LINE, "")
    assert len(third) == workers.MAX_LINE and third.endswith("..  20%")
    text.clear()
    for _ in range(10):
        text.add(b"b" * 65_536)
    assert text.last() == "b" * workers.MAX_LINE
    text.add(b"end\nnext" + workers.END_OF_TEXT + b"\n")
    assert text.last() == "b" * workers.MAX_LINE + "\nnext"


def test_a_page_hears_of_a_download_and_not_of_the_key(client, invented):
    set_keys(client)
    behave(invented, "leak progress")
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        job = live(client)
        messages = []
        while not messages or messages[-1].get("job", {}).get("state") != "done":
            messages.append(socket.receive_json())
    assert {"type": "datasets"} in messages
    texts = [m["job"]["text"] for m in messages if m["type"] == "job" and m["job"]["id"] == job["id"]]
    assert "Asking https://invented.example.org/data?key=***" in texts
    assert "geheim" not in json.dumps(messages, ensure_ascii=False)


@not_on_windows
def test_the_real_server_logs_no_key(data, invented):
    """With real connections, because only they have a log and a real address of the page."""
    server, printed = start_command(data, "--plugins", INVENTED, VISUALIZAIR_TOKEN="a-token-for-the-tests")
    try:
        address = re.search(r"Open (http://[^/]+)", printed)[1]
        with httpx.Client(base_url=address, headers=BEARER, timeout=20) as client:
            assert client.get("/api/sources").json()["keysHere"] is True
            set_keys(client)
            assert client.put("/api/keys", content=f'{{"INVENTED_KEY": "{SECRET}').status_code == 422
            behave(invented, "leak print")
            job = live(client)
            assert until(client, job)["state"] == "failed"
            arguments = Path(f"/proc/{asked(invented)[0]['pid']}/cmdline")
            assert not arguments.exists() or "geheim" not in arguments.read_text()
    finally:
        errors = stop_command(server)
    assert "geheim" not in printed + errors and "schl" not in printed + errors
