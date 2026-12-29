"""``visualizair run`` and ``visualizair plugin``, the templates, and what the check finds."""

import csv
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import words
from update_plugin_types import COPIES, REPOSITORY, TYPES

import visualizair as vz
from visualizair import cli, shell
from visualizair.plugins import config_folder, load, sample_dataset
from visualizair.plugins.check import SHARED_MODULES, check_plugin
from visualizair.plugins.create import create_plugin

HEAD = "import visualizair as vz\nplugin = vz.Plugin(id='mine', api=1, title='Mine')\n"


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    folder = tmp_path_factory.mktemp("sample")
    sample_dataset(folder)
    return str(folder / "sample")


@pytest.fixture(autouse=True)
def no_plugins_from_other_tests():
    yield
    load()


@pytest.fixture
def mine(tmp_path):
    """Writes a plugin and returns its folder."""

    def write(code="", web=None):
        folder = tmp_path / "mine"
        (folder / "web").mkdir(parents=True)
        (folder / "plugin.py").write_text(HEAD + code)
        if web is not None:
            (folder / "web" / "index.js").write_text(web)
        return folder

    return write


# --- plugin new -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("typescript", [False, True])
def test_a_new_plugin_works_at_once(tmp_path, sample, capsys, typescript):
    folder = tmp_path / "my plugins" / "slow-traffic"
    flags = ["--typescript"] if typescript else []
    assert cli.main(["plugin", "new", "slow-traffic", "--in", str(folder.parent), *flags]) == 0
    printed = capsys.readouterr().out
    # The printed commands are complete, also with a space in the folder.
    commands = [words(line)[1:] for line in re.findall(r"^  (visualizair .*)", printed, re.M)]
    check, run, serve = commands
    assert serve == ["serve", "DATASETS", "--plugins", str(folder)]
    build = [words(line)[1:] for line in re.findall(r"^  (npm.*)", printed, re.M)]
    ways = [["install"], ["run", "watch"]] if typescript else []
    assert build == [["--prefix", str(folder), *way] for way in ways]

    assert cli.main(check) == 0, capsys.readouterr().out
    assert "Everything works" in capsys.readouterr().out

    out = tmp_path / "out"
    run[run.index("DATASET")] = sample
    assert cli.main([*run, "--set", "below_kt=300", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Flights within the filters" in printed and "Slow traffic by hour" in printed
    files = {f"{table}.{kind}" for table in ("cells", "hours", "busiest") for kind in ("csv", "parquet")}
    assert {file.name for file in out.iterdir()} == files | {"chart-1.vl.json", "about.json"}
    assert pq.read_table(out / "busiest.parquet").num_rows == 10
    assert (folder / "src" / "index.ts").is_file() == typescript
    everything = "".join(file.read_text() for file in folder.rglob("*") if file.is_file())
    assert "my-plugin" not in everything and "My plugin" not in everything
    assert json.loads((folder / "package.json").read_text())["name"] == "slow-traffic" if typescript else True


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="only Linux has these labels")
def test_a_new_plugin_takes_no_labels_from_the_template(tmp_path, monkeypatch):
    """With the SELinux label of the container that made it, no other container could read it."""
    package = Path(vz.__file__).parent
    shutil.copytree(package / "templates", tmp_path / "visualizair" / "templates")
    for file in [tmp_path / "visualizair" / "templates" / "plugin", *tmp_path.rglob("plugin.py")]:
        try:
            os.setxattr(file, "user.label", b"private")
        except OSError:
            pytest.skip("this disk has no labels")
    monkeypatch.setattr("visualizair.plugins.create.files", lambda name: tmp_path / name)
    made = create_plugin("new", tmp_path / "plugins")
    assert (made / "plugin.py").is_file()
    assert not [file for file in [made, *made.rglob("*")] if "user.label" in os.listxattr(file)]


def test_a_new_plugin_goes_into_the_folder_of_the_user(capsys):
    folder = config_folder() / "plugins" / "first-try"
    try:
        assert cli.main(["plugin", "new", "first-try"]) == 0
        assert str(folder) in (printed := capsys.readouterr().out) and "--plugins" not in printed
        assert cli.main(["plugin", "list"]) == 0
        assert "first-try.slow  Where is traffic slow?" in capsys.readouterr().out
        assert cli.main(["plugin", "new", "first-try"]) == 2
        assert "already exists" in capsys.readouterr().err
    finally:
        for file in folder.rglob("*"):
            file.is_file() and file.unlink()


def test_a_plugin_folder_that_cannot_be_written(tmp_path, capsys, monkeypatch):
    def refuse(*_, **__):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("pathlib.Path.mkdir", refuse)
    assert cli.main(["plugin", "new", "--in", str(tmp_path), "first"]) == 2
    said = capsys.readouterr().err
    assert f"{tmp_path} cannot be written" in said and "--userns=keep-id" in said


@pytest.mark.parametrize("name", ["Slow", "slow traffic", "../up", "", "-x", "a.b"])
def test_names_that_cannot_be_an_id(tmp_path, capsys, name):
    assert cli.main(["plugin", "new", "--in", str(tmp_path / "in"), "--", name]) == 2
    assert "small letters" in capsys.readouterr().err
    assert not (tmp_path / "in").exists() and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("copy", COPIES)
def test_the_template_has_the_current_types_of_the_page(copy):
    original = REPOSITORY / COPIES[copy]
    if not original.is_file():
        pytest.skip("only the package is here, without the page")
    assert (TYPES / copy).read_bytes() == original.read_bytes(), "run: python tests/update_plugin_types.py"


def test_the_build_of_the_template_leaves_out_what_the_page_offers():
    package = json.loads((TYPES.parent / "package.json").read_text())
    outside = re.findall(r"--external:(\S+)", package["scripts"]["bundle"])
    for name in SHARED_MODULES:
        assert any(name == entry or name.startswith(entry.rstrip("*")) for entry in outside), name


# --- plugin check -----------------------------------------------------------------------------------------------

GOOD_WEB = "import { definePlugin } from '@visualizair/sdk';\nexport default definePlugin({ id: 'mine', layers: { rings } });"
RINGS = """
@plugin.analysis(id="it")
def it(ctx):
    t = ctx.table("t", "SELECT 8.0 AS longitude, 50.0 AS latitude, max(altitude_m) AS top FROM scoped_points")
    return vz.Result(layers=[vz.layers.Custom("rings", t)])
"""


@pytest.mark.parametrize(
    ("code", "web", "message"),
    [
        ("1 / 0", None, "plugin.py, line 3: ZeroDivisionError"),
        (RINGS, None, 'web/index.js is missing, but a result uses its layer "rings"'),
        (RINGS, GOOD_WEB.replace("rings", "dots"), 'does not mention the layer "rings"'),
        (RINGS, GOOD_WEB.replace("'mine'", "'other'"), "needs the id of the plugin: id: 'mine'"),
        (RINGS, GOOD_WEB.replace("export default", ""), "needs: export default definePlugin"),
        (RINGS, "import * as d3 from 'd3';\n" + GOOD_WEB, 'imports "d3", which the page does not offer'),
        (
            "\n@plugin.analysis(id='it')\ndef it(ctx):\n    return vz.Result(facts={'x': ctx.nothing})",
            None,
            "mine.it fails on a small recording. plugin.py, line 6: AttributeError",
        ),
        (
            "\n@plugin.analysis(id='it')\ndef it(ctx):\n"
            "    lowest = ctx.sql('SELECT min(latitude) FROM scoped_points').fetchall()[0][0]\n"
            "    return vz.Result(facts={'x': lowest + 1})",
            None,
            "mine.it fails with filters that leave no flight. plugin.py, line 7: TypeError",
        ),
    ],
)
def test_what_the_check_finds(mine, capsys, code, web, message):
    assert cli.main(["plugin", "check", str(mine(code, web))]) == 1
    printed = capsys.readouterr().out
    assert message in next(line for line in printed.splitlines() if line.startswith("PROBLEM"))
    assert "1 to repair" in printed


def test_the_check_of_a_good_plugin(mine):
    texts = "import x from './near.js'; // import y from 'far'\n/* import z from 'far' */\nconst a = `import q from 'far'`;"
    findings = list(check_plugin(mine(RINGS, f"{GOOD_WEB}\n{texts}")))
    assert [finding.text for finding in findings if not finding.ok] == []


def test_every_bundled_plugin_passes_the_check():
    for plugin in load().plugins:
        if plugin.bundled:
            assert [f.text for f in check_plugin(plugin.folder) if not f.ok] == []


# --- run --------------------------------------------------------------------------------------------------------

COUNT = """
import sys
from typing import Literal
from pydantic import BaseModel
class Params(BaseModel):
    kind: Literal["all", "fail", "exit"] = "all"
@plugin.analysis(id="count", title="How many?")
def count(ctx, p: Params):
    ctx.progress(0.5, "Counting")
    if p.kind == "fail":
        raise KeyError("no such thing")
    if p.kind == "exit":
        sys.exit(5)
    t = ctx.table("t", "SELECT count(*) AS n, max(altitude_ft) AS top, min(timestamp) AS first FROM scoped_points")
    return vz.Result(tables=[t], facts={"Flights": ctx.flights}, notes=["Only a test."])
"""


def rows(folder):
    with (folder / "t.csv").open() as file:
        return list(csv.DictReader(file))


def test_run_with_filters(mine, sample, tmp_path, capsys):
    plugin, out = str(mine(COUNT)), tmp_path / "out"
    common = ["run", "mine.count", sample, "--plugins", plugin, "--out", str(out)]
    assert cli.main(common) == 0
    assert "Only a test." in capsys.readouterr().out
    everything = int(rows(out)[0]["n"])
    assert everything == vz.open(sample).sql("SELECT count(*) FROM points").fetchall()[0][0]

    assert cli.main(common) == 2
    assert "not empty" in capsys.readouterr().err

    filters = ["--start", "2026-05-02T00:00", "--end", "2026-05-02T01:00", "--altitude-max-ft", "10000"]
    assert cli.main([*common, "--overwrite", *filters, "--where", "typecode = 'A320'"]) == 0
    (row,) = rows(out)
    assert 0 < int(row["n"]) < everything and 9_000 < float(row["top"]) <= 10_000
    assert row["first"].startswith("2026-05-02 00:")
    flights = json.loads((out / "about.json").read_text())["facts"]["Flights"]
    assert 0 < flights < 8


@pytest.mark.parametrize(
    ("arguments", "code", "message"),
    [
        (
            ["mine.count", "{sample}", "--set", "kind=fail"],
            1,
            "plugin.py, line 13: KeyError: 'no such thing'",
        ),
        (["mine.count", "{sample}", "--set", "kind=exit"], 1, "ended the program (sys.exit(5))"),
        (["mine.count", "{sample}", "--set", "kind=none"], 2, "kind must be one of"),
        (["mine.count", "{sample}", "--set", "kin=all"], 2, "kind"),
        (["mine.coun", "{sample}"], 2, "mine.count"),
        (["mine.count", "{sample}", "--start", "yesterday"], 2, "yesterday"),
        (["mine.count", "{sample}", "--where", "typecod = 'A320'"], 2, "typecod"),
        (["mine.count", "{sample}/nothing"], 2, "nothing"),
    ],
)
def test_mistakes_when_running(mine, sample, capsys, arguments, code, message):
    filled = [argument.format(sample=sample) for argument in arguments]
    assert cli.main(["run", *filled, "--plugins", str(mine(COUNT))]) == code
    error = capsys.readouterr().err
    assert message in error
    assert ("Traceback" in error) == (code == 1)


def test_a_setting_needs_a_value(mine, sample, capsys):
    with pytest.raises(SystemExit):
        cli.main(["run", "mine.count", sample, "--set", "kind"])
    assert "name=value" in capsys.readouterr().err


def test_list_names_broken_plugins_and_shows_parameters(mine, tmp_path, capsys):
    folder = mine(COUNT)
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "plugin.py").write_text("\n1 / 0")
    assert cli.main(["plugin", "list", "--plugins", str(tmp_path)]) == 1
    printed = capsys.readouterr()
    assert f"mine  Mine  ({folder})" in printed.out
    assert "kind = all" in printed.out and "one of all, fail, exit" in printed.out
    assert "plugin.py, line 2: ZeroDivisionError" in printed.err


