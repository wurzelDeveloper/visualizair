"""Analyses through the interface that the page uses, with real plugins in real processes."""

import asyncio
import base64
import contextlib
import itertools
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import visualizair as vz
from conftest import BEARER, HOST, KILL, KILLED, not_on_windows
from starlette.testclient import TestClient
from test_command import start as start_command
from test_command import stop as stop_command
from test_guard import TRICKS, is_the_page, raw_request
from visualizair import plugins

from visualizair_server import tasks
from visualizair_server.app import Settings, create_app
from visualizair_server.catalog import Catalog
from visualizair_server.library import Library
from visualizair_server.results import Results
from visualizair_server.worker import Connection
from visualizair_server.workers import Worker, Workers

PLUGINS = Path(__file__).parent / "plugins"
DS = "small-day-342b42"
EVERYTHING = {
    **{"start": None, "end": None, "altitudeMin": None, "altitudeMax": None},
    **{"recurring": None, "flightBits": None},
}


def serve(settings: Settings) -> TestClient:
    return TestClient(
        create_app(settings), base_url=f"http://{HOST}", headers=BEARER, raise_server_exceptions=False
    )


@pytest.fixture(scope="module")
def shared(imported, tmp_path_factory):
    """One server for all tests that change no files, because a process for plugins takes a second to start."""
    folder = tmp_path_factory.mktemp("shared")
    shutil.copytree(imported, folder / "data" / "small day")
    settings = Settings(
        library=Library([folder / "data"]),
        token="a-token-for-the-tests",
        style=folder / "style.toml",
        plugins=(PLUGINS,),
        results=Results(folder / "results"),
    )
    with serve(settings) as client:
        yield client


@pytest.fixture
def own(settings, tmp_path):
    """Settings with a copy of the plugins that the test may change."""
    shutil.copytree(PLUGINS, tmp_path / "plugins")
    return replace(settings, plugins=(tmp_path / "plugins",))


def start(client, name, params=None, **scope) -> dict:
    body = {"dataset": DS, "params": params or {}, "scope": EVERYTHING | scope}
    answer = client.post(f"/api/analyses/{name.replace('.', '/')}", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def until(client, job, *states, seconds=20) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        now = client.get(f"/api/jobs/{job['id']}").json()
        if now["state"] in (states or ("done", "failed", "cancelled")):
            return now
        time.sleep(0.03)
    pytest.fail(f"still {now}")


def run(client, name, params=None, **scope) -> dict:
    return until(client, start(client, name, params, **scope))


def facts(client, job) -> dict:
    assert job["state"] == "done", job
    return {f["label"]: f["value"] for f in client.get(f"/api/results/{job['result']}").json()["facts"]}


numbers = itertools.count(10_000)


def process(client) -> dict:
    """What the next free process tells about itself. The filter makes each request a new one."""
    return facts(client, run(client, "hazards.process", altitudeMax=next(numbers)))


def is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        command = ["tasklist", "/NH", "/FO", "CSV", "/FI", f"PID eq {pid}"]
        return f'"{pid}"' in subprocess.run(command, capture_output=True, text=True).stdout
    if sys.platform != "linux":
        command = ["ps", "-o", "stat=", "-p", str(pid)]  # empty if there is none, Z if it has ended
        state = subprocess.run(command, capture_output=True, text=True).stdout.strip()
        return state != "" and not state.startswith("Z")
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # the second one if it ends while the file is read
        return False


def wait_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.03)


# --- Plugins and results ----------------------------------------------------------------------------------------


def test_plugins(shared):
    answer = shared.get("/api/plugins").json()
    assert answer["problems"] == []
    simple = next(plugin for plugin in answer["plugins"] if plugin["id"] == "simple")
    assert simple["analyses"][0]["parameters"]["properties"]["above_m"]["default"] == 0
    assert simple["web"] == f"/api/plugins/simple/web/{simple['version']}/index.js"
    script = shared.get(simple["web"])
    assert "export default" in script.text and script.headers["content-type"].startswith("text/javascript")
    assert "immutable" in script.headers["cache-control"]
    assert "part = 1" in shared.get(simple["web"].replace("index", "part")).text
    # A page that has not yet heard of a change asks for the version before it, and must not keep what it gets.
    late = shared.get(simple["web"].replace(simple["version"], "0" * 16))
    assert late.text == script.text and late.headers["cache-control"] == "no-store"


