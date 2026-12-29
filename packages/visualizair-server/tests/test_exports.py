"""Exports through the interface that the page uses, with the real engine in real processes."""

import base64
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pyarrow.parquet as pq
import pytest
import visualizair as vz
from conftest import HOST, KILL, KILLED, TOKEN, not_on_windows, write_csv
from starlette.testclient import TestClient
from test_analyses import DS, EVERYTHING, is_alive, serve, until, wait_until
from test_command import start as start_command
from test_command import stop as stop_command
from test_guard import TRICKS, raw_request
from visualizair import plugins

from visualizair_server import tasks
from visualizair_server.app import Settings
from visualizair_server.exports import SILENT_SECONDS, ExportFiles
from visualizair_server.library import Library
from visualizair_server.results import Results

#: Takes the place of the engine's function if the filter says so.
SLOW = Path(__file__).parent / "export_plugins"
ADDRESS = f"/api/datasets/{DS}/exports"


@pytest.fixture(scope="module")
def shared(imported, tmp_path_factory):
    """One server for all tests that change no files."""
    folder = tmp_path_factory.mktemp("shared")
    shutil.copytree(imported, folder / "data" / "small day")
    settings = Settings(
        library=Library([folder / "data"]),
        token=TOKEN,
        plugins=(SLOW,),
        results=Results(folder / "results"),
        exports=ExportFiles(folder / "exports"),
    )
    with serve(settings) as client:
        client.exports = folder / "exports"
        yield client


@pytest.fixture
def own(settings, tmp_path) -> Settings:
    """For tests that change the recording or end the server."""
    return replace(settings, plugins=(SLOW,), exports=ExportFiles(tmp_path / "exports"))


def body(client, dataset=DS, **change) -> dict:
    scope = {name: change.pop(name) for name in EVERYTHING if name in change}
    choice = {"format": "parquet", "level": "raw", "points": True, "wholeFlights": False, "filters": []}
    version = client.get(f"/api/datasets/{dataset}").json()["version"]
    return {"version": version, "scope": EVERYTHING | scope} | choice | change


def start(client, **change) -> dict:
    answer = client.post(ADDRESS, json=body(client, **change))
    assert answer.status_code == 200, answer.text
    return answer.json()


def export(client, **change) -> dict:
    return until(client, start(client, **change))


def files(client, job) -> dict[str, bytes]:
    """What is in the zip file, by name without the folder."""
    assert job["state"] == "done", job["error"]
    with zipfile.ZipFile(io.BytesIO(client.get(f"/api/exports/{job['result']}.zip").content)) as archive:
        assert archive.testzip() is None
        (folder,) = {name.split("/")[0] for name in archive.namelist()}
        assert re.fullmatch(rf"{DS}-export-\d{{4}}-\d\d-\d\d-\d{{4}}", folder)
        return {name.removeprefix(f"{folder}/"): archive.read(name) for name in archive.namelist()}


def preview(client, **change) -> dict:
    answer = client.post(f"{ADDRESS}/preview", json=body(client, **change))
    assert answer.status_code == 200, answer.text
    return answer.json()


def bits(*flights: int) -> str:
    return base64.b64encode(bytes([sum(1 << flight for flight in flights)])).decode()


def left_over(folder: Path) -> list[str]:
    """Files that are no finished exports. Not with rglob: until Python 3.12 it fails if a folder goes meanwhile."""
    found = (Path(parent, name) for parent, _, names in os.walk(folder) for name in names)
    return [str(file) for file in found if file.suffix != ".zip"]


# --- What comes out ---------------------------------------------------------------------------------------------


