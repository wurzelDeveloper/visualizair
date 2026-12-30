import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from visualizair import cli, patient
from visualizair.sources.base import ReaderError

from visualizair_server import announce, command
from visualizair_server.library import Library


def start(*arguments, **variables) -> tuple[subprocess.Popen, str]:
    """Run the real command until it has printed its address."""
    process = subprocess.Popen(
        [sys.executable, "-m", "visualizair.cli", "serve", "--no-open", *map(str, arguments)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, **variables},
        # A group of its own, so that Ctrl+Break reaches only this one.
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
    )
    lines = []
    for line in process.stdout:
        lines.append(line)
        if line.startswith("Open "):
            break
    else:
        pytest.fail(process.stderr.read())
    return process, "".join(lines)


def stop(process: subprocess.Popen) -> str:
    # On Windows no program can press Ctrl+C for another one alone.
    process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
    _, errors = process.communicate(timeout=10)
    assert process.returncode == 0
    assert "Traceback" not in errors
    return errors


def test_the_real_command(data):
    process, printed = start(data)
    try:
        assert "Datasets: small-day-342b42" in printed
        address, token = re.search(r"Open (http://127\.0\.0\.1:\d+)/\?token=(\S{32})\n", printed).groups()
        request = urllib.request.Request(
            f"{address}/api/datasets", headers={"Authorization": f"Bearer {token}"}
        )
        with urllib.request.urlopen(request, timeout=10) as answer:
            assert json.load(answer)[0]["id"] == "small-day-342b42"
            assert "server" not in answer.headers
        with pytest.raises(urllib.error.HTTPError, match="401"):
            urllib.request.urlopen(f"{address}/api/datasets", timeout=10)
    finally:
        errors = stop(process)
    assert errors.strip() == "Stopped."  # above all no log with the token
    assert token not in errors


def test_ctrl_c_is_the_usual_end_at_any_moment(data, monkeypatch, capsys):
    def interrupted(*_):
        raise KeyboardInterrupt

    for moment in ("_print_start", "create_app"):
        with monkeypatch.context() as patch:
            patch.setattr(command, moment, interrupted)
            assert cli.main(["serve", str(data), "--no-open"]) == 0
            assert capsys.readouterr().err.strip() == "Stopped."


def test_every_start_has_another_token_unless_one_is_set(data):
    tokens = set()
    for _ in range(2):
        process, printed = start(data)
        tokens.add(re.search(r"token=(\S+)", printed)[1])
        stop(process)
    assert len(tokens) == 2
    process, printed = start(data, VISUALIZAIR_TOKEN="development-token")
    stop(process)
    assert "token=development-token\n" in printed


def test_a_server_that_cannot_be_announced_leaves_no_token(tmp_path, monkeypatch):
    monkeypatch.setattr(announce, "servers_folder", lambda: tmp_path)
    monkeypatch.setattr(patient, "PATIENCE_S", 0.1)
    (tmp_path / "8765.json" / "x").mkdir(parents=True)  # no file can take its place
    with announce.announced("http://127.0.0.1:8765", "secret", 8765):
        assert [path.name for path in tmp_path.iterdir()] == ["8765.json"]


def test_a_taken_port(data, capsys):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        assert cli.main(["serve", str(data), "--no-open", "--port", str(port)]) == 2
        assert f"Port {port} is in use" in capsys.readouterr().err


def test_without_a_wish_the_next_free_port_is_taken(monkeypatch):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        monkeypatch.setattr(command, "PORT", taken)
        with command._listen("127.0.0.1", None) as listener:
            assert taken < listener.getsockname()[1] < taken + command.MORE_PORTS
        monkeypatch.setattr(command, "MORE_PORTS", 1)
        with pytest.raises(ReaderError, match="in use"):
            command._listen("127.0.0.1", None)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["{data}/nothing"], "is not a folder"),
        (["{data}", "--basemap", "{data}/none.json"], "cannot be used as a map style"),
        (["{data}", "--basemap", "{data}/small day/manifest.json"], "not a MapLibre style"),
        (["{data}", "--allow-host", "a.org"], "together with --basemap"),
        (["{data}", "--host", "256.0.0.1"], "Cannot listen"),
        (["{data}", "--plugins", "{data}/none"], "--plugins: {data}/none is not a folder"),
        (["{data}", "--import-from", "{data}/none"], "--import-from: {data}/none is not a folder"),
    ],
)
def test_mistakes_are_explained(data, capsys, arguments, message):
    assert cli.main(["serve", "--no-open", *(argument.format(data=data) for argument in arguments)]) == 2
    error = capsys.readouterr().err
    message = message.replace("{data}/", f"{{data}}{os.sep}")
    assert message.format(data=data) in error and "Traceback" not in error