def test_an_empty_folder_for_plugins_is_no_problem(tmp_path, capsys):
    assert cli.main(["plugin", "list", "--plugins", str(tmp_path)]) == 0
    printed = capsys.readouterr()
    assert "Begin one with: visualizair plugin new NAME" in printed.err and "Problem" not in printed.err


def test_a_missing_package_is_named_with_the_way_to_install_it(mine, sample, capsys, monkeypatch):
    folder = mine("""
@plugin.analysis(id="own")
def own(ctx):
    import seaborn_or_so

@plugin.analysis(id="frame")
def frame(ctx):
    ctx.sql("SELECT 1 AS a").df()
""")

    def error(analysis: str) -> str:
        assert cli.main(["run", analysis, str(sample), "--plugins", str(folder)]) == 1
        return capsys.readouterr().err

    assert f"uv pip install --python {shell.quote(sys.executable)} seaborn_or_so" in error("mine.own")
    for name in ("pandas", "numpy"):  # without numpy, DuckDB names only that
        monkeypatch.setitem(sys.modules, name, None)
        assert f"uv pip install --python {shell.quote(sys.executable)} pandas" in error("mine.frame")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such signal")
@pytest.mark.parametrize(
    "work",
    [
        'ctx.table("t", "SELECT count(*) AS n FROM range(1000000) a, range(1000000) b WHERE (a.range * b.range) % 7 = 1")',
        "while True: sum(range(100))",
    ],
)
def test_ctrl_c_ends_a_long_analysis(mine, sample, work):
    endless = f"""
@plugin.analysis(id="it")
def it(ctx):
    print("begins", flush=True)
    {work}
"""
    command = [
        sys.executable,
        "-m",
        "visualizair.cli",
        "run",
        "mine.it",
        sample,
        "--plugins",
        str(mine(endless)),
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline() == "begins\n"
        time.sleep(0.3)
        process.send_signal(signal.SIGINT)
        _, error = process.communicate(timeout=10)
    finally:
        process.kill()
    assert process.returncode == 130 and "Cancelled" in error and "Traceback" not in error


def test_a_name_that_windows_refuses(tmp_path, capsys):
    assert cli.main(["plugin", "new", "--in", str(tmp_path / "in"), "aux"]) == 2
    assert "Windows allows no file with this name" in capsys.readouterr().err