def test_every_format_arrives_as_one_zip_file(shared):
    contents = {
        "parquet": {"flights.parquet", "points.parquet"},
        "csv": {"flights.csv", "points.csv"},
        "geojson": {"flights.geojson"},
        "traffic": {"traffic.parquet"},
    }
    for format, names in contents.items():
        job = export(shared, format=format)
        assert job["state"] == "done", job["error"]
        assert (job["kind"], job["title"], job["progress"]) == ("export", "Export small day", 1)
        found = files(shared, job)
        assert set(found) == names | {"README.txt", "about.json"}
        text = found["README.txt"].decode()
        assert "Generated" in text and "CC0-1.0" in text
        assert str(shared.exports) not in text + found["about.json"].decode()
    assert not left_over(shared.exports)


def test_the_answer_with_the_file(shared):
    address = f"/api/exports/{export(shared, format='csv')['result']}.zip"
    answer = shared.get(address)
    assert answer.headers["content-type"] == "application/zip"
    assert re.fullmatch(
        rf'attachment; filename="{DS}-export-[0-9-]+\.zip"', answer.headers["content-disposition"]
    )
    assert "content-encoding" not in answer.headers and answer.headers["cache-control"] == "no-store"
    # The page asks for the size first, and a browser may go on with a download that was interrupted.
    head = shared.head(address)
    assert head.content == b"" and int(head.headers["content-length"]) == len(answer.content)
    part = shared.get(address, headers={"range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == answer.content[100:200]


def test_only_what_the_filters_leave(shared):
    """The four flights begin 40 minutes apart, take ten minutes and fly 500 m higher one after the other."""
    began = shared.get(f"/api/datasets/{DS}").json()["start"]
    scope = {"flightBits": bits(0, 1, 2), "start": began, "end": began + 2700, "altitudeMin": 900}
    for level, whole, flights, rows in (
        ("raw", False, 2, 120 + 61),
        ("raw", True, 2, 240),
        ("30s", False, 2, None),
    ):
        choice = scope | {"level": level, "wholeFlights": whole}
        told = preview(shared, **choice)
        found = files(shared, export(shared, **choice, filters=["Runway use: landing, 23"]))
        points = pq.read_table(io.BytesIO(found["points.parquet"]))
        assert pq.read_table(io.BytesIO(found["flights.parquet"])).num_rows == told["flights"] == flights
        assert len(points) == told["rows"] and (rows is None or len(points) == rows)
        assert set(points["callsign"].to_pylist()) == {"TEST0", "TEST1"}
    assert "Runway use: landing, 23" in " ".join(found["README.txt"].decode().split())
    assert "Runway use: landing, 23" in json.dumps(json.loads(found["about.json"]))


def test_only_the_list_of_flights(shared):
    told = preview(shared, points=False, format="csv")
    found = files(shared, export(shared, points=False, format="csv"))
    assert set(found) == {"flights.csv", "README.txt", "about.json"}
    assert len(list(csv.reader(io.StringIO(found["flights.csv"].decode("utf-8-sig"))))) == 1 + 4
    assert (told["flights"], told["rows"]) == (4, 0)


def test_the_size_that_is_told_before_is_about_right(shared):
    for format in ("parquet", "csv", "geojson", "traffic"):
        told = preview(shared, format=format)
        size = int(
            shared.head(f"/api/exports/{export(shared, format=format)['result']}.zip").headers[
                "content-length"
            ]
        )
        assert size / 8 < told["bytes"] < size * 8, (format, told, size)
        assert told["bytes"] <= told["unpacked"]


def test_nothing_is_left_by_the_filters(shared):
    nothing = {"altitudeMin": 17_000}
    assert preview(shared, **nothing)["flights"] == 0
    # The page does not offer it. Whoever asks all the same gets a sentence or empty tables, but no mistake.
    job = export(shared, **nothing)
    assert job["state"] == "done" or job["error"]["detail"] is None
    assert not left_over(shared.exports)


def test_whether_the_data_may_be_passed_on(shared, own, data, tmp_path):
    told = preview(shared)
    assert told["redistributable"] is True and any("CC0-1.0" in sentence for sentence in told["licence"])
    vz.import_tracks(
        write_csv(tmp_path / "tracks.csv"),
        data / "unknown",
        units={"altitude": "m", "groundspeed": "m/s"},
        source_name="A friend",
    )
    with serve(replace(own, library=Library([data]))) as client:
        request = body(client, "unknown")
        told = client.post("/api/datasets/unknown/exports/preview", json=request).json()
        assert told["redistributable"] is False and "A friend" in " ".join(told["licence"])
        job = until(client, client.post("/api/datasets/unknown/exports", json=request).json())
        content = client.get(f"/api/exports/{job['result']}.zip").content
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            (readme,) = [name for name in archive.namelist() if name.endswith("README.txt")]
            assert told["licence"][0][:40] in " ".join(archive.read(readme).decode().split())


# --- Several at once, cancelling --------------------------------------------------------------------------------


def test_two_pages_export_one_after_the_other(shared, tmp_path):
    first = start(shared, filters=[f"wait:{tmp_path / 'go'}"])
    until(shared, first, "running")
    second, third = start(shared, format="csv"), start(shared, format="csv")
    time.sleep(0.3)
    assert until(shared, second, "waiting")["progress"] == 0
    # The answer to a question does not wait for the export of the other page.
    assert preview(shared)["flights"] == 4
    assert shared.delete(f"/api/jobs/{second['id']}").json()["state"] == "cancelled"
    (tmp_path / "go").touch()
    assert "points.parquet" in files(shared, until(shared, first))
    assert "points.csv" in files(shared, until(shared, third))
    assert until(shared, second)["state"] == "cancelled"
    assert not left_over(shared.exports)


@pytest.mark.parametrize("how", ["wait:/never", "stubborn"])
def test_a_cancel_leaves_nothing(shared, how):
    job = start(shared, filters=[how])
    wait_until(lambda: shared.get(f"/api/jobs/{job['id']}").json()["progress"] > 0)
    assert left_over(shared.exports)
    began = time.monotonic()
    shared.delete(f"/api/jobs/{job['id']}")
    ended = until(shared, job)
    assert (ended["state"], ended["result"], ended["error"]) == ("cancelled", None, None)
    assert time.monotonic() - began < (1 if "wait" in how else 4)
    assert not left_over(shared.exports)
    assert export(shared)["state"] == "done"


def test_the_map_does_not_wait_for_an_export(shared, tmp_path):
    address = f"/api/datasets/{DS}/tracks/2026-05-01/raw/10.arrow"
    shared.get(address)
    job = start(shared, filters=[f"wait:{tmp_path / 'go'}"])
    until(shared, job, "running")
    began = time.monotonic()
    for _ in range(10):
        assert shared.get(address).status_code == 200
    assert time.monotonic() - began < 2
    (tmp_path / "go").touch()
    until(shared, job)


# --- What can go wrong ------------------------------------------------------------------------------------------


def test_a_full_disk_is_explained(shared):
    job = export(shared, filters=["full disk"])
    assert job["state"] == "failed" and job["error"]["detail"] is None
    assert job["error"]["message"].startswith(
        f"The disk is full. An export is put together in {shared.exports}"
    )
    assert not left_over(shared.exports)


def test_a_full_disk_before_anything_is_written(own, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    with serve(own) as client:
        monkeypatch.setattr(ExportFiles, "make_work_folder", full)
        job = export(client)
        assert job["state"] == "failed" and job["error"]["message"].startswith("The disk is full.")
        monkeypatch.undo()
        assert export(client)["state"] == "done"


def test_a_mistake_of_the_program_has_its_traceback(shared):
    job = export(shared, filters=["mistake:what happened"])
    assert job["state"] == "failed" and "what happened" in job["error"]["message"]
    assert "plugin.py" in job["error"]["detail"]
    assert not left_over(shared.exports)


def test_a_recording_that_is_replaced(own, data, tmp_path):
    manifest = data / "small day" / "manifest.json"
    with serve(own) as client:
        old = body(client)

        def replace_it():
            version = client.get(f"/api/datasets/{DS}").json()["version"]
            manifest.touch()
            wait_until(lambda: client.get(f"/api/datasets/{DS}").json()["version"] != version)

        running = start(client, filters=[f"wait:{tmp_path / 'go'}"])
        until(client, running, "running")
        waiting = start(client)
        replace_it()
        # Numbers of flights that were chosen in the old one mean others now.
        for address in (ADDRESS, f"{ADDRESS}/preview"):
            answer = client.post(address, json=old)
            assert answer.status_code == 409 and "replaced" in answer.json()["detail"]
        (tmp_path / "go").touch()
        for job in (running, waiting):
            ended = until(client, job)
            assert ended["state"] == "failed" and "replaced" in ended["error"]["message"]
        assert export(client)["state"] == "done"
        shutil.rmtree(data / "small day")
        wait_until(lambda: client.get(f"/api/datasets/{DS}").status_code == 404)
        assert client.post(ADDRESS, json=old).status_code == 404
    assert not left_over(tmp_path / "exports")


def test_a_recording_that_is_removed(own, data, tmp_path):
    with serve(own) as client:
        job = start(client, filters=[f"wait:{tmp_path / 'go'}"])
        wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["progress"] > 0)
        shutil.rmtree(data / "small day")
        (tmp_path / "go").touch()
        error = until(client, job)["error"]
        assert error["detail"] is None and "removed or replaced during the export" in error["message"]
    assert not left_over(tmp_path / "exports")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"format": "xlsx"}, "format"),
        ({"level": "1s"}, "level"),
        ({"filters": ["x"] * 101}, "filters"),
        ({"filters": ["x" * 1001]}, "filters"),
        ({"out": "/tmp"}, "out"),
        ({"scope": {}}, "scope.start"),
    ],
)
def test_wrong_requests(shared, change, message):
    for address in (ADDRESS, f"{ADDRESS}/preview"):
        answer = shared.post(address, json=body(shared) | change)
        assert answer.status_code == 422 and message in answer.json()["detail"]
    assert shared.post("/api/datasets/none/exports", json=body(shared)).status_code == 404


