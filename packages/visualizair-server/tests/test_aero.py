"""Aeronautical data: downloads from a made-up source, files of the user, tables for the map, flights through an airspace."""

import json
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pyarrow as pa
import pytest
from chart_office import CTR, TMA, write
from conftest import BEARER, HOST, KILL, KILLED, SYSTEM_FILE, not_on_windows
from test_analyses import DS, EVERYTHING, PLUGINS, change, is_alive, serve, start, until, wait_until
from test_command import start as start_command
from test_command import stop as stop_command
from test_guard import TRICKS, raw_request
from visualizair import aero

from visualizair_server import jobs
from visualizair_server.imports import Imports
from visualizair_server.library import Library

SEARCH = f"/api/datasets/{DS}/flights/search"
FIELDS = {
    **{"title": "Study area", "country": None, "publisher": None, "licence": None, "attribution": None},
    "effectiveFrom": None,
}


@pytest.fixture
def office(tmp_path, monkeypatch) -> Path:
    """The folder of the source in ``plugins/chart-office``, and an empty store."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    folder = tmp_path / "office"
    folder.mkdir()
    monkeypatch.setenv("CHART_OFFICE", str(folder))
    for country in ("DE", "CH", "FR"):
        write(folder / f"{country}.geojson", CTR, TMA)
    return folder


@pytest.fixture
def files(tmp_path) -> Path:
    folder = tmp_path / "files"
    folder.mkdir()
    write(folder / "areas.geojson", CTR)
    return folder


@pytest.fixture
def own(settings, office, files):
    """Settings with the source."""
    allowed = Imports.allowed(settings.imports.target, [], True, [files])
    return replace(settings, imports=allowed, plugins=(PLUGINS / "chart-office", PLUGINS / "hazards"))


@pytest.fixture
def client(own):
    with serve(own) as client:
        yield client


def fetch(client, *countries, source="office") -> dict:
    answer = client.post("/api/aero/fetch", json={"source": source, "countries": list(countries)})
    assert answer.status_code == 200, answer.text
    return answer.json()


def load(client, *countries) -> str:
    job = until(client, fetch(client, *countries))
    assert job["state"] == "done", job
    return job["result"]


def sets(client) -> list[str]:
    return [found["id"] for found in client.get("/api/aero").json()["sets"]]


def stored(tmp_path) -> list[str]:
    """Everything in the store that is not a finished set."""
    root = tmp_path / "share" / "visualizair" / "aero"
    finished = {root / found.id for found in aero.sets()}
    return [
        str(path.relative_to(root))
        for path in root.rglob("*")
        if not any(path == one or path in one.parents or one in path.parents for one in finished)
    ]


def rows(answer) -> list[dict]:
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "application/vnd.apache.arrow.stream"
    (batch,) = pa.ipc.open_stream(answer.content)
    assert not any(pa.types.is_int64(field.type) for field in batch.schema)
    return batch.to_pylist()


def next_of(socket, kind) -> dict:
    while (message := socket.receive_json())["type"] != kind:
        pass
    return message


# --- Downloads --------------------------------------------------------------------------------------------------


def test_what_is_on_offer(client):
    answer = client.get("/api/aero").json()
    assert (answer["online"], answer["sets"]) == (True, [])
    sources = {source["id"]: source for source in answer["sources"]}
    assert len(sources["openaip"]["countries"]) > 100 and "NC" in sources["openaip"]["licence"]
    assert sources["office"]["title"] == "Chart office"
    assert {"code": "DE", "name": "Germany"} in sources["office"]["countries"]


def test_a_country_from_the_download_to_the_map(client, tmp_path):
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        job = fetch(client, "DE")
        assert (job["kind"], job["title"]) == ("aero", "Chart office: Germany")
        ended = until(client, job)
        next_of(socket, "aero")
    assert (ended["state"], ended["progress"], ended["error"]) == ("done", 1, None)
    answer = client.get("/api/aero")
    (found,) = answer.json()["sets"]
    assert found["id"] == ended["result"] and re.fullmatch(r"office/DE/\d{4}-\d\d-\d\d", found["id"])
    assert (found["source"], found["country"], found["added"]) == ("office", "DE", False)
    assert found["counts"]["airspaces"] == 2 and found["licence"] == "CC0-1.0"
    assert {kind["kind"] for kind in found["kinds"]} == {"ctr", "tma"}

    address = f"/api/aero/sets/{found['id']}"
    table = client.get(f"{address}/airspaces.arrow?v={found['version']}")
    assert table.headers["cache-control"] == "private, max-age=31536000, immutable"
    volumes = {row["uid"]: row for row in rows(table)}
    assert volumes["ctr"]["upper_m"] == pytest.approx(1219.2) and volumes["tma"]["upper_text"] == "FL 70"
    assert len(volumes["tma"]["rings"]) == 2
    # Without the version, or with an old one, the browser has to ask again.
    for query in ("", "?v=0", "?v="):
        again = client.get(f"{address}/airspaces.arrow{query}")
        assert again.headers["cache-control"] == "private, no-cache" and again.content == table.content
    tag = {"if-none-match": table.headers["etag"]}
    assert client.get(f"{address}/airspaces.arrow", headers=tag).status_code == 304
    assert rows(client.get(f"{address}/navaids.arrow")) == rows(client.get(f"{address}/points.arrow")) == []
    issues = client.get(f"{address}/issues")
    assert issues.status_code == 200
    for given in (answer, issues, client.get("/api/jobs")):
        assert str(tmp_path) not in given.text


def test_one_of_several_countries_fails(client, office):
    (office / "AT.txt").write_text("gone")
    (office / "IT.txt").write_text("leave")  # ends its process; the next country gets a new one
    job = until(client, fetch(client, "AT", "DE", "IT", "FR"))
    assert job["title"] == "Chart office: 4 countries" and job["state"] == "failed"
    message = job["error"]["message"]
    assert "Austria: The chart office does not answer. Try again later." in message
    assert "Italy: " in message and "exit code 4" in message
    assert message.endswith("Loaded: Germany, France.")
    assert sorted(found.split("/")[1] for found in sets(client)) == ["DE", "FR"]
    assert job["result"].startswith("office/FR/")


def test_a_mistake_in_a_source(client, office):
    (office / "DE.txt").write_text("mistake")
    job = until(client, fetch(client, "DE"))
    assert job["state"] == "failed" and "KeyError: 'missing'" in job["error"]["message"]
    assert "in fetch" in job["error"]["detail"] and job["result"] is None


@pytest.mark.parametrize("trouble", ["wait", "wait untidily", "stubborn"])
def test_a_cancel_in_the_middle(client, office, tmp_path, monkeypatch, trouble):
    monkeypatch.setattr(jobs, "CANCEL_IMPORT_SECONDS", 1)
    (office / "FR.txt").write_text(trouble)
    job = fetch(client, "DE", "FR", "CH")
    wait_until((office / "FR.asked").exists)
    now = client.get(f"/api/jobs/{job['id']}").json()
    assert now["state"] == "running" and 0.3 < now["progress"] < 0.7
    client.delete(f"/api/jobs/{job['id']}")
    assert until(client, job)["state"] == "cancelled"
    assert [found.split("/")[1] for found in sets(client)] == ["DE"]
    assert not (office / "CH.asked").exists() and stored(tmp_path) == []
    (office / "FR.txt").unlink()
    assert load(client, "FR").startswith("office/FR/")


def test_the_same_request_twice_is_one_job(client, office):
    (office / "DE.txt").write_text("until go")
    first = fetch(client, "DE", "FR")
    assert fetch(client, "FR", "DE", "DE")["id"] == first["id"]
    other = fetch(client, "FR")
    assert other["id"] != first["id"] and other["state"] == "waiting"
    (office / "go").touch()
    assert until(client, first)["state"] == until(client, other)["state"] == "done"
    assert len(sets(client)) == 2


@contextmanager
def download_server(folder: Path):
    """Answers instead of openAIP, on this computer."""
    handler = partial(SimpleHTTPRequestHandler, directory=folder)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


def test_openaip_with_a_server_that_has_one_of_two_countries(own, office, tmp_path, monkeypatch):
    files = tmp_path / "mirror" / "s3.openaip.net" / "openaip-system-exports"
    files.mkdir(parents=True)
    (office / "DE.geojson").rename(files / "de_asp.geojson")
    with download_server(tmp_path / "mirror") as address:
        monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", address)
        with serve(own) as client:
            job = until(client, fetch(client, "AT", "DE", source="openaip"))
            assert job["state"] == "failed" and job["result"].startswith("openaip/DE/"), job
            message = job["error"]["message"]
            assert message == "Austria: openAIP has no data for Austria. Loaded: Germany."
            assert str(tmp_path) not in message and address not in message
            (found,) = client.get("/api/aero").json()["sets"]
            assert (found["counts"]["airspaces"], found["noncommercial"]) == (2, True)


def test_an_update_and_a_removal_while_a_page_shows_the_set(client, office, monkeypatch, tmp_path):
    old = load(client, "DE")
    # As if it had been loaded some time ago.
    root = tmp_path / "share" / "visualizair" / "aero" / "office" / "DE"
    rename_set(root / old.split("/")[2], root / "2026-01-02")
    before = client.get("/api/aero").json()["sets"][0]
    assert before["id"] == "office/DE/2026-01-02"
    write(office / "DE.geojson", CTR)
    new = load(client, "DE")
    assert sets(client) == [new, before["id"]]
    shown = f"/api/aero/sets/{before['id']}"
    assert len(rows(client.get(f"{shown}/airspaces.arrow?v={before['version']}"))) == 2
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        assert client.delete(shown).status_code == 204
        next_of(socket, "aero")
    for address in (f"{shown}/airspaces.arrow?v={before['version']}", f"{shown}/issues"):
        gone = client.get(address)
        assert gone.status_code == 404 and "may have been removed" in gone.json()["detail"]
    assert client.delete(shown).status_code == 404
    assert sets(client) == [new]


def rename_set(folder: Path, new: Path) -> None:
    folder.rename(new)
    info = json.loads((new / "set.json").read_text())
    text = json.dumps(info).replace(folder.name, new.name)
    (new / "set.json").write_text(text)


def test_a_shell_changes_something_while_the_page_is_open(client, office):
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        id = load(client, "DE")
        next_of(socket, "aero")
        aero.remove(id)
        next_of(socket, "aero")
    assert sets(client) == []


def test_a_source_that_changes_or_breaks(own, office, tmp_path):
    folder = tmp_path / "plugins" / "chart-office"
    shutil.copytree(PLUGINS / "chart-office", folder)
    file = folder / "plugin.py"
    with serve(replace(own, plugins=(folder,))) as client:
        with client.websocket_connect(f"ws://{HOST}/api/events") as socket:

            def sources():
                return {source["id"]: source["title"] for source in client.get("/api/aero").json()["sources"]}

            assert sources()["office"] == "Chart office"
            change(file, 'title = "Chart office"', 'title = "New office"')
            next_of(socket, "aero")
            assert sources()["office"] == "New office"
            change(file, 'return ["AT", "CH", "DE", "FR", "IT"]', "return 1 / 0")
            next_of(socket, "aero")
            assert set(sources()) == {"openaip"}
        (problem,) = client.get("/api/plugins").json()["problems"]
        assert problem["plugin"] == "chart-office" and "ZeroDivisionError" in problem["message"]


def test_offline(own, office, files):
    with serve(replace(own, offline=True)) as client:
        assert client.get("/api/aero").json()["online"] is False
        refused = client.post("/api/aero/fetch", json={"source": "office", "countries": ["DE"]})
        assert refused.status_code == 403 and "--offline" in refused.json()["detail"]
        assert client.get("/api/jobs").json() == [] and not list(office.glob("*.asked"))
        assert until(client, add(client, files / "areas.geojson"))["state"] == "done"


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"source": "nobody"}, 404, "There is no source 'nobody'"),
        ({"countries": ["US"]}, 422, "does not offer the country 'US'"),
        ({"countries": []}, 422, "countries"),
        ({"countries": ["../"]}, 422, "countries"),
        ({"countries": ["de"]}, 422, "countries"),
        ({"url": "https://evil.example/x"}, 422, "url"),
        ({"hosts": ["evil.example"]}, 422, "hosts"),
    ],
)
def test_wrong_requests_for_a_download(client, office, body, status, message):
    answer = client.post("/api/aero/fetch", json={"source": "office", "countries": ["DE"]} | body)
    assert answer.status_code == status and message in answer.json()["detail"], answer.text
    assert client.get("/api/jobs").json() == [] and not list(office.glob("*.asked"))


def test_tracks_and_other_work_do_not_wait_for_a_download(client, office):
    (office / "DE.txt").write_text("wait")
    job = fetch(client, "DE")
    wait_until((office / "DE.asked").exists)
    address = f"/api/datasets/{DS}/tracks/2026-05-01/raw/10.arrow"
    client.get(address)
    began = time.monotonic()
    for _ in range(10):
        assert client.get(address).status_code == 200
    assert time.monotonic() - began < 2
    assert until(client, start(client, "hazards.process"))["state"] == "done"
    client.delete(f"/api/jobs/{job['id']}")
    until(client, job)


@not_on_windows
def test_nothing_is_left_if_the_server_ends_or_is_killed(data, office, tmp_path):
    (office / "DE.txt").write_text("wait")
    for how in (signal.SIGINT, signal.SIGKILL):
        server, printed = start_command(
            *(data, "--plugins", PLUGINS / "chart-office"), VISUALIZAIR_TOKEN="a-token-for-the-tests"
        )
        try:
            address = re.search(r"Open (http://[^/]+)", printed)[1]
            with httpx.Client(base_url=address, headers=BEARER, timeout=20) as client:
                fetch(client, "DE")
                wait_until((office / "DE.asked").exists)
            pid = int((office / "DE.asked").read_text())
            assert is_alive(pid)
            server.send_signal(how)
            server.wait(20)
        finally:
            server.kill()  # does nothing if it has ended
        wait_until(lambda pid=pid: not is_alive(pid), 5)
        (office / "DE.asked").unlink()
        assert stored(tmp_path) == []


def test_the_option_offline(data, office):
    server, printed = start_command(data, "--offline", VISUALIZAIR_TOKEN="a-token-for-the-tests")
    try:
        address = re.search(r"Open (http://[^/]+)", printed)[1]
        with httpx.Client(base_url=address, headers=BEARER, timeout=20) as client:
            assert client.get("/api/aero").json()["online"] is False
            body = {"source": "openaip", "countries": ["DE"]}
            assert client.post("/api/aero/fetch", json=body).status_code == 403
    finally:
        stop_command(server)


# --- Files of the user ------------------------------------------------------------------------------------------


def inspect(client, file, options=None):
    return client.post("/api/aero/inspect", json={"paths": [str(file)], "options": options or {}})


def add(client, file, options=None, **fields) -> dict:
    body = {"paths": [str(file)], "options": options or {}, "set": FIELDS | fields}
    answer = client.post("/api/aero/import", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def plain_file(folder: Path) -> Path:
    """GeoJSON of anybody, whose properties say little."""
    ctr = {"type": "Feature", "geometry": CTR["geometry"]}
    return write(folder / "plain.geojson", ctr | {"properties": {"label": "Zone 1", "top": 4000}})


def test_a_file_with_options(client, files):
    """The program proposes, the user confirms, and the import does exactly that."""
    found = inspect(client, plain_file(files))
    assert found.status_code == 200, found.text
    answer = found.json()
    assert answer["reader"] and answer["proposed"]["title"] and answer["options"]["properties"]
    assert answer["confirm"], "a file that does not name the unit of its heights needs an answer"
    job = until(client, add(client, files / "plain.geojson"))
    assert job["state"] == "failed" and job["error"]["detail"] is None, job
    options = {name: field.get("default") for name, field in answer["options"]["properties"].items()}
    job = until(client, add(client, files / "plain.geojson", options, title="Übung / 1", country="DE"))
    assert (job["kind"], job["title"], job["state"]) == ("aero", "Import Übung / 1", "done"), job
    (stored,) = client.get("/api/aero").json()["sets"]
    assert (stored["id"], stored["added"], stored["title"]) == (job["result"], True, "Übung / 1")
    assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/\d{4}-\d\d-\d\d", stored["id"])
    (row,) = rows(client.get(f"/api/aero/sets/{stored['id']}/airspaces.arrow"))
    assert row["name"] == "Zone 1"
    assert client.delete(f"/api/aero/sets/{stored['id']}").status_code == 204


def test_own_routes_from_the_file_to_the_map(client, files):
    """Procedures and points, and a new file that takes the place of the old one."""
    example = Path(__file__).parents[3] / "docs" / "examples" / "vfr-procedures.geojson"
    shutil.copy(example, files / "routes.geojson")
    given = {"default_line_kind": "star"}
    first = until(
        client, add(client, files / "routes.geojson", given, title="Routes", effectiveFrom="2026-11-26")
    )
    assert first["state"] == "done", first
    (found,) = client.get("/api/aero").json()["sets"]
    assert found["counts"]["procedures"] == 3
    assert found["procedures"] == [
        {"kind": "vfr_route", "procedures": 2, "drawn": 2},
        {"kind": "other", "procedures": 1, "drawn": 1},
    ]
    assert found["pointKinds"] == [{"kind": "vfr", "points": 4}]
    address = f"/api/aero/sets/{found['id']}"
    procedures = rows(client.get(f"{address}/procedures.arrow?v={found['version']}"))
    assert [row["runways"] for row in procedures] == ["09/27", "09/27", "09"]
    legs = rows(client.get(f"{address}/procedure_legs.arrow?v={found['version']}"))
    assert [row["procedure"] for row in legs] == [0, 0, 1, 1, 2]
    assert len(legs[0]["path"]) == len(legs[0]["heights"]) == 4
    lines = rows(client.get(f"{address}/procedure_lines.arrow?v={found['version']}"))
    assert [(row["leg"], row["kind"]) for row in lines] == [(leg, "solid") for leg in range(5)]
    assert client.get(f"{address}/volumes.arrow").status_code == 422

    # The choices for the old one are proposed again.
    asked = {"paths": [str(files / "routes.geojson")], "options": {}, "replace": found["id"]}
    seen = client.post("/api/aero/inspect", json=asked)
    assert seen.status_code == 200, seen.text
    assert seen.json()["options"]["properties"]["default_line_kind"]["default"] == "star"
    gone = client.post("/api/aero/inspect", json=asked | {"replace": "files/Gone/2026-12-24"})
    assert gone.json()["options"]["properties"]["default_line_kind"]["default"] == "vfr_route"

    fields = FIELDS | {"title": "Routes", "effectiveFrom": "2026-12-24"}
    body = {"paths": [str(files / "routes.geojson")], "options": {}, "set": fields, "replace": found["id"]}
    second = until(client, client.post("/api/aero/import", json=body).json())
    assert second["state"] == "done", second
    assert sets(client) == [second["result"]] == ["files/Routes/2026-12-24"]
    # The old one is gone now, and a download cannot be replaced by a file.
    assert client.post("/api/aero/import", json=body).status_code == 404
    download = load(client, "DE")
    refused = client.post("/api/aero/import", json=body | {"replace": download})
    assert refused.status_code == 422 and "own files" in refused.json()["detail"], refused.text


def test_a_damaged_set_does_not_hide_the_others(client, tmp_path):
    good, bad = load(client, "DE"), load(client, "FR")
    file = tmp_path / "share" / "visualizair" / "aero" / bad / "set.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | {"info": {"title": "France"}}))
    answer = client.get("/api/aero")
    assert answer.status_code == 200, answer.text
    assert sets(client) == [good]
    assert answer.json()["damaged"] == [{"id": bad, "reason": "set.json is damaged."}]
    assert client.get(f"/api/aero/sets/{bad}/airspaces.arrow").status_code == 404
    assert client.delete(f"/api/aero/sets/{bad}").status_code == 204
    assert client.get("/api/aero").json()["damaged"] == [] and not file.exists()


def test_every_country_can_be_chosen_for_own_files(client):
    countries = client.get("/api/aero").json()["countries"]
    names = [country["name"] for country in countries]
    assert len(countries) > 240 and names == sorted(names)
    assert {"code": "AS", "name": "American Samoa"} in countries


def test_a_process_that_has_looked_at_a_file_still_ends_with_the_server(own, files, tmp_path):
    """While it handles files it may finish its work; later, in an analysis, it must not."""
    code = f"""
