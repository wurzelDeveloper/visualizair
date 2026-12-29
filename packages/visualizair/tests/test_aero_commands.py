"""``visualizair aero`` as somebody types it."""

import pytest
from aero_files import airspace, limit, write

from visualizair.cli import main


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch):
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    # No command here may reach the internet.
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", "http://127.0.0.1:1")


def test_add_list_issues_remove(tmp_path, capsys):
    file = write(
        tmp_path, "x.geojson", airspace(), airspace("a2", upperLimit=limit(-5)), airspace("a3", rings=[[]])
    )
    assert main(["aero", "add", str(file), "--title", "Mine", "--effective-from", "2026-12-24"]) == 0
    said = capsys.readouterr().out
    assert "files/Mine/2026-12-24: Mine, 2 airspaces" in said and "TEST A3" in said
    assert main(["aero", "list"]) == 0
    said = capsys.readouterr().out
    assert "not for commercial use" in said and "in force from 2026-12-24" in said
    assert "visualizair aero issues files/Mine/2026-12-24" in said
    assert main(["aero", "issues", "files/Mine/2026-12-24"]) == 0
    assert "left out" in capsys.readouterr().out
    assert main(["aero", "remove", "files/Mine/2026-12-24"]) == 0
    assert main(["aero", "list"]) == 0
    assert "no aeronautical data yet" in capsys.readouterr().out


def test_a_set_is_replaced(tmp_path, capsys):
    line = {"type": "LineString", "coordinates": [[9, 53], [9, 54]]}
    file = write(tmp_path, "x.geojson", {"type": "Feature", "properties": {}, "geometry": line})
    day = ("--effective-from", "2026-12-24")
    assert main(["aero", "add", str(file), "--title", "Routes", *day]) == 0
    assert "1 procedures" in capsys.readouterr().out
    assert main(["aero", "add", str(file), "--replace", "files/Routes/2026-12-24"]) == 0
    capsys.readouterr()
    assert main(["aero", "list"]) == 0
    said = capsys.readouterr().out
    assert "files/Routes/" in said and "2026-12-24" not in said
    assert main(["aero", "add", str(file), "--replace", "files/Routes/2026-12-24"]) == 2
    assert "no aeronautical data files/Routes/2026-12-24" in capsys.readouterr().err


def test_options_of_a_reader(tmp_path, capsys):
    shape = {"type": "Polygon", "coordinates": [[[9, 53], [10, 53], [10, 54], [9, 53]]]}
    file = write(
        tmp_path, "x.geojson", {"type": "Feature", "properties": {"lower": 1, "upper": 2}, "geometry": shape}
    )
    assert main(["aero", "inspect", str(file)]) == 0
    assert "--set unit=ft" in capsys.readouterr().out
    assert main(["aero", "add", str(file)]) == 2
    assert "confirm first" in capsys.readouterr().err
    assert main(["aero", "add", str(file), "--set", "unit=FL", "--set", "reference=STD"]) == 0


PLUGIN = """
import visualizair as vz

plugin = vz.Plugin(id="{id}", api=1)


@plugin.aero_source
class Source:
    id, title, note = "{id}", "Own office", ""
    licence, url, hosts = vz.aero.Licence("CC0-1.0"), "https://example.org", ("example.org",)

    def countries(self):
        return ["DE"]

    def fetch(self, ctx, country):
        return []


@plugin.aero_reader
class Reader:
    id, title, Options = "{id}", "Own format", vz.aero.NoOptions

    def detect(self, probe):
        if all(document.name.endswith(".own") for document in probe.documents):
            return vz.aero.Match(0.9, "Own format")

    def read(self, documents, options):
        import shapely

        low, high = vz.aero.Limit(0, "FT", "SFC"), vz.aero.Limit(100, "FL", "STD")
        volume = vz.aero.Volume(shapely.box(9, 53, 10, 54), low, high)
        yield vz.aero.Airspace("a", "OWN", "tma", "x", [volume])
"""


def test_a_plugin_that_is_named(tmp_path, capsys):
    """Without having to install it first: this is how somebody tries an own reader."""
    folder = tmp_path / "own-office"
    folder.mkdir()
    (folder / "plugin.py").write_text(PLUGIN.replace("{id}", "own-office"))
    (tmp_path / "x.own").write_text("x")
    own = ["--plugins", str(folder)]
    assert main(["aero", "add", str(tmp_path / "x.own")]) == 2
    assert main(["aero", "inspect", str(tmp_path / "x.own"), *own]) == 0
    assert "Own format" in capsys.readouterr().out
    assert main(["aero", "add", str(tmp_path / "x.own"), *own]) == 0
    assert "1 airspaces" in capsys.readouterr().out
    assert main(["aero", "countries", "--source", "own-office", *own]) == 0
    assert "Own office" in capsys.readouterr().out
    assert main(["aero", "fetch", "DE", "--source", "own-office", *own]) == 1
    assert "Own office has no data for Germany" in capsys.readouterr().err


def test_a_damaged_set_is_listed_and_removed(tmp_path, capsys):
    assert main(["aero", "add", str(write(tmp_path, "x.geojson", airspace())), "--title", "Mine"]) == 0
    (file,) = (tmp_path / "XDG_DATA_HOME").rglob("set.json")
    file.write_text("{")
    id = "/".join(file.parent.parts[-3:])
    capsys.readouterr()
    assert main(["aero", "list"]) == 0
    assert f"{id} cannot be used: set.json is damaged." in capsys.readouterr().out
    assert main(["aero", "remove", id]) == 0
    assert not file.exists()


def test_mistakes_are_explained(tmp_path, capsys):
    assert main(["aero", "issues", "files/No/2026-12-24"]) == 2
    assert "Error: " in capsys.readouterr().err
    assert main(["aero", "add", str(tmp_path / "gone.xml")]) == 2
    assert "gone.xml does not exist" in capsys.readouterr().err
    assert main(["aero", "fetch", "XX", "DE"]) == 1
    said = capsys.readouterr().err
    assert "Error: XX" in said and "Error: DE" in said
    assert main(["aero", "countries", "--source", "nobody"]) == 2


def test_the_licence_is_said_before_a_download(capsys):
    main(["aero", "fetch", "DE"])
    assert "CC BY-NC 4.0: not for commercial use" in capsys.readouterr().out
    assert main(["aero", "countries"]) == 0
    assert "DE  Germany" in capsys.readouterr().out


def test_wildcards_that_the_terminal_leaves_to_the_program(tmp_path, capsys):
    for name in ("one", "two"):
        write(tmp_path / "in", f"{name}.geojson", airspace(id=name))
    pattern = str(tmp_path / "in" / "*.geojson")
    assert main(["aero", "inspect", pattern]) == 0
    assert main(["aero", "add", pattern]) == 0
    assert "2 airspaces" in capsys.readouterr().out
    assert main(["aero", "add", str(tmp_path / "*.xml")]) == 2
    assert "*.xml does not exist" in capsys.readouterr().err