def test_a_result_with_its_files(shared):
    job = run(shared, "simple.flights", {"above_m": 1200})
    assert (job["kind"], job["title"], job["progress"]) == ("analysis", "Flights above an altitude", 1)
    info = shared.get(f"/api/results/{job['result']}").json()
    assert info["dataset"] == DS and info["params"] == {"above_m": 1200}
    assert info["datasetVersion"] == shared.get(f"/api/datasets/{DS}").json()["version"]
    assert info["scope"] == {k: v for k, v in EVERYTHING.items() if k != "flightBits"} | {
        "flights": 4,
        "where": None,
    }
    assert info["facts"] == [{"label": "Flights", "value": 3}, {"label": "Colour", "value": "orange"}]
    assert info["layers"][0]["kind"] == "flights" and info["charts"][0]["kind"] == "vega-lite"

    tables = f"/api/results/{job['result']}/tables/flights"
    arrow = shared.get(f"{tables}.arrow")
    assert arrow.headers["content-type"] == "application/vnd.apache.arrow.stream"
    (batch,) = pa.ipc.open_stream(arrow.content)
    assert batch.num_rows == 3 and not any(pa.types.is_int64(field.type) for field in batch.schema)
    csv = shared.get(f"{tables}.csv")
    assert csv.headers["content-disposition"] == 'attachment; filename="simple.flights-flights.csv"'
    header, first, *_ = csv.text.splitlines()
    assert header == "flight_id,callsign,start,altitude_max_m" and first.split(",")[1] == "TEST1"
    assert first.split(",")[2].startswith("2026-05-01 10:40:00")
    parquet = shared.get(f"{tables}.parquet")
    assert pq.read_table(pa.BufferReader(parquet.content))["callsign"].to_pylist() == [
        "TEST1",
        "TEST2",
        "TEST3",
    ]


def test_the_filters_of_the_page(shared):
    bits = base64.b64encode(bytes([0b0101])).decode()
    assert facts(shared, run(shared, "simple.flights", flightBits=bits))["Flights"] == 2
    start = shared.get(f"/api/datasets/{DS}").json()["start"]
    job = run(shared, "simple.flights", start=start + 1000, end=start + 3000, altitudeMin=100)
    assert facts(shared, job)["Flights"] == 1


def test_a_stored_result_is_there_at_once(shared):
    first = run(shared, "simple.flights", {"above_m": 1})
    for same in ({"above_m": 1}, {"above_m": 1.0}):
        again = start(shared, "simple.flights", same)
        assert (again["state"], again["result"], again["progress"]) == ("done", first["result"], 1)
        assert again["id"] != first["id"]
        assert shared.get(f"/api/jobs/{again['id']}").json() == again
    # A default that is written out is the same request, another value or filter is not.
    default = run(shared, "simple.flights")["result"]
    assert start(shared, "simple.flights", {"above_m": 0})["result"] == default
    assert start(shared, "simple.flights", altitudeMax=1e5)["state"] == "waiting"


def test_equal_requests_at_the_same_time_are_one_job(shared, tmp_path):
    go = str(tmp_path / "go")
    first = start(shared, "hazards.wait", {"text": go})
    assert start(shared, "hazards.wait", {"text": go})["id"] == first["id"]
    until(shared, first, "running")
    assert start(shared, "hazards.wait", {"text": go})["id"] == first["id"]
    assert start(shared, "hazards.wait", {"text": go, "seconds": 0.1})["id"] != first["id"]
    Path(go).touch()
    assert until(shared, first)["state"] == "done"


def test_two_run_and_the_others_wait_in_order(shared, tmp_path):
    jobs = [start(shared, "hazards.wait", {"text": str(tmp_path / str(i))}) for i in range(5)]
    until(shared, jobs[1], "running")

    def states():
        return [shared.get(f"/api/jobs/{job['id']}").json()["state"] for job in jobs]

    assert states() == ["running", "running", "waiting", "waiting", "waiting"]
    assert [job["id"] for job in shared.get("/api/jobs").json()[:5]] == [job["id"] for job in reversed(jobs)]
    stopped = shared.delete(f"/api/jobs/{jobs[2]['id']}").json()
    assert stopped["state"] == "cancelled"
    (tmp_path / "1").touch()
    until(shared, jobs[3], "running")
    assert states() == ["running", "done", "cancelled", "running", "waiting"]
    for i in range(5):
        (tmp_path / str(i)).touch()
    assert until(shared, jobs[4])["state"] == "done"


@pytest.mark.parametrize(
    ("address", "body", "status", "message"),
    [
        ("simple/nothing", {}, 404, "There is no analysis 'simple.nothing'"),
        ("nothing/flights", {}, 404, "There is no analysis 'nothing.flights'"),
        ("simple/flights", {"dataset": "none"}, 404, "There is no dataset 'none'"),
        ("simple/flights", {"scope": {}}, 422, "scope.start"),
        ("simple/flights", {"scope": EVERYTHING | {"where": "true"}}, 422, "scope.where"),
        ("simple/flights", {"params": []}, 422, "params"),
    ],
)
def test_wrong_requests(shared, address, body, status, message):
    given = {"dataset": DS, "params": {}, "scope": EVERYTHING} | body
    answer = shared.post(f"/api/analyses/{address}", json=given)
    assert answer.status_code == status and message in answer.json()["detail"]


