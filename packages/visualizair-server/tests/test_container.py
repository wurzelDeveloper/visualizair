"""What differs in a container. The image itself is checked in ``docker/``."""

import platform
from dataclasses import replace
from importlib.metadata import EntryPoint

import pytest
from conftest import HOST, OUTSIDE, TOKEN
from conftest import words as split_words
from starlette.testclient import TestClient
from test_command import start, stop

from visualizair_server import container
from visualizair_server.app import create_app
from visualizair_server.imports import Imports, Refused
from visualizair_server.library import Library


@pytest.fixture
def inside(monkeypatch):
    monkeypatch.setenv(container.VARIABLE, "1")


@pytest.fixture(params=[True, False], ids=["with testdata", "without"])
def has_example(request, monkeypatch) -> bool:
    entries = [EntryPoint("testdata", "somewhere:testdata", "visualizair.commands")] if request.param else []
    monkeypatch.setattr(container, "entry_points", lambda **_: entries)
    return request.param


def question(settings, folder) -> dict:
    """What the page is told about importing."""
    app = create_app(
        replace(settings, library=Library([folder]), imports=Imports.allowed(folder, [folder], True))
    )
    client = TestClient(app, base_url=f"http://{HOST}", headers={"authorization": f"Bearer {TOKEN}"})
    return client.get("/api/config").json()["imports"]


def test_the_page_learns_how_to_get_an_example(settings, tmp_path, has_example):
    folder = tmp_path / "with space; rm"
    folder.mkdir()
    told = question(settings, folder)
    assert told["container"] is False
    if not has_example:
        assert told["example"] is None
        return
    words = split_words(told["example"])  # copied into a terminal, the folder has to stay one word
    assert words == ["visualizair", "testdata", "example", "--out", str(folder / "example-day")]


def test_in_a_container_the_command_goes_into_it(settings, tmp_path, monkeypatch, inside):
    entry = EntryPoint("testdata", "somewhere:testdata", "visualizair.commands")
    monkeypatch.setattr(container, "entry_points", lambda **_: [entry])
    told = question(settings, tmp_path)
    assert told["container"] is True
    assert told["example"].startswith(f"docker exec {platform.node()} visualizair testdata example --out ")


def test_a_forbidden_folder_names_the_way_that_exists(tmp_path, monkeypatch):
    here = Imports.allowed(tmp_path, [tmp_path], False, [tmp_path])
    with pytest.raises(Refused, match="--import-from"):
        here.listing(OUTSIDE)
    monkeypatch.setenv(container.VARIABLE, "1")
    with pytest.raises(Refused, match="Mount the folder with your files at /import"):
        here.listing(OUTSIDE)


def test_the_terminal_warns_of_other_computers_only_outside(tmp_path):
    for variables, warned in (({}, True), ({container.VARIABLE: "1"}, False)):
        process, printed = start(tmp_path, "--host", "0.0.0.0", **variables)
        assert "There is no dataset here yet." in printed
        assert ("other computers can reach this server" in stop(process)) is warned


def test_two_containers_with_the_same_port_inside_keep_their_cookies(settings):
    """Outside they have different ports, and a browser sends the cookies of both to each."""
    client = TestClient(create_app(settings), base_url="http://localhost:9001", follow_redirects=False)
    welcome = client.get(f"/?token={TOKEN}")
    assert welcome.headers["set-cookie"].startswith(f"visualizair-9001={TOKEN};")
    client.cookies.clear()
    cookies = f"visualizair-9002=of-the-other-one; visualizair-9001={TOKEN}"
    assert client.get("/api/datasets", headers={"cookie": cookies}).status_code == 200
    assert client.get("/api/datasets", headers={"cookie": f"visualizair-9002={TOKEN}"}).status_code == 401