import sys; sys.path.insert(0, {str(Path(__file__).parent)!r})
import os
from test_analyses import *
from test_aero import *
settings = Settings(library=Library([{str(own.imports.target)!r}]), token="a-token-for-the-tests",
    plugins=(PLUGINS / "hazards",), imports=Imports.allowed(None, [], True, [{str(files)!r}]))
with serve(settings) as client:
    assert inspect(client, Path({str(files / "areas.geojson")!r})).status_code == 200
    pid = process(client)["pid"]
    job = start(client, "hazards.regular-expression")
    wait_until(lambda: client.get(f"/api/jobs/{{job['id']}}").json()["progress"] == 0.25)
    time.sleep(0.5)
    print(pid, flush=True)
    os.kill(os.getpid(), {int(KILL)})
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == KILLED, done.stderr
    wait_until(lambda: not is_alive(int(done.stdout)), 2)


def test_files_that_are_no_aeronautical_data(client, files):
    for name, content in (("a.csv", "a,b\n1,2"), ("b.xml", "<html/>"), ("c.geojson", '{"type":'), ("d", "")):
        (files / name).write_text(content)
        for answer in (inspect(client, files / name),):
            assert answer.status_code == 422 and "Traceback" not in answer.text, answer.text
            assert str(files) not in answer.text
        job = until(client, add(client, files / name))
        assert job["state"] == "failed" and job["error"]["message"] and job["error"]["detail"] is None, job
        assert str(files) not in job["error"]["message"]
    assert sets(client) == []