@pytest.mark.parametrize(
    ("params", "scope", "message"),
    [
        ({"above_m": -1}, {}, "above_m must be at least 0"),
        ({"above": 1}, {}, 'There is no parameter "above"'),
        ({}, {"flightBits": "x"}, "The list of flights is damaged"),
        ({}, {"flightBits": "AAAAAAAAAAAA"}, "another version"),
    ],
)
def test_wrong_values_fail_with_a_sentence_and_no_traceback(shared, params, scope, message):
    job = run(shared, "simple.flights", params, **scope)
    assert job["state"] == "failed" and message in job["error"]["message"]
    assert job["error"]["detail"] is None


def test_no_name_leads_to_other_files(shared):
    simple = next(p for p in shared.get("/api/plugins").json()["plugins"] if p["id"] == "simple")
    result = f"/api/results/{run(shared, 'simple.flights', {'above_m': 2})['result']}"
    web = f"/api/plugins/simple/web/{simple['version']}"
    for trick in (*TRICKS, "../plugin.py", "%2e%2e%2fplugin.py", "result.json", "flights%2f..%2fresult"):
        for address in (
            *(f"{web}/{trick}", f"/api/plugins/{trick}/web/{simple['version']}/index.js"),
            *(f"/api/plugins/simple/web/{trick}/index.js", f"{result}/tables/{trick}.csv"),
            *(f"{result}/tables/flights.{trick}", f"{result}/charts/{trick}.png", f"/api/results/{trick}"),
            *(f"/api/jobs/{trick}", f"/api/results/{trick}/tables/flights.csv"),
        ):
            status, body = raw_request(shared, "GET", address)
            assert status in (307, 404, 405, 422) or address.endswith("/") or is_the_page(address, body), (
                address
            )
            assert b"vz.Plugin" not in body and b"root:" not in body and b"datasetVersion" not in body
    assert shared.get(f"{result}/charts/0.png").status_code == 404  # that one is no image


def test_a_file_of_a_plugin_is_never_on_another_disk_or_computer(own, monkeypatch):
    """Windows would ask the computer for it, and offer it the login of the user."""
    asked, resolve = [], Path.resolve
    monkeypatch.setattr(
        Path, "resolve", lambda path, *a, **k: asked.append(str(path)) or resolve(path, *a, **k)
    )
    with serve(own) as client:
        simple = next(p for p in client.get("/api/plugins").json()["plugins"] if p["id"] == "simple")
        for path in (
            r"\\192.0.2.1\s\x.js",
            "//192.0.2.1/s/x.js",
            r"\??\UNC\192.0.2.1\s\x.js",
            "C:/x.js",
            "index.js::$DATA",
        ):
            address = simple["web"].replace("index.js", quote(path, safe=""))
            assert client.get(address).status_code == 404
        assert client.get(simple["web"]).status_code == 200
    assert asked and not [path for path in asked if "192.0.2.1" in path or "$DATA" in path]


def test_links_do_not_lead_out_of_the_web_folder(own, tmp_path):
    web = tmp_path / "plugins" / "simple" / "web"
    (tmp_path / "secret.js").write_text("SECRET")
    (web / "secret.js").symlink_to(tmp_path / "secret.js")
    (web / "code.js").symlink_to(web.parent / "plugin.py")
    (web / "same.js").symlink_to(web / "part.js")
    with serve(own) as client:
        simple = next(p for p in client.get("/api/plugins").json()["plugins"] if p["id"] == "simple")
        for name, status in (("secret", 404), ("code", 404), ("same", 200), ("none", 404)):
            assert client.get(simple["web"].replace("index", name)).status_code == status
        # Until the change has been noticed, the browser must not keep the new file under the old version.
        (web / "part.js").write_text("new")
        now = client.get(simple["web"].replace("index", "part"))
        assert now.headers["cache-control"] == "no-store"
        # A mistake in the Python part is no reason to call the web part missing.
        (web.parent / "plugin.py").write_text("(")
        wait_until(lambda: "simple" not in {p["id"] for p in client.get("/api/plugins").json()["plugins"]})
        assert client.get(simple["web"]).status_code == 200


# --- Plugins that do not behave ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "message", "detail"),
    [
        ("mistake", "KeyError: 'missing' (plugin.py, line", ["in mistake", "before the mistake"]),
        ("leave", "The plugin ended its process (exit code 3)", ["last words"]),
        (
            "crash",
            "crashed (access violation)" if sys.platform == "win32" else "crashed (SIGSEGV)",
            ["in crash"],
        ),
        pytest.param("killed", "probably because the computer ran out of memory", [], marks=not_on_windows),
        ("sys-exit", "sys.exit('enough')", ["in sys_exit"]),
        ("no-memory", "not enough memory", []),
        ("raw-output", "ValueError: end", ['{"type": "done", "id": 1}', "from a child"]),
        ("endless-text", "printed more than 20 MB of text", []),
    ],
)
def test_mistakes_end_in_a_failed_job(shared, name, message, detail):
    job = run(shared, f"hazards.{name}")
    assert job["state"] == "failed" and message in job["error"]["message"], job
    for text in detail:
        assert text in job["error"]["detail"]
    assert len(job["error"]["detail"] or "") < 200_000
    assert facts(shared, run(shared, "simple.flights", {"above_m": len(name)}))["Flights"] == 4