def test_flights_that_do_not_fit_the_recording(shared):
    for given, message in (("x", "damaged"), ("AAAAAAAAAAAA", "another version")):
        answer = shared.post(f"{ADDRESS}/preview", json=body(shared, flightBits=given))
        assert answer.status_code == 422 and message in answer.json()["detail"]
        job = export(shared, flightBits=given)
        assert message in job["error"]["message"] and job["error"]["detail"] is None
    # Nine million flights fit into a request, a third more do not.
    for size, status in ((1_500_000, 422), (4_000_000, 413)):
        given = base64.b64encode(bytes(size)).decode()
        assert shared.post(f"{ADDRESS}/preview", json=body(shared, flightBits=given)).status_code == status


def test_no_name_leads_to_other_files(shared):
    (finished,) = {export(shared)["result"]}
    for trick in (*TRICKS, "0" * 32, finished[:-1], finished.upper() + "0", f"{finished}%00"):
        for method in ("GET", "HEAD"):
            status, answer = raw_request(shared, method, f"/api/exports/{trick}.zip")
            assert status in (307, 404, 405, 422), (trick, status)
            assert b"root:" not in answer and b"PK" not in answer


def test_other_people_and_other_websites(shared):
    address = f"/api/exports/{export(shared)['result']}.zip"
    request = body(shared)
    stranger = TestClient(shared.app, base_url=f"http://{HOST}", raise_server_exceptions=False)
    stranger.portal = shared.portal  # the same event loop, as in the real server
    assert stranger.get(address).status_code == stranger.head(address).status_code == 401
    # The cookie of the page goes along with whatever another website asks for.
    page = {"cookie": f"visualizair-8765={TOKEN}"}
    assert stranger.get(address, headers=page).status_code == 200
    before = len(shared.get("/api/jobs").json())
    for origin, status in (("http://evil.example", 403), ("null", 403), (f"http://{HOST}", 200)):
        for path in (ADDRESS, f"{ADDRESS}/preview"):
            answer = stranger.post(path, json=request, headers=page | {"origin": origin})
            assert answer.status_code == status, (origin, path)
    assert len(shared.get("/api/jobs").json()) == before + 1
    assert stranger.get(address, headers=page | {"host": "evil.example"}).status_code == 403