@pytest.mark.parametrize("address", ["/api/aero/inspect", "/api/aero/import"])
def test_only_files_in_the_allowed_folders(client, files, office, address):
    (files / "link.geojson").symlink_to(office / "DE.geojson")
    (files / ".hidden.geojson").write_text("{}")
    more = {"set": FIELDS} if address.endswith("import") else {}
    for path, status in (
        *((office / "DE.geojson", 403), (SYSTEM_FILE, 403), (files / ".." / "office" / "DE.geojson", 403)),
        *((files / "link.geojson", 403), (files / ".hidden.geojson", 403), (files / "none.xml", 404)),
        *(("areas.geojson", 422), ("https://evil.example/x.xml", 422), ("", 422)),
    ):
        answer = client.post(address, json={"paths": [str(path)], "options": {}} | more)
        assert answer.status_code == status, (path, answer.text)
    assert client.get("/api/jobs").json() == []


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"title": " "}, "needs a title"),
        ({"title": "x" * 201}, "title"),
        ({"country": "../../x"}, "country"),
        ({"country": "de"}, "country"),
        ({"effectiveFrom": "2026-02-30"}, "There is no day 2026-02-30"),
        ({"effectiveFrom": "../../x"}, "effectiveFrom"),
        ({"path": "/tmp"}, "path"),
    ],
)
def test_wrong_fields(client, files, fields, message):
    body = {"paths": [str(files / "areas.geojson")], "options": {}, "set": FIELDS | fields}
    answer = client.post("/api/aero/import", json=body)
    assert answer.status_code == 422 and message in answer.json()["detail"], answer.text


