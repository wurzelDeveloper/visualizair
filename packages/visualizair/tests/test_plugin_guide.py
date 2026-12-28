"""docs/plugins.md: everything in it is done here as a reader would do it, from the first line to the last. And the bundled
plugins use only what the guide explains."""

import ast
import json
import re
import shlex
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

import visualizair as vz
from visualizair import cli, hexagons, sql
from visualizair.plugins import config_folder, load, sample_dataset
from visualizair.plugins.check import check_plugin
from visualizair.plugins.load import GROUP

ROOT = Path(__file__).parents[3]
GUIDE = ROOT / "docs" / "plugins.md"
BUNDLED = sorted((Path(vz.__file__).parent / "bundled").glob("*/plugin.py"))
#: What an analysis may use of its first argument.
CONTEXT = {"sql", "table", "progress", "scope", "style", "settings", "dataset", "flights"}
NOTHING = vz.Scope(altitude_min_m=30_000)


@dataclass
class Block:
    language: str
    code: str
    #: In the guide, for messages.
    line: int

    @property
    def file(self) -> str | None:
        """Examples that are files begin with their name."""
        found = re.match(r"(?:#|//) ([~\w./-]+\.(?:py|toml|js))\n", self.code)
        return found and found[1]

    def run(self, names: dict) -> None:
        """Mistakes are shown with the line of the guide."""
        exec(compile("\n" * self.line + self.code, str(GUIDE), "exec"), names)


def blocks() -> list[Block]:
    text = GUIDE.read_text(encoding="utf-8")
    return [
        Block(found[1], found[2], text[: found.start()].count("\n") + 1)
        for found in re.finditer(r"^```(\w+)\n(.*?)^```$", text, re.M | re.S)
    ]