# --- How long files are kept ------------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    def make(**limits) -> ExportFiles:
        return ExportFiles(tmp_path / "exports", **limits)

    return make


def add(store: ExportFiles, size: int) -> str:
    work = store.make_work_folder()
    (work / "x.zip").write_bytes(bytes(size))
    id = store.publish(work / "x.zip", "x.zip")
    work.rmdir()
    return id


def test_the_oldest_files_go_when_they_need_too_much_room(store):
    exports = store(max_bytes=100)
    ids = [add(exports, 40) for _ in range(3)]
    assert [exports.find(id) is not None for id in ids] == [False, True, True]
    large = add(exports, 500)  # nobody could have it otherwise
    assert exports.find(large).bytes == 500 and exports.find(ids[2]) is None
    assert len(list(exports.folder.rglob("*.zip"))) == 1


def test_old_files_go_and_only_the_user_can_read_new_ones(store):
    exports = store(max_age=0.2)
    id = add(exports, 1)
    path = exports.find(id).path
    if os.name == "posix":
        assert path.parent.stat().st_mode & 0o777 == 0o700
    time.sleep(0.25)
    exports.tidy()
    assert exports.find(id) is None and not path.exists()


def test_what_a_killed_server_has_left_goes_and_the_files_of_others_stay(store):
    killed, neighbour, mine = store(), store(), store()
    lost, kept = add(killed, 1), add(neighbour, 1)
    long_ago = time.time() - SILENT_SECONDS - 60
    for silent in (killed, neighbour):
        os.utime(silent.find(lost if silent is killed else kept).path.parent, (long_ago, long_ago))
    neighbour.tidy()  # as every server does now and then
    mine.tidy()
    assert killed.find(lost) is None and neighbour.find(kept)
    mine.close()
    neighbour.close()
    assert not mine.folder.exists()