def test_files_can_be_added_where_no_recording_can_be_imported(own, data, files):
    """The server shows a single dataset, so there is no folder for new ones."""
    library = Library([data / "small day"])
    allowed = Imports.allowed(library.folder_for_new(), library.folders, True, [files])
    with serve(replace(own, library=library, imports=allowed)) as client:
        config = client.get("/api/config").json()["imports"]
        assert (config["enabled"], config["folders"]) == (False, [str(files)])
        assert client.get("/api/files").json()["files"][0]["name"] == "areas.geojson"
        assert until(client, add(client, files / "areas.geojson"))["state"] == "done"
        body = {"paths": [str(files / "areas.geojson")], "options": {}}
        refused = client.post("/api/imports/inspect", json=body)
        assert refused.status_code == 403 and "single datasets" in refused.json()["detail"]


def test_in_a_network_the_folders_have_to_be_named(own, data, files):
    with serve(replace(own, imports=Imports.allowed(data, [data], False))) as client:
        refused = inspect(client, files / "areas.geojson")
        assert refused.status_code == 403 and "--import-from" in refused.json()["detail"]


# --- Addresses --------------------------------------------------------------------------------------------------


def test_no_name_leads_to_other_files(client, office, tmp_path):
    (tmp_path / "share" / "secret").parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "share" / "secret").write_text("SECRET")
    source, country, date = load(client, "DE").split("/")
    before = sorted(path for path in tmp_path.rglob("*") if path.is_file())
    for trick in (*TRICKS, "set.json", "documents", "de", "2026-1-1"):
        for method, address in (
            *(("GET", f"{trick}/{country}/{date}/issues"), ("GET", f"{source}/{trick}/{date}/points.arrow")),
            *(("GET", f"{source}/{country}/{trick}/points.arrow"), ("DELETE", f"{trick}/{country}/{date}")),
            *(("DELETE", f"{source}/{trick}/{date}"), ("DELETE", f"{source}/{country}/{trick}")),
            ("GET", f"{source}/{country}/{date}/{trick}.arrow"),
        ):
            status, body = raw_request(client, method, f"/api/aero/sets/{address}")
            assert status in (307, 404, 405, 422), (method, address, status)
            assert b"SECRET" not in body and b"root:" not in body
    assert sorted(path for path in tmp_path.rglob("*") if path.is_file()) == before


