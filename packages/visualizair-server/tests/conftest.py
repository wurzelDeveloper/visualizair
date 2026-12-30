"""A small dataset, imported once from a generated file, and a server in front of a copy of it."""

from __future__ import annotations

import csv
import datetime as dt
import shlex
import shutil
import signal
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import visualizair as vz
from starlette.testclient import TestClient

from visualizair_server.app import Settings, create_app
from visualizair_server.imports import Imports
from visualizair_server.last import Last
from visualizair_server.library import Library
from visualizair_server.results import Results
from visualizair_server.sessions import Sessions

T0 = dt.datetime(2026, 5, 1, 10, tzinfo=dt.UTC)
TOKEN = "a-token-for-the-tests"
HOST = "127.0.0.1:8765"
BEARER = {"authorization": f"Bearer {TOKEN}"}
#: Files that every computer has, and nobody may choose. The folder above them, and the top.
TOP = Path(Path(sys.executable).anchor)
OUTSIDE = str(TOP / ("Windows" if sys.platform == "win32" else "etc"))
SYSTEM_FILE = str(Path(OUTSIDE) / ("win.ini" if sys.platform == "win32" else "passwd"))
#: How a process ends that is killed, and its exit code.
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)
KILLED = KILL if sys.platform == "win32" else -KILL
not_on_windows = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such signals and rights")


def words(command: str) -> list[str]:
    """A command from a message as the terminal of this system takes it apart."""
    if sys.platform != "win32":
        return shlex.split(command)
    return [word.strip('"') for word in shlex.split(command, posix=False)]


@pytest.fixture(scope="session", autouse=True)
def home(tmp_path_factory) -> Iterator[Path]:
    """The tests see no plugins, style or results of the user, and leave none."""
    with pytest.MonkeyPatch.context() as patch:
        folder = tmp_path_factory.mktemp("home")
        for name in ("CONFIG", "DATA", "CACHE"):
            patch.setenv(f"XDG_{name}_HOME", str(folder / name.lower()))
        yield folder


def write_csv(file: Path, flights: int = 4) -> Path:
    """Aircraft that fly north from 53 N, one after the other at 10, 10.1, ... E, ten minutes each."""
    with file.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["time", "icao24", "lat", "lon", "baroaltitude", "velocity", "callsign", "rules"])
        for i in range(flights):
            for second in range(0, 600, 5):
                time = (T0 + dt.timedelta(minutes=40 * i, seconds=second)).timestamp()
                row = [int(time), f"3c000{i}", 53 + second * 100 / 111_195, 10 + i / 10, 1000 + i * 500, 100]
                writer.writerow([*row, f"TEST{i}", "VFR" if i % 2 else "IFR"])
    return file


@pytest.fixture(scope="session")
def imported(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("imported")
    vz.import_tracks(
        write_csv(folder / "tracks.csv"),
        folder / "small day",
        units={"altitude": "m", "groundspeed": "m/s"},
        source_name="Generated",
        licence="CC0-1.0",
    )
    return folder / "small day"


@pytest.fixture
def data(imported, tmp_path) -> Path:
    """A folder with one dataset, which a test may change."""
    folder = tmp_path / "data"
    shutil.copytree(imported, folder / "small day")
    return folder


@pytest.fixture
def settings(data, tmp_path) -> Iterator[Settings]:
    settings = Settings(
        library=Library([data]),
        token=TOKEN,
        style=tmp_path / "style.toml",
        sessions=Sessions(tmp_path / "views"),
        last=Last(tmp_path / "last"),
        results=Results(tmp_path / "results"),
        imports=Imports.allowed(data, [data], True, [tmp_path]),
    )
    yield settings
    for entry in settings.library.entries():  # else its threads wait for the garbage collection
        entry.__dict__.pop("dataset", None)


@pytest.fixture
def client(settings):
    """A program that knows the token. ``raise_server_exceptions`` is off, so that errors are seen as a page sees them."""
    app = create_app(settings)
    with TestClient(app, base_url=f"http://{HOST}", headers=BEARER, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def stranger(client):
    """The same server for someone without a token."""
    return TestClient(client.app, base_url=f"http://{HOST}", raise_server_exceptions=False)