@pytest.mark.parametrize(
    "arguments", [["--port", "0"], ["--port", "x"], ["--allow-host", "a.org; script-src *"], ["--nothing"]]
)
def test_wrong_flags_are_refused(data, capsys, arguments):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["serve", str(data), *arguments])
    assert stopped.value.code == 2
    assert "error" in capsys.readouterr().err


@pytest.mark.parametrize("token", ["short", "has a space in the middle", "semi;colon-semi;colon"])
def test_weak_tokens_are_refused(data, monkeypatch, capsys, token):
    monkeypatch.setenv(command.TOKEN_VARIABLE, token)
    assert cli.main(["serve", str(data), "--no-open"]) == 2
    assert command.TOKEN_VARIABLE in capsys.readouterr().err


def test_an_own_map_names_the_hosts_it_needs(tmp_path, capsys):
    file = tmp_path / "style.json"
    sources = {"a": {"tiles": ["https://t1.tiles.org/{z}/{x}/{y}.pbf"]}, "b": {"url": "https://b.org/t.json"}}
    file.write_text(json.dumps({"version": 8, "layers": [], "sources": sources}))
    assert command._basemap(str(file), ["*.tiles.org"]) == (file, ("*.tiles.org",))
    error = capsys.readouterr().err
    assert "--allow-host b.org" in error and "t1.tiles.org" not in error
    assert command._basemap("https://maps.org/a/style.json?key=1", ["c.org"]) == (
        *("https://maps.org/a/style.json?key=1", ("https://maps.org", "c.org")),
    )


def test_the_engine_tells_what_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(cli, "entry_points", lambda group: [])
    assert cli.main(["serve", "folder", "--port", "8765"]) == 2
    assert "pip install ./packages/visualizair-server" in capsys.readouterr().err


def test_other_commands_do_not_load_the_server(data):
    code = f"""
import sys
from visualizair import cli
cli.main(["info", {str(data / "small day")!r}])
assert not [name for name in sys.modules if name.startswith(("visualizair_server", "fastapi", "uvicorn"))]
"""
    subprocess.run([sys.executable, "-c", code], check=True, stdout=subprocess.DEVNULL)