def test_the_last_lines_and_not_too_much_progress(shared):
    with shared.websocket_connect(f"ws://{HOST}/api/events") as socket:
        job = start(shared, "hazards.much-progress")
        began, told = time.monotonic(), []
        while True:
            message = socket.receive_json()
            if message["type"] == "job" and message["job"]["id"] == job["id"]:
                told.append(message["job"])
                if message["job"]["state"] == "failed":
                    break
    assert len(told) <= 3 + 5 * (time.monotonic() - began)
    assert [j["progress"] for j in told] == sorted(j["progress"] for j in told)
    detail = told[-1]["error"]["detail"]
    assert "line 299" in detail and "line 200" in detail and "line 199" not in detail


@pytest.mark.parametrize("name", ["sleep", "busy", "query", "wait"])
def test_a_cancel_interrupts_and_the_process_can_be_used_again(shared, name):
    before = process(shared)
    job = start(shared, f"hazards.{name}", {"seconds": 31} if name in ("sleep", "wait") else {})
    until(shared, job, "running")
    wait_until(lambda: shared.get(f"/api/jobs/{job['id']}").json()["progress"] == 0.25)
    began = time.monotonic()
    shared.delete(f"/api/jobs/{job['id']}")
    ended = until(shared, job)
    assert (ended["state"], ended["error"], ended["result"]) == ("cancelled", None, None)
    assert time.monotonic() - began < 1
    assert process(shared)["pid"] == before["pid"] and is_alive(before["pid"])
    assert shared.delete(f"/api/jobs/{job['id']}").json() == ended  # once more changes nothing


@pytest.mark.parametrize("name", ["stubborn", "regular-expression"])
def test_who_does_not_listen_is_ended_after_two_seconds(shared, name):
    job = start(shared, f"hazards.{name}")
    wait_until(lambda: shared.get(f"/api/jobs/{job['id']}").json()["progress"] == 0.25)
    time.sleep(0.5)
    began = time.monotonic()
    assert shared.delete(f"/api/jobs/{job['id']}").json()["text"] == "Stopping"
    assert until(shared, job)["state"] == "cancelled"
    assert 1.5 < time.monotonic() - began < 3
    assert run(shared, "simple.flights", {"above_m": 7})["state"] == "done"


def test_cancelling_and_asking_again_starts_again(shared, tmp_path):
    first = start(shared, "hazards.stubborn")
    until(shared, first, "running")
    shared.delete(f"/api/jobs/{first['id']}")
    second = start(shared, "hazards.stubborn")
    assert second["id"] != first["id"]
    shared.delete(f"/api/jobs/{second['id']}")
    assert until(shared, first)["state"] == until(shared, second)["state"] == "cancelled"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such signal")
def test_a_cancel_at_any_moment_leaves_progress_working():
    """An interruption can come in the middle of ``progress``. The next task must be able to report all the same."""

    class Interrupted(BaseException): ...

    def interrupt(*_):
        raise Interrupted

    main = threading.main_thread().ident
    before = signal.signal(signal.SIGINT, interrupt)
    try:
        for _ in range(25):
            connection = object.__new__(Connection)
            connection._current, connection._news = 1, queue.SimpleQueue()
            sent = []
            connection.send = sent.append
            killer = threading.Timer(0.001, signal.pthread_kill, (main, signal.SIGINT))
            with contextlib.suppress(Interrupted):
                killer.start()
                while True:
                    connection.progress(0.1)
            killer.join()
            threading.Thread(target=connection._report, daemon=True).start()
            connection.progress(0.5, "next task")
            deadline = time.monotonic() + 5
            while not any(message["text"] == "next task" for message in sent):
                assert time.monotonic() < deadline, "progress is not reported any more"
                time.sleep(0.001)
    finally:
        signal.signal(signal.SIGINT, before)


def test_what_a_plugin_leaves_behind_is_ended_with_its_process(shared):
    found = facts(shared, run(shared, "hazards.leaves-a-thread"))
    wait_until(lambda: not is_alive(found["pid"]))
    found = facts(shared, run(shared, "hazards.leaves-a-process"))
    wait_until(lambda: not is_alive(found["pid"]) and not is_alive(found["child"]))