def test_the_lists_that_come_with_the_program(client):
    airports = {row["airport"]: row for row in rows(client.get("/api/aero/airports.arrow"))}
    assert airports["EDDH"]["iata"] == "HAM" and airports["EDDH"]["latitude"] == pytest.approx(
        53.63, abs=0.01
    )
    answer = client.get("/api/aero/runways.arrow")
    ends = {row["runway"]: row for row in rows(answer) if row["airport"] == "EDDH"}
    assert set(ends) == {"05", "23", "15", "33"} and ends["23"]["opposite"] == "05"
    again = client.get("/api/aero/runways.arrow", headers={"if-none-match": answer.headers["etag"]})
    assert again.status_code == 304
    for name in ("sets", "../aero", "flights"):
        assert client.get(f"/api/aero/{name}.arrow").status_code in (404, 422)


# --- Search -----------------------------------------------------------------------------------------------------


def through(client, set, uid, **limits):
    return client.post(SEARCH, json={"airspace": {"set": set, "uid": uid}, **limits})


def test_flights_through_an_airspace(client, office):
    id = load(client, "DE")
    table = client.get(f"/api/datasets/{DS}/flights.arrow").content
    ids = [int(row["flight_id"]) for batch in pa.ipc.open_stream(table) for row in batch.to_pylist()]
    assert through(client, id, "ctr").json() == {"flights": [ids[0]]}  # flight 1 is above it
    assert through(client, id, "tma").json() == {"flights": [ids[1], ids[2]]}  # 0 below, 3 above
    first = client.get(f"/api/datasets/{DS}").json()["start"]
    hole = {"start": first + 2400 + 140, "end": first + 2400 + 195}  # while flight 1 crosses it
    assert through(client, id, "tma", **hole).json() == {"flights": []}
    assert through(client, id, "ctr", end=first + 60).json() == {"flights": []}
    assert through(client, id, "ctr", altitudeMin=1100).json() == {"flights": []}
    # The recording begins at 10:00 UTC, which is noon in Berlin.
    noon = {"days": None, "from": 12 * 3600, "to": 13 * 3600, "zone": "Europe/Berlin"}
    assert through(client, id, "ctr", recurring=noon).json() == {"flights": [ids[0]]}
    assert through(client, id, "ctr", recurring=noon | {"zone": "UTC"}).json() == {"flights": []}