def test_only_the_files_of_servers_are_removed(tmp_path):
    """The folder can be a link to a large disk, where the user has other things as well."""
    disk = tmp_path / "disk"
    long_ago = time.time() - 2 * SILENT_SECONDS
    kept = ["photos/a.jpg", "0123456789abcdef/thesis.txt", ".work-0123456789abcdef/x"]
    ours = ["00112233445566ff/" + "0" * 32 + ".zip", "00112233445566fe/.work-0123456789abcdef/points.csv"]
    for name in [*kept, *ours]:
        (disk / name).parent.mkdir(parents=True)
        (disk / name).touch()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (disk / "0011223344556677").symlink_to(elsewhere)
    for file in disk.iterdir():
        os.utime(file, (long_ago, long_ago))
    (tmp_path / "exports").symlink_to(disk)
    ExportFiles(tmp_path / "exports").tidy()
    assert {file.relative_to(disk).as_posix() for file in disk.rglob("*") if file.is_file()} == set(kept)
    assert elsewhere.is_dir() and (disk / "0011223344556677").is_symlink()


def test_nothing_is_left_when_the_server_ends(own, tmp_path):
    with serve(own) as client:
        export(client)
        job = start(client, filters=["wait:/never"])
        wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["progress"] > 0)
        start(client)  # waits
        assert left_over(tmp_path / "exports")
    assert not (tmp_path / "exports").exists()