def test_a_process_knows_its_own_number_and_gives_way(data, tmp_path):
    """What it leaves behind is found by the number. In a virtual environment of Windows, sys.executable starts another
    process, which would have another one."""

    async def story() -> tuple[Worker, bool]:
        workers = Workers([str(PLUGINS)])
        worker = await workers.take()
        task = {
            "task": "analysis",
            "name": "hazards.process",
            "params": {},
            "scope": EVERYTHING,
            "style": None,
        }
        task |= {"dataset": str(data / "small day"), "folder": str(tmp_path / "result"), "meta": {}}
        outcome = await worker.run(task, lambda fraction, text: None)
        reusable = worker.reusable
        workers.close()
        assert outcome.kind == "done", outcome
        return worker, reusable

    worker, reusable = asyncio.run(story())
    assert reusable
    found = json.loads((tmp_path / "result" / "result.json").read_bytes())["facts"]
    found = {fact["label"]: fact["value"] for fact in found}
    assert found["pid"] == worker.pid
    expected = subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else min(os.nice(0) + 10, 19)
    assert found["gives way"] == expected


ON_MACOS = """
import os, subprocess, sys, time
from visualizair_server import lifeline, worker
if hasattr(os, "waitid"):
    del os.waitid  # it came with Python 3.13
lifeline._pipe = int(sys.argv[1])
lifeline._watch()
assert not worker._has_children()
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
assert worker._has_children()
if sys.argv[2] == "stay":
    lifeline._stop_watching()
    lifeline._watch()
    lifeline._stop_watching()
print(os.getpid(), child.pid, flush=True)
time.sleep(60)
"""


@not_on_windows
@pytest.mark.parametrize("how", ["end", "stay"])
def test_how_a_process_ends_with_its_server_on_macos(how):
    """There a shell in the same group waits for the end of the server. It works on Linux, too."""
    theirs, ours = os.pipe()
    process = subprocess.Popen(
        [sys.executable, "-c", ON_MACOS, str(theirs), how],
        stdout=subprocess.PIPE,
        pass_fds=[theirs],
        start_new_session=True,
    )
    os.close(theirs)
    pids = list(map(int, process.stdout.readline().split()))
    try:
        assert len(pids) == 2 and all(map(is_alive, pids))
        time.sleep(0.3)
        assert all(map(is_alive, pids))
        os.close(ours)
        if how == "stay":
            time.sleep(0.5)
            assert all(map(is_alive, pids))
        else:
            wait_until(lambda: not any(map(is_alive, pids)), 2)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()


def test_what_was_printed_is_shown_in_the_terminal(own, capfd):
    with serve(own) as client:
        run(client, "simple.flights")
    error = capfd.readouterr().err
    assert "[plugins] printed while loading\n" in error and "[simple.flights] counting\n" in error


# --- Changes during the work ------------------------------------------------------------------------------------


def change(file: Path, old: str, new: str) -> None:
    text = file.read_text()
    assert old in text
    file.write_text(text.replace(old, new))


def test_a_mistake_that_is_taken_back_while_the_plugins_are_loaded(tmp_path):
    """The look at the files saw them without it, the process read them with it, and then they were as before."""
    plugin = tmp_path / "mine" / "plugin.py"
    plugin.parent.mkdir()
    good, broken = (
        'import visualizair as vz\nplugin = vz.Plugin(id="mine", api=1, title="Mine")',
        "vz.Plugin(",
    )
    plugin.write_text(good)
    loads = []

    class Processes:
        async def take(self):
            if not loads:
                plugin.write_text(broken)
            loads.append(tasks.load([str(tmp_path)], {}, lambda name, version: None))
            plugin.write_text(good)
            return SimpleNamespace(plugins=loads[-1])

        def give_back(self, worker): ...

        def renew(self): ...

    async def story():
        catalog = Catalog([str(tmp_path)], Processes(), lambda message: None)
        assert (await catalog.current())["problems"]
        await catalog.watch()
        assert not (await catalog.current())["problems"]
        await catalog.watch()
        assert len(loads) == 2

    try:
        asyncio.run(story())
    finally:
        plugins.load()  # the other tests know nothing of this folder


def test_a_plugin_that_is_changed_while_a_job_runs(own, tmp_path):
    hazards = tmp_path / "plugins" / "hazards" / "plugin.py"
    with serve(own) as client, client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        versions = {p["id"]: p["version"] for p in client.get("/api/plugins").json()["plugins"]}
        assert socket.receive_json() == {"type": "style"}  # the plugins bring settings
        job = start(client, "hazards.wait", {"text": str(tmp_path / "go")})
        until(client, job, "running")
        change(hazards, '"waited": "yes"', '"waited": "new"')
        while socket.receive_json()["type"] != "plugins":
            pass
        now = {p["id"]: p["version"] for p in client.get("/api/plugins").json()["plugins"]}
        assert now["simple"] == versions["simple"] and now["hazards"] != versions["hazards"]
        assert client.get(f"/api/jobs/{job['id']}").json()["state"] == "running"
        (tmp_path / "go").touch()
        old = until(client, job)
        assert facts(client, old)["waited"] == "yes"
        new = run(client, "hazards.wait", {"text": str(tmp_path / "go")})
        assert facts(client, new)["waited"] == "new" and new["result"] != old["result"]