def pipes() -> str:
    """Two aircraft that climb, in the format of the reader in the guide."""
    return "".join(
        f"2026-05-01T10:{second // 60:02}:{second % 60:02}Z|{aircraft}|{latitude + second * 0.001:.5f}|11.78|{500 + 8 * second}\n"
        for aircraft, latitude in (("3c6444", 48.35), ("3c6445", 49.0))
        for second in range(0, 900, 5)
    )


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """The folder in which the reader of the guide works, with a dataset ``my-data``."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MPLBACKEND", "Agg")
    sample_dataset(tmp_path / "made")
    (tmp_path / "made" / "sample").rename(tmp_path / "my-data")
    (tmp_path / "sample.pipes").write_text(pipes())
    yield tmp_path
    (config_folder() / "style.toml").unlink(missing_ok=True)
    load()


def write(block: Block) -> None:
    """Write a file of the guide, and check the plugin to which it belongs."""
    if block.file == "pyproject.toml":
        assert list(tomllib.loads(block.code)["project"]["entry-points"]) == [GROUP]
        return
    in_config = block.file.startswith("~/.config/visualizair/")
    file = config_folder() / Path(block.file).name if in_config else Path(block.file)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(block.code, encoding="utf-8")
    plugin = file.parent if file.name in ("plugin.py", "style.toml") else file.parents[1]
    # The settings come before the analysis that reads them, the profile before the reader.
    if not in_config and (plugin / "plugin.py").exists():
        assert [f"{f.text}\n{f.detail}" for f in check_plugin(plugin) if not f.ok] == []


def test_every_example_works(desk, monkeypatch, capsys):
    shown = []
    monkeypatch.setattr(
        vz.Result, "show", lambda self: shown.append(self)
    )  # this needs a server; test_plugins_result has one
    names: dict = {"__name__": "__main__"}
    done = Counter()
    found = blocks()
    for block, following in zip(found, [*found[1:], None], strict=True):
        where = f"docs/plugins.md, line {block.line}"
        done[block.language] += 1
        if block.language == "text":
            assert found[found.index(block) - 1].language == "python", f"{where}: the output of what?"
        elif block.language == "sh":
            for command in block.code.splitlines():
                program, *arguments = shlex.split(command)
                assert program == "visualizair", where
                if arguments[0] == "serve":  # belongs to another package
                    assert Path(arguments[1]).is_dir() and Path(arguments[3]).is_dir(), where
                else:
                    assert cli.main(arguments) == 0, f"{where}: {capsys.readouterr()}"
        elif block.language in ("toml", "js"):
            assert block.file, f"{where}: begin with a comment that names the file"
            write(block)
        elif following and following.language == "text":
            with pytest.raises(Exception) as caught:
                block.run(names)
            assert following.code.strip() in str(caught.value), where
        else:
            before = set(names["plugin"].analyses) if "plugin" in names else set()
            block.run(names)
            if block.file:
                write(block)
                names["plugin"] = vz.Plugin(id="notebook", api=1)  # the reader goes back to the notebook
                continue
            for id in set(names["plugin"].analyses) - before:
                vz.run(names["plugin"].analyses[id].function, names["ds"], scope=NOTHING)
    assert len(shown) == 1
    assert names["mistakes"] == []
    assert vz.open("from-pipes").sql("SELECT count(*), max(altitude_max_m) FROM flights").fetchall() == [
        (2, 500 + 8 * 895)
    ]
    assert sorted(file.name for file in Path("density").iterdir()) == [
        "about.json",
        "cells.csv",
        "cells.parquet",
    ]
    assert set(done) == {"python", "sh", "toml", "js", "text"}


def test_the_examples_show_what_the_text_says(desk):
    """Some statements beside the examples."""
    names: dict = {}
    for block in blocks():
        if block.language == "python" and "trajectory_reader" in block.code:
            break
        if block.language == "python" and not block.file and "result.show" not in block.code:
            block.run(names)
            if "def distance(" in block.code:
                km = names["low"].facts["Distance flown [km]"]
            if "def everything(" in block.code:
                layers = names["result"].layers
    # 24 flights fly 299 km each, about a sixth of it below 3,000 m.
    assert 0 < km < 24 * 299 / 2
    whole = vz.run(names["distance"], names["ds"]).facts["Distance flown [km]"]
    assert whole == pytest.approx(24 * 299.2, rel=0.01)
    assert [layer.kind for layer in layers] == ["hexagons", "points", "lines", "polygons", "flights"]
    assert all(len(layer.table) for layer in layers)
    assert layers[1].table.arrow["airport"].to_pylist() in (["EDDF", "EDDM"], ["EDDM", "EDDF"])
    level = vz.hexagons.level_for(5, latitude=50)
    assert f"really are: {vz.hexagons.width_km(level, latitude=50):.1f} km" in GUIDE.read_text()


def test_the_settings_of_the_user_win(desk):
    for block in blocks():
        if block.file and "aircraft-types/" in block.file and "airports_nearby" in block.code:
            write(block)
        elif block.file and block.file.endswith("style.toml"):
            write(block)
    out = desk / "out"
    assert cli.main(["run", "aircraft-types.airports", "my-data", "--plugins", "aircraft-types"]) == 0
    result = vz.run("aircraft-types.airports", "my-data")
    result.save(out)
    (layer,) = json.loads((out / "result.json").read_text())["layers"]
    # By its name, so that the page can draw it in the green of its mode.
    assert layer["fill"] == {"color": "green"} and layer["radius"] == 10


def test_the_profile_is_used(desk, capsys):
    (profile,) = [block for block in blocks() if block.file and "profiles/" in block.file]
    write(profile)
    rows = [line.split("|") for line in pipes().splitlines()]
    Path("day.csv").write_text(
        "T_UTC,MODE_S,LAT_DEG,LON_DEG,FL_FT,CS\n"
        + "".join(f"{time},{icao},{lat},{lon},{alt},TEST1\n" for time, icao, lat, lon, alt in rows)
    )
    assert cli.main(["inspect", "day.csv", "--plugins", "my-lab"]) == 0
    printed = capsys.readouterr().out
    assert "My lab" in printed and "FL_FT [ft]" in printed


def columns_in(text: str) -> set[str]:
    """Names in the first column of the first table."""
    rows = re.search(r"^\|.*?(?=\n\n)", text, re.M | re.S)[0].splitlines()[2:]
    return {name for row in rows for name in re.findall(r"`(\w+)`", row.split("|")[1])}


def test_the_guide_lists_all_views_and_columns(desk):
    text = GUIDE.read_text(encoding="utf-8")

    def columns_of(view):
        return {row[0] for row in ds.sql(f"DESCRIBE {view}").fetchall()}

    ds = vz.open("my-data")
    assert columns_in(text.split("`flights` has these columns")[1]) == columns_of("flights")
    points = columns_in(text.split("`points_30s` have these columns")[1])
    assert points == columns_of("points_5s") == columns_of("points_30s")
    (more,) = re.findall(r"Only `points` also has (.*?)\. ", text, re.S)
    assert points | set(re.findall(r"`(\w+)`", more)) == columns_of("points")
    (airports,) = re.findall(r"^`airports` has (.*?)\.\n", text, re.S | re.M)
    kinds = set(re.findall(r"`(\w+)`", re.search(r"\(`large`.*?\)", airports, re.S)[0]))
    assert set(re.findall(r"`(\w+)`", airports)) - kinds == columns_of("airports")
    assert kinds == {row[0] for row in ds.sql("SELECT DISTINCT kind FROM airports").fetchall()}
    assert columns_of("coverage") == {"hour", "input_group", "rows"}


# --- The bundled plugins use only the public interface -----------------------------------------------------------


def documented_functions() -> set[str]:
    return set(re.findall(r"`(\w+)\([\w, ]*\)`", GUIDE.read_text(encoding="utf-8")))


@pytest.mark.parametrize("file", BUNDLED, ids=lambda file: file.parent.name)
def test_bundled_plugins_use_only_public_names(file):
    tree = ast.parse(file.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [name.name for name in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "vz":
                assert node.attr in vz.__all__, f"line {node.lineno}: vz.{node.attr}"
            if node.value.id == "ctx":
                assert node.attr in CONTEXT, f"line {node.lineno}: ctx.{node.attr}"
            continue
        else:
            continue
        for module in modules:
            assert not module.startswith("visualizair.") and module != "visualizair.plugins", module


@pytest.mark.parametrize("file", BUNDLED, ids=lambda file: file.parent.name)
def test_bundled_plugins_use_only_documented_sql(file):
    source = file.read_text(encoding="utf-8")
    tree = ast.parse(source)
    queries = [
        re.sub(r"--.*", "", node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.search(r"\bFROM\b", node.value)
    ]
    assert queries
    text = "\n".join(queries)
    macros = {re.search(r"MACRO (\w+)\(", macro)[1] for macro in (*sql.MACROS, *hexagons.MACROS)}
    hidden = macros - documented_functions()
    assert "arc_m" in hidden and "hex_cell" not in hidden
    assert not {name for name in hidden if re.search(rf"\b{name}\(", text)}
    views = columns_in(GUIDE.read_text(encoding="utf-8").split("know these views")[1])
    assert "scoped_points_5s" in views
    steps = set(re.findall(r"\b(\w+) AS (?:MATERIALIZED )?\(", text))
    variables = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    used = set(re.findall(r"\b(?:FROM|JOIN) (\w+)", text))
    assert used and used <= views | steps | variables