def test_the_name_of_a_recording_does_not_make_paths_long(own, data, tmp_path):
    """Windows allows 260 characters, and the folder for the cache already takes many of them."""
    name = "a" * 80
    (data / "small day").rename(data / name)
    own.library.refresh()
    with serve(own) as client:
        ask = body(client, dataset=name, filters=["wait:/never"])
        job = client.post(f"/api/datasets/{name}/exports", json=ask).json()
        wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["progress"] > 0)
        written = [file for file in (tmp_path / "exports").rglob("*") if file.is_file()]
        assert written and max(len(str(file.relative_to(tmp_path / "exports"))) for file in written) < 80


@not_on_windows
def test_ctrl_c_during_an_export(data, tmp_path):
    process, printed = start_command(data, "--plugins", SLOW, XDG_CACHE_HOME=str(tmp_path / "cache"))
    address, token = re.search(r"Open (\S+)/\?token=(\S+)", printed).groups()
    folder = tmp_path / "cache" / "visualizair" / "exports"
    with httpx.Client(base_url=address, headers={"authorization": f"Bearer {token}"}) as client:
        job = start(client, filters=["wait:/never"])
        wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["progress"] > 0)
        assert left_over(folder)
    began = time.monotonic()
    assert "never" not in stop_command(process)
    assert time.monotonic() - began < 3 and not folder.exists()


@pytest.mark.parametrize(("how", "text"), [("wait:/never", "Writing"), ("pack slowly", "Packing")])
def test_a_killed_server_leaves_no_half_export(own, tmp_path, how, text):
    code = f"""
import gc, sys; sys.path.insert(0, {str(Path(__file__).parent)!r})
from test_exports import *
from visualizair_server.workers import Worker
settings = Settings(library=Library([{str(tmp_path / "data")!r}]), token=TOKEN, plugins=(SLOW,),
    results=Results(Path({str(tmp_path / "results")!r})), exports=ExportFiles(Path({str(tmp_path / "exports")!r})))
with serve(settings) as client:
    job = start(client, filters=[{how!r}])
    wait_until(lambda: {text!r} in client.get(f"/api/jobs/{{job['id']}}").json()["text"])
    print(*(worker.pid for worker in gc.get_objects() if isinstance(worker, Worker)), flush=True)
    os.kill(os.getpid(), {int(KILL)})
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == KILLED, done.stderr
    pids = list(map(int, done.stdout.split()))
    assert pids
    wait_until(lambda: not any(map(is_alive, pids)))
    assert not [names for _, _, names in os.walk(tmp_path / "exports") if names]


def test_a_failed_export_is_removed_before_the_process_may_end(tmp_path, monkeypatch):
    """On Windows and macOS it ends the moment it no longer stays, if the server has gone."""
    folder, there = tmp_path / "work", []
    interruptions = [plugins.Cancelled(), plugins.Cancelled()]
    remove = shutil.rmtree

    def fail(task):
        (folder / "files").mkdir(parents=True)
        raise plugins.Cancelled

    def interrupted(*arguments, **options):
        if interruptions:
            raise interruptions.pop()
        remove(*arguments, **options)

    monkeypatch.setattr(tasks, "stay_with_server", lambda stay: there.append((stay, folder.exists())))
    monkeypatch.setattr(tasks, "_export_choice", fail)
    monkeypatch.setattr(shutil, "rmtree", interrupted)
    with pytest.raises(plugins.Cancelled):
        tasks.export_files({"folder": str(folder), "name": "x"}, SimpleNamespace())
    assert there == [(True, False), (False, False)] and not interruptions


def test_the_words_of_a_filter_are_no_way_out(shared):
    """They come from the page, and end up in text files only."""
    found = files(shared, export(shared, filters=["../../x\n\x1b[31m", "=cmd()"]))
    assert "\x1b" not in found["README.txt"].decode() and "=cmd()" in found["README.txt"].decode()


def test_plugins_have_their_own_folder_for_results():
    assert ExportFiles().folder == plugins.cache_folder() / "exports" != plugins.results_folder()