def test_who_saves_a_plugin_and_runs_it_at_once_gets_the_new_one(own, tmp_path):
    hazards = tmp_path / "plugins" / "hazards" / "plugin.py"
    (tmp_path / "go").touch()
    with serve(own) as client:
        for now in ("first", "second"):
            change(
                hazards, '"waited": "yes"' if now == "first" else '"waited": "first"', f'"waited": "{now}"'
            )
            job = run(client, "hazards.wait", {"text": str(tmp_path / "go")})
            assert facts(client, job)["waited"] == now


FATAL = {"ends": "import os; os._exit(7)", "hangs": "import time; time.sleep(1000)"}


@pytest.mark.parametrize("how", FATAL)
def test_a_plugin_that_ends_or_hangs_the_process_only_harms_itself(own, tmp_path, monkeypatch, how):
    monkeypatch.setenv("VISUALIZAIR_LOAD_SECONDS", "3")
    folder = tmp_path / "plugins" / "culprit"  # before the others in the alphabet
    folder.mkdir()
    code = 'import visualizair as vz\nplugin = vz.Plugin(id="culprit", api=1, title="Culprit")\n'
    (folder / "plugin.py").write_text(code + FATAL[how])
    with serve(own) as client, client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        answer = client.get("/api/plugins").json()
        others = {"density", "airports", "simple", "hazards", "slow-reader", "events", "chart-office"}
        assert {plugin["id"] for plugin in answer["plugins"]} == others
        (problem,) = answer["problems"]
        assert problem["plugin"] == str(folder) and "left out until its files change" in problem["message"]
        assert {"ends": "exit code 7", "hangs": "took longer than 3"}[how] in problem["message"]
        assert run(client, "simple.flights")["state"] == "done"

        def next_plugins():
            while socket.receive_json()["type"] != "plugins":
                pass
            return client.get("/api/plugins").json()

        # A change of another plugin does not try the culprit again.
        change(tmp_path / "plugins" / "simple" / "plugin.py", "plugin = ", "\nplugin = ")
        began = time.monotonic()
        assert next_plugins()["problems"] == [problem] and time.monotonic() - began < 2.9
        (folder / "plugin.py").write_text(code)
        answer = next_plugins()
        assert "culprit" in [plugin["id"] for plugin in answer["plugins"]] and answer["problems"] == []


def test_a_plugin_that_breaks_and_is_repaired(own, tmp_path, capsys):
    simple = tmp_path / "plugins" / "simple" / "plugin.py"
    (tmp_path / "plugins" / "hazards" / "plugin.py").unlink()
    with serve(own) as client, client.websocket_connect(f"ws://{HOST}/api/events") as socket:

        def next_plugins():
            while socket.receive_json()["type"] != "plugins":
                pass
            return client.get("/api/plugins").json()

        assert "simple" in [p["id"] for p in client.get("/api/plugins").json()["plugins"]]
        change(simple, "plugin = ", "plugin == ")
        answer = next_plugins()
        assert "simple" not in [p["id"] for p in answer["plugins"]]
        (problem,) = answer["problems"]
        assert (problem["file"], problem["line"]) == (str(simple), 6) and "NameError" in problem["message"]
        printed = capsys.readouterr().err
        assert "a plugin cannot be used" in printed and f"{simple}, line 6: NameError" in printed
        # The process does not even start any more.
        change(simple, "plugin == ", "import os; print('bye'); os._exit(7)\nplugin = ")
        (problem,) = next_plugins()["problems"]
        assert "exit code 7" in problem["message"] and "bye" in problem["detail"]
        refused = client.post(
            "/api/analyses/simple/flights", json={"dataset": DS, "params": {}, "scope": EVERYTHING}
        )
        assert refused.status_code == 404
        change(simple, "import os; print('bye'); os._exit(7)\n", "")
        assert next_plugins()["problems"] == []
        assert run(client, "simple.flights")["state"] == "done"


def test_a_plugin_that_hangs_while_it_is_loaded_can_be_repaired(own, tmp_path):
    simple = tmp_path / "plugins" / "simple" / "plugin.py"
    change(simple, "plugin = ", "import time; time.sleep(1000)\nplugin = ")
    with serve(own) as client, client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        answers = []
        asking = threading.Thread(target=lambda: answers.append(client.get("/api/plugins").json()))
        asking.start()
        time.sleep(1.5)
        assert not answers
        change(simple, "time.sleep(1000)", "")
        while socket.receive_json()["type"] != "plugins":
            pass
        asking.join(10)
        assert run(client, "simple.flights")["state"] == "done"