def test_an_airspace_that_is_gone(client, office):
    id = load(client, "DE")
    for uid in ("none", "", "'; DROP TABLE flights; --"):
        answer = through(client, id, uid)
        assert answer.status_code == 404 and answer.json()["detail"], answer.text
    for other in ("office/FR/2026-01-01", "../../x", "/etc", "", "x"):
        assert through(client, other, "ctr").status_code == 404, other
    # The source may give it another id with an update; then its name and kind still find it.
    table = rows(client.get(f"/api/aero/sets/{id}/airspaces.arrow"))
    key = next(row["match_key"] for row in table if row["uid"] == "ctr")
    ref = {"set": id, "uid": "of-last-month", "matchKey": key}
    found = client.post(SEARCH, json={"airspace": ref})
    assert found.json() == through(client, id, "ctr").json() and len(found.json()["flights"]) == 1
    # In newer data of the same country it is found again.
    assert through(client, "office/DE/2020-01-01", "ctr").json() == through(client, id, "ctr").json()
    client.delete(f"/api/aero/sets/{id}")
    assert through(client, id, "ctr").status_code == 404


def test_either_a_polygon_or_an_airspace(client):
    polygon = [[9, 53], [11, 53], [10, 54]]
    for body in ({}, {"polygon": polygon, "airspace": {"set": "a/b/c", "uid": "x"}}):
        answer = client.post(SEARCH, json=body)
        assert answer.status_code == 422 and "either a polygon or an airspace" in answer.json()["detail"]