def test_the_help_lists_the_command(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert re.search(r"serve +show datasets in the browser\n", capsys.readouterr().out)
    parser = argparse.ArgumentParser()
    command.serve(parser)
    assert parser.parse_args([]).paths == [] and not parser.parse_args([]).fresh


# --- Library ----------------------------------------------------------------------------------------------------


def test_datasets_get_names_that_are_safe_and_different(data):
    original = data / "small day"
    for name in ("small-day", "Köln 1", "日本", "中国", ".hidden"):
        (data / name).symlink_to(original)
    (data / "no dataset").mkdir()
    (data / "damaged").mkdir()
    (data / "damaged" / "manifest.json").write_text("{")
    library = Library([data])
    ids = {entry.path.name: entry.id for entry in library.entries()}
    assert ids["small-day"] == "small-day" and ids["small day"] == "small-day-342b42"
    assert len(set(ids.values())) == 5
    assert all(re.fullmatch("(small-day|K-ln-1|dataset)(-[0-9a-f]{6})?", id) for id in ids.values())


def test_a_name_in_addresses_stays_with_its_dataset(data):
    (data / "small day").rename(data / "日本")
    library = Library([data])
    (entry,) = library.entries()
    shutil.copytree(data / "日本", data / "中国")  # sorts first and leaves the same letters: none
    library.refresh()
    assert library.get(entry.id).path == data / "日本" and len(library.entries()) == 2
    # Also after a restart, where nothing is known about who came first.
    assert Library([data]).get(entry.id).path == data / "日本"


def test_folders_of_the_same_name_in_two_places(data, tmp_path):
    (data / "small day").rename(data / "day")
    shutil.copytree(data, tmp_path / "other")
    library = Library([data, tmp_path / "other"])
    assert len(library.entries()) == 2 and library.get("day").path == data / "day"


DAMAGES = {
    "cut flight table": lambda folder: truncate(folder / "flights.parquet", 1000),
    "empty flight table": lambda folder: truncate(folder / "flights.parquet", 0),
    "cut points": lambda folder: truncate(folder / "points" / "day=2026-05-01" / "raw.parquet", 1000),
    "no points": lambda folder: shutil.rmtree(folder / "points"),
    "no time range": lambda folder: edit(folder, lambda manifest: manifest.pop("time_range")),
    "counts are a list": lambda folder: edit(folder, lambda manifest: manifest.update(counts=[])),
    "wrong bytes": lambda folder: (folder / "flights.parquet").write_bytes(
        bytes((folder / "flights.parquet").stat().st_size)
    ),
    "cut manifest": lambda folder: truncate(folder / "manifest.json", 100),
    "empty manifest": lambda folder: truncate(folder / "manifest.json", 0),
    "nested manifest": lambda folder: (folder / "manifest.json").write_text("[" * 100_000),
}


def truncate(file, size):
    file.write_bytes(file.read_bytes()[:size])


def edit(folder, change):
    manifest = json.loads((folder / "manifest.json").read_text())
    change(manifest)
    (folder / "manifest.json").write_text(json.dumps(manifest))


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_dataset_is_reported_and_harms_no_other(data, damage):
    shutil.copytree(data / "small day", data / "another")
    library = Library([data])
    DAMAGES[damage](data / "another")
    (data / "another" / "manifest.json").touch()
    for each in (library, Library([data])):
        each.refresh()
        assert [entry.summary.title for entry in each.entries()] == ["small day"]
        assert len(each.problems) == 1 and "another cannot be shown: " in each.problems[0]


def test_a_dataset_appears_when_its_last_file_has_arrived(data):
    """rsync and file managers copy the manifest before the points."""
    library = Library([data])
    complete = data.parent / "complete"
    shutil.copytree(data / "small day", complete)
    shutil.copytree(complete, data / "another", ignore=lambda *_: ["points"])
    assert not library.refresh() and "being copied" in library.problems[0]
    shutil.copytree(complete / "points", data / "another" / "points")
    assert library.refresh() and library.get("another") and not library.problems


@pytest.mark.skipif(sys.platform != "linux", reason="elsewhere names are always Unicode")
def test_a_folder_name_that_is_not_text(data):
    shutil.copytree(data / "small day", data / os.fsdecode(b"\xff\xfe"))
    library = Library([data])
    assert library.get("small-day-342b42")
    json.dumps([entry.summary.model_dump() for entry in library.entries()]).encode()


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="root may read everything")
def test_a_folder_without_permission_is_named(data, capsys):
    data.chmod(0)
    try:
        library = Library([data])
        assert "cannot be read: Permission denied" in library.problems[0]
        command._print_start(library, "", "127.0.0.1")
        assert "no dataset here yet" not in capsys.readouterr().out
    finally:
        data.chmod(0o755)


def test_a_dataset_can_be_given_directly_and_twice(data):
    folder = data / "small day"
    assert [entry.id for entry in Library([folder, data]).entries()] == ["small-day-342b42"]


def test_a_dataset_of_a_newer_version_does_not_stop_the_others(data):
    shutil.copytree(data / "small day", data / "new")
    manifest = data / "new" / "manifest.json"
    manifest.write_text(manifest.read_text().replace('"format_version": 1', '"format_version": 99'))
    library = Library([data])
    assert [entry.id for entry in library.entries()] == ["small-day-342b42"]
    assert "newer version" in library.problems[0]


def test_refresh_keeps_what_has_not_changed(data):
    library = Library([data])
    entry = library.get("small-day-342b42")
    assert not library.refresh()
    shutil.copytree(data / "small day", data / "another")
    assert library.refresh()
    assert library.get("small-day-342b42") is entry and library.get("another")
    time.sleep(0.01)
    (data / "small day" / "manifest.json").touch()
    assert library.refresh()
    assert library.get("small-day-342b42").version != entry.version
    shutil.rmtree(data)
    assert library.refresh() and library.entries() == []