def test_a_dataset_that_is_replaced_while_a_job_runs(own, data, tmp_path):
    with serve(own) as client:
        job = start(client, "hazards.wait", {"text": str(tmp_path / "go")})
        until(client, job, "running")
        version = client.get(f"/api/datasets/{DS}").json()["version"]
        (data / "small day" / "manifest.json").touch()
        (tmp_path / "go").touch()
        ended = until(client, job)
        assert ended["state"] == "failed" and "replaced" in ended["error"]["message"]
        wait_until(lambda: client.get(f"/api/datasets/{DS}").json()["version"] != version)
        assert run(client, "hazards.wait", {"text": str(tmp_path / "go")})["state"] == "done"
    assert len([f for f in (tmp_path / "results").iterdir() if not f.name.startswith(".")]) == 1


@not_on_windows
def test_a_folder_for_results_that_cannot_be_written(own, tmp_path):
    (tmp_path / "results").mkdir(mode=0o500)
    with serve(own) as client:
        job = run(client, "simple.flights")
        message = f"Reading or writing a file failed: Permission denied: {tmp_path / 'results'}"
        assert job["state"] == "failed" and job["error"]["message"].startswith(message)


def test_a_damaged_result_is_calculated_again(own, tmp_path):
    with serve(own) as client:
        first = run(client, "simple.flights")
        file = next((tmp_path / "results" / first["result"]).glob("*.arrow"))
        content = file.read_bytes()
        file.write_bytes(content[:200] + bytes(50) + content[250:])
        second = run(client, "simple.flights")
        assert second["result"] == first["result"] and file.read_bytes() == content


def test_the_style_of_the_user_reaches_the_analysis(own, tmp_path):
    with serve(own) as client:
        first = run(client, "simple.flights")
        assert client.get("/api/style").json()["light"]["plugins"]["simple"]["bubble"] == "#a04300"
        own.style.write_text('version = 1\n[plugins.simple]\nbubble = "blue"\n')
        second = run(client, "simple.flights")
        assert facts(client, first)["Colour"] != facts(client, second)["Colour"]


# --- Processes --------------------------------------------------------------------------------------------------


def test_without_a_working_python_there_is_a_reason(own, monkeypatch):
    monkeypatch.setattr(sys, "executable", "/nothing/python")
    monkeypatch.setattr(sys, "_base_executable", "/nothing/python")
    with serve(own) as client:
        (problem,) = client.get("/api/plugins").json()["problems"]
        assert "No process for plugins can be started" in problem["message"]
        assert client.get("/api/datasets").status_code == 200


def test_files_where_the_user_works_replace_no_modules(own, monkeypatch, tmp_path):
    (tmp_path / "json.py").write_text("raise SystemExit('the wrong json')")
    monkeypatch.chdir(tmp_path)
    with serve(own) as client:
        assert process(client)["cwd"] == str(tmp_path)


def test_all_processes_end_with_the_server(own):
    with serve(own) as client:
        pid = process(client)["pid"]
        job = start(client, "hazards.waits-with-a-process")
        wait_until(lambda: client.get(f"/api/jobs/{job['id']}").json()["progress"] == 0.25)
        pids = [pid, *map(int, client.get(f"/api/jobs/{job['id']}").json()["text"].split())]
        assert all(map(is_alive, pids))
    wait_until(lambda: not any(map(is_alive, pids)), 2)


@not_on_windows
def test_ctrl_c_ends_analyses_at_once(data):
    """The real command, with one analysis that does not listen and one that waits for its turn."""
    process, printed = start_command(data, "--plugins", PLUGINS)
    address, token = re.search(r"Open (\S+)/\?token=(\S+)", printed).groups()
    with httpx.Client(base_url=address, headers={"authorization": f"Bearer {token}"}) as client:
        jobs = [start(client, "hazards.stubborn", altitudeMin=i) for i in range(3)]
        until(client, jobs[1], "running")
    children = subprocess.run(["pgrep", "-P", str(process.pid)], capture_output=True, text=True)
    pids = list(map(int, children.stdout.split()))
    assert len(pids) == 2
    began = time.monotonic()
    assert "never" not in stop_command(process)  # "Task was destroyed", "coroutine was never awaited"
    assert time.monotonic() - began < 2
    assert not any(map(is_alive, pids))


@not_on_windows
def test_a_process_that_vanishes_while_nobody_uses_it(shared):
    before = process(shared)["pid"]
    os.kill(before, signal.SIGKILL)
    wait_until(lambda: not is_alive(before))
    time.sleep(0.1)
    assert process(shared)["pid"] != before