def test_search_in_an_area_with_recurring_times(client):
    polygon = [[9.95, 53.1], [10.05, 53.1], [10.05, 53.2], [9.95, 53.2]]

    def found(**recurring):
        times = {"days": None, "from": None, "to": None, "zone": "UTC"} | recurring
        answer = client.post(SEARCH, json={"polygon": polygon, "recurring": times})
        assert answer.status_code == 200, answer.text
        return len(answer.json()["flights"])

    # 1 May 2026 is a Friday. The flight is in the area about two to four minutes after 10:00 UTC.
    assert (found(), found(days=[4]), found(days=[0, 3])) == (1, 1, 0)
    assert found(**{"from": 10 * 3600, "to": 11 * 3600}) == 1
    assert found(**{"from": 10 * 3600 + 600, "to": 10 * 3600}) == 0
    assert found(days=[3], **{"from": 22 * 3600, "to": 11 * 3600}) == 1  # began on Thursday


@pytest.mark.parametrize(
    ("recurring", "message"),
    [
        ({"zone": "Nowhere/City"}, '"Nowhere/City" is not a time zone'),
        ({"zone": "../../../../etc/passwd"}, "is not a time zone"),
        ({"zone": "/etc/passwd"}, "is not a time zone"),
        ({"zone": "Europe"}, "is not a time zone"),
        ({"zone": "right/Europe/Berlin"}, "is not a time zone"),
        ({"zone": "UTC\0"}, "is not a time zone"),
        ({"zone": ""}, "is not a time zone"),
        ({"zone": "x" * 101}, "zone"),
        ({"days": [7]}, "7 is not a day"),
        ({"days": []}, "at least one day"),
        ({"days": [0] * 8}, "days"),
        ({"from": -1}, "time of the day"),
        ({"to": 90_000}, "time of the day"),
        ({"from": 1.5}, "time of the day"),
    ],
)
def test_wrong_recurring_times(client, recurring, message):
    times = {"days": None, "from": None, "to": None, "zone": "UTC"} | recurring
    for address, body in (
        (SEARCH, {"polygon": [[9, 53], [11, 53], [10, 54]], "recurring": times}),
        (
            "/api/analyses/hazards/process",
            {"dataset": DS, "params": {}, "scope": EVERYTHING | {"recurring": times}},
        ),
    ):
        answer = client.post(address, json=body)
        assert answer.status_code == 422 and message in answer.json()["detail"], answer.text