def test_a_large_dataset_has_many_flights(shared):
    """One bit per flight: 1.5 MB for nine million. More than other requests may send, but not without limit."""
    for size, status in ((1_500_000, 200), (4_000_000, 413)):
        scope = EVERYTHING | {"flightBits": base64.b64encode(bytes(size)).decode()}
        body = {"dataset": DS, "params": {}, "scope": scope}
        answer = shared.post("/api/analyses/simple/flights", json=body)
        assert answer.status_code == status
        if status == 200:
            assert "another version" in until(shared, answer.json())["error"]["message"]


@pytest.mark.parametrize("name", ["waits-with-a-process", "busy", "stubborn", "regular-expression"])
def test_no_process_survives_a_killed_server(own, tmp_path, name):
    code = f"""
import os, sys; sys.path.insert(0, {str(Path(__file__).parent)!r})
from pathlib import Path
from test_analyses import *
settings = Settings(library=Library([{str(tmp_path / "data")!r}]), token="a-token-for-the-tests",
    plugins=(Path({str(tmp_path / "plugins")!r}),), results=Results(Path({str(tmp_path / "results")!r})))
with serve(settings) as client:
    pid = process(client)["pid"]
    job = start(client, "hazards.{name}")
    wait_until(lambda: client.get(f"/api/jobs/{{job['id']}}").json()["progress"] == 0.25)
    time.sleep(0.5)
    text = client.get(f"/api/jobs/{{job['id']}}").json()["text"]
    print(pid, *(text.split() if "process" in {name!r} else []), flush=True)
    os.kill(os.getpid(), {int(KILL)})
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == KILLED, done.stderr
    pids = list(map(int, done.stdout.split()))
    assert len(pids) == (3 if "process" in name else 1)
    wait_until(lambda: not any(map(is_alive, pids)), 2)


def test_two_servers_share_the_results(own, tmp_path):
    with serve(own) as one, serve(own) as two:
        go = {"text": str(tmp_path / "go")}
        jobs = [(client, start(client, "hazards.wait", go)) for client in (one, two)]
        for client, job in jobs:
            until(client, job, "running")
        (tmp_path / "go").touch()
        ended = [until(client, job) for client, job in jobs]
        assert [job["state"] for job in ended] == ["done", "done"]
        assert ended[0]["result"] == ended[1]["result"]
        first = run(one, "simple.flights")
        assert start(two, "simple.flights")["result"] == first["result"]
    assert not [file for file in (tmp_path / "results").iterdir() if file.name.startswith(".")]


def test_the_map_does_not_wait_for_analyses(shared):
    """Both places are taken by loops that need all the time they get."""
    address = f"/api/datasets/{DS}/tracks/2026-05-01/raw/10.arrow"
    shared.get(address)
    jobs = [start(shared, "hazards.busy"), start(shared, "hazards.stubborn")]
    for job in jobs:
        until(shared, job, "running")
    began = time.monotonic()
    for _ in range(10):
        assert shared.get(address).status_code == 200
    assert time.monotonic() - began < 2
    for job in jobs:
        shared.delete(f"/api/jobs/{job['id']}")
    for job in jobs:
        until(shared, job)


def test_a_notebook_shows_a_result_in_the_page(own, data, tmp_path, monkeypatch):
    """With the real server, because the notebook has to find it by its file."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv(
        "XDG_CACHE_HOME", str(tmp_path / "cache")
    )  # other tests leave results in the shared one
    loaded = plugins.load([PLUGINS / "simple"])
    result = plugins.execute(loaded.analysis("simple.flights"), vz.open(data / "small day"))
    with pytest.raises(plugins.PluginError, match="No visualizair server is running"):
        result.show()
    process, printed = start_command(data)
    try:
        port, token = re.search(r":(\d+)/\?token=(\S+)", printed).groups()
        file = tmp_path / "share" / "visualizair" / "servers" / f"{port}.json"
        wait_until(file.exists)
        if os.name == "posix":
            assert file.stat().st_mode & 0o777 == 0o600
        told = json.loads(file.read_text())
        # In a virtual environment of Windows, python.exe only starts the real Python, which has another number.
        assert told["pid"] == process.pid or (os.name == "nt" and is_alive(told["pid"]))
        assert told == {"address": f"http://127.0.0.1:{port}", "token": token, "pid": told["pid"]}
        result.show()
        (id,) = [folder.name for folder in plugins.results_folder().iterdir()]
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/results/{id}", headers={"authorization": f"Bearer {token}"}
        )
        with urllib.request.urlopen(request, timeout=10) as answer:
            info = json.load(answer)
        assert info["dataset"] == DS and len(info["datasetVersion"]) == 16
        shutil.copytree(data / "small day", tmp_path / "other")
        with pytest.raises(plugins.PluginError, match="does not show the dataset"):
            plugins.execute(loaded.analysis("simple.flights"), vz.open(tmp_path / "other")).show()
    finally:
        stop_command(process)
    assert not file.exists()
