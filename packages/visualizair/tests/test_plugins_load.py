"""Finding and loading plugins: which are found, that they stay apart, and what is said about broken ones."""

import os
import subprocess
import sys
from importlib.metadata import Distribution, EntryPoint
from pathlib import Path

import pytest

from visualizair import shell
from visualizair.plugins import (
    PluginError,
    Problem,
    current,
    fingerprint,
    load,
    profile_folders,
    readers,
    style_defaults,
)
from visualizair.plugins.check import check_plugin
from visualizair.plugins.load import load_folder

HEAD = "import visualizair as vz\nplugin = vz.Plugin(id='{id}', api=1, title='T')\n"
ANALYSIS = """
@plugin.analysis(id="it")
def it(ctx):
    return vz.Result(facts={"value": value()})
"""


@pytest.fixture(autouse=True)
def no_plugins_from_other_tests():
    load()
    yield
    load()


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    return folder


def own(loaded) -> list[str]:
    return [plugin.id for plugin in loaded.plugins if not plugin.bundled]


def value(loaded, name="a.it"):
    return loaded.analysis(name)(None, None).facts["value"]


def only_problem(loaded):
    (problem,) = loaded.problems
    return problem


# --- Finding ----------------------------------------------------------------------------------------------------


def test_bundled_plugins_of_the_user_and_of_given_folders(nothing_of_the_user, tmp_path):
    from visualizair.plugins import config_folder

    mine = write(config_folder() / "plugins" / "mine", {"plugin.py": HEAD.format(id="mine")})
    try:
        single = write(tmp_path / "one", {"plugin.py": HEAD.format(id="single")})
        write(tmp_path / "many" / "first", {"plugin.py": HEAD.format(id="first")})
        write(tmp_path / "many" / "second", {"web/index.js": "export default 1"})
        write(tmp_path / "many" / "no-plugin", {"readme.md": ""})
        write(tmp_path / "many" / ".hidden", {"plugin.py": HEAD.format(id="hidden")})
        loaded = load([single, tmp_path / "many", str(tmp_path / "many" / "first")])
        assert not loaded.problems
        assert own(loaded) == ["mine", "single", "first", "second"]
        bundled = [plugin.id for plugin in loaded.plugins if plugin.bundled]
        assert "density" in bundled and [plugin.id for plugin in loaded.plugins][: len(bundled)] == bundled
        assert loaded.plugins[len(bundled)].folder == mine
    finally:
        (mine / "plugin.py").unlink()


def test_a_folder_that_holds_no_plugin_is_named(tmp_path):
    (tmp_path / "empty").mkdir()
    loaded = load([tmp_path / "empty", tmp_path / "missing"])
    empty = tmp_path / "empty"
    assert [(problem.message, problem.hint) for problem in loaded.problems] == [
        # Somebody who has just made the folder has made no mistake.
        (
            f"There is no plugin in {empty} yet. Begin one with: visualizair plugin new NAME --in {shell.quote(str(empty))}",
            True,
        ),
        (f"{tmp_path / 'missing'} is not a folder", False),
    ]


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="nobody can be kept out")
def test_a_plugin_that_must_not_be_read_is_named_and_the_others_work(tmp_path):
    """So it is with a folder of another user, and with the SELinux label of another container."""
    write(tmp_path / "good", {"plugin.py": HEAD.format(id="good")})
    closed = write(tmp_path / "closed", {"plugin.py": HEAD.format(id="closed")})
    for name in ("lost+found", "System Volume Information"):
        (tmp_path / name).mkdir(0)
    closed.chmod(0)
    try:
        loaded = load([tmp_path])
        assert own(loaded) == ["good"]
        assert f"The folder {closed} cannot be read: Permission denied" in only_problem(loaded).message
        with pytest.raises(PluginError, match="cannot be read"):
            loaded.analysis("closed.it")
        assert "cannot be read" in next(check_plugin(closed)).text
        assert "cannot be read" in only_problem(load([closed])).message
    finally:
        closed.chmod(0o700)
    assert own(load([tmp_path])) == ["closed", "good"]


def test_a_plugin_can_be_left_out_with_a_reason(tmp_path):
    first = write(tmp_path / "first", {"plugin.py": HEAD.format(id="first")})
    second = write(tmp_path / "second", {"plugin.py": HEAD.format(id="second")})
    reason = Problem(str(first), "It ended the process.")
    begun = []
    loaded = load([tmp_path], {str(first): reason}, begun.append)
    assert own(loaded) == ["second"] and loaded.problems == [reason]
    assert str(first) not in begun and begun[-1] == str(second)
    assert set(begun) < set(fingerprint([tmp_path]))


def test_a_plugin_only_for_the_page(tmp_path):
    write(tmp_path / "wind-barbs", {"web/index.js": "export default 1"})
    loaded = load([tmp_path])
    plugin = loaded.plugins[-1]
    assert (plugin.id, plugin.title, plugin.web_folder) == (
        "wind-barbs",
        "Wind barbs",
        tmp_path / "wind-barbs" / "web",
    )
    assert loaded.describe()[-1]["web"]


def test_a_folder_without_plugin_py_needs_a_name_that_can_be_an_id(tmp_path):
    write(tmp_path / "Wind Barbs", {"web/index.js": "export default 1"})
    assert "name of its folder" in only_problem(load([tmp_path])).message


def test_a_second_plugin_with_the_same_id_is_refused(tmp_path):
    write(tmp_path / "a", {"plugin.py": HEAD.format(id="same")})
    write(tmp_path / "b", {"plugin.py": HEAD.format(id="same")})
    write(tmp_path / "c", {"plugin.py": HEAD.format(id="density")})
    loaded = load([tmp_path])
    assert own(loaded) == ["same"] and loaded.plugins[-1].folder == tmp_path / "a"
    second, bundled = loaded.problems
    assert f'already a plugin "same" in {tmp_path / "a"}' in second.message
    assert 'already a plugin "density" bundled with visualizair' in bundled.message


def test_plugins_of_installed_packages(tmp_path, monkeypatch):
    write(tmp_path / "site" / "my_package", {"plugin.py": HEAD.format(id="packed"), "__init__.py": ""})
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    entry = EntryPoint("packed", "my_package.plugin", "visualizair.plugins")
    broken = EntryPoint("broken", "not_installed_at_all", "visualizair.plugins")
    module = sys.modules["visualizair.plugins.load"]  # as an attribute it is the function of that name
    monkeypatch.setattr(module, "entry_points", lambda group: [entry, broken])
    assert fingerprint()["package:packed"]
    assert "my_package" not in sys.modules
    loaded = load()
    assert own(loaded) == ["packed"]
    assert loaded.plugins[-1].folder == tmp_path / "site" / "my_package"
    assert only_problem(loaded).plugin == "package:broken"
    assert "not_installed_at_all" in only_problem(loaded).message
    sys.modules.pop("my_package.plugin"), sys.modules.pop("my_package")


def test_the_entry_point_group_is_the_documented_one(tmp_path, monkeypatch):
    info = write(
        tmp_path / "site" / "my_package2", {"plugin.py": HEAD.format(id="packed"), "__init__.py": ""}
    )
    dist = tmp_path / "site" / "my_package2-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: my-package2\nVersion: 1.0\n")
    (dist / "entry_points.txt").write_text("[visualizair.plugins]\npacked = my_package2.plugin:plugin\n")
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    assert Distribution.from_name("my-package2").version == "1.0"
    assert own(load()) == ["packed"]
    assert info.is_dir()
    sys.modules.pop("my_package2.plugin"), sys.modules.pop("my_package2")


# --- Staying apart ----------------------------------------------------------------------------------------------


def test_each_plugin_has_its_own_helpers(tmp_path):
    for id in "ab":
        write(
            tmp_path / id,
            {
                "plugin.py": f"from helpers import value\n{HEAD.format(id=id)}{ANALYSIS}",
                "helpers.py": f"import deep.inner\ndef value(): return '{id}' + deep.inner.more()",
                "deep/inner.py": f"def more():\n    import late\n    return late.text\n# {id}",
                "late.py": f"text = ' late {id}'",
            },
        )
    before = list(sys.path)
    loaded = load([tmp_path])
    assert not loaded.problems
    assert value(loaded, "a.it") == "a late a"  # the import inside the function runs only now
    assert value(loaded, "b.it") == "b late b"
    assert sys.path == before
    assert not {"helpers", "deep", "late"} & sys.modules.keys()
    assert not list(tmp_path.rglob("__pycache__"))


@pytest.mark.parametrize(
    "line",
    [
        "from .helpers import value",
        "from . import helpers; value = helpers.value",
        "import helpers as h; value = h.value",
        "import importlib; value = importlib.import_module('.helpers', __package__).value",
    ],
)
def test_other_ways_to_import_a_file_beside_the_plugin(tmp_path, line):
    write(
        tmp_path / "a",
        {
            "plugin.py": f"{line}\n{HEAD.format(id='a')}{ANALYSIS}",
            "helpers.py": "def value(): return 'here'",
        },
    )
    loaded = load([tmp_path])
    assert not loaded.problems and value(loaded) == "here"


def test_a_file_hides_an_installed_module_only_for_its_plugin_and_a_folder_with_data_hides_none(tmp_path):
    write(
        tmp_path / "a",
        {
            "plugin.py": f"import json, csv\n{HEAD.format(id='a')}\ndef value(): return csv.mine + json.dumps(1)\n{ANALYSIS}",
            "csv.py": "mine = 'mine'",
        },
    )
    (tmp_path / "a" / "json").mkdir()
    loaded = load([tmp_path])
    assert not loaded.problems and value(loaded) == "mine1"
    import csv

    assert csv.reader and not hasattr(csv, "mine")


# --- Mistakes ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("files", "file", "line", "message"),
    [
        ({"plugin": "x = 1\nif x\n  pass"}, "plugin.py", 2, "SyntaxError: expected ':'"),
        ({"plugin": "import helpers", "helpers": "\n\ny = (\n"}, "helpers.py", 3, "was never closed"),
        ({"plugin": "import helpers", "helpers": "\n1 / 0"}, "helpers.py", 2, "ZeroDivisionError"),
        ({"plugin": "import json\njson.loads('{')"}, "plugin.py", 2, "JSONDecodeError"),
        ({"plugin": "\nimport not_there"}, "plugin.py", 2, "No module named 'not_there'"),
        ({"plugin": "import sys\nsys.exit(3)"}, "plugin.py", 2, "ended the program (sys.exit(3))"),
        ({"plugin": "import visualizair as vz\nvz.Plugin(id='a b')"}, "plugin.py", 2, ""),
        ({"plugin": "x = 1"}, None, None, "makes no plugin"),
        (
            {"plugin": HEAD.format(id="a") + "other = vz.Plugin(id='b', api=1, title='B')"},
            None,
            None,
            "makes several plugins (a, b)",
        ),
        ({"plugin": "import visualizair as vz\nvz.Plugin(id='a', api=99, title='A')"}, "plugin.py", 2, "99"),
    ],
)
def test_a_broken_plugin_is_explained_and_the_others_work(tmp_path, files, file, line, message):
    write(tmp_path / "broken", {f"{name}.py": text for name, text in files.items()})
    write(tmp_path / "good", {"plugin.py": HEAD.format(id="good")})
    loaded = load([tmp_path])
    problem = only_problem(loaded)
    assert own(loaded) == ["good"]
    assert message in problem.message
    assert (problem.file, problem.line) == (file and str(tmp_path / "broken" / file), line)
    # The author reads the way through the own code, not that of visualizair to it.
    assert (str(tmp_path / "broken" / file) in problem.detail) if file else problem.detail
    assert file is None or str(Path("plugins", "load.py")) not in problem.detail
    assert problem.plugin == str(tmp_path / "broken")
    with pytest.raises(PluginError, match="broken cannot be used"):
        loaded.analysis("broken.map")


def test_a_wrong_name_of_an_analysis_gets_a_suggestion(tmp_path):
    write(tmp_path / "a", {"plugin.py": HEAD.format(id="a") + ANALYSIS})
    with pytest.raises(PluginError, match='no analysis "a.itt".*a.it'):
        load([tmp_path]).analysis("a.itt")


def test_mistakes_in_settings_and_profiles_do_not_take_the_plugin_away(tmp_path):
    write(
        tmp_path / "a",
        {
            "plugin.py": HEAD.format(id="a"),
            "style.toml": "good = 1\nbad = \n",
            "profiles/lab.toml": "[columns]\nnothing = 1\n",
        },
    )
    loaded = load([tmp_path])
    assert own(loaded) == ["a"]
    style, profile = loaded.problems
    assert (style.file, style.line) == (str(tmp_path / "a" / "style.toml"), 2)
    assert profile.file == str(tmp_path / "a" / "profiles" / "lab.toml")


def test_the_plugin_check_leaves_the_loaded_plugins_alone(tmp_path):
    write(tmp_path / "a", {"plugin.py": HEAD.format(id="a")})
    loaded = load()
    assert all(finding.ok for finding in check_plugin(tmp_path / "a"))
    assert current() is loaded
    plugin, problems = load_folder(tmp_path / "missing")
    assert plugin is None and "is not a folder" in problems[0].message


# --- Changes ----------------------------------------------------------------------------------------------------


def test_a_fingerprint_follows_the_content_and_runs_nothing(tmp_path):
    folder = write(tmp_path / "a", {"plugin.py": "raise SystemExit", "web/index.js": "1"})
    key = str(folder)
    first = fingerprint([tmp_path])
    assert first == fingerprint([tmp_path])
    write(folder, {"node_modules/x.js": "1", "__pycache__/x.pyc": "1", ".git/x": "1"})
    (folder / ".draft.swp").write_text("x")
    write(folder / "env", {"bin/tool": "1"})
    (folder / "env" / "pyvenv.cfg").write_text("")
    assert fingerprint([tmp_path]) == first
    write(folder, {"web/index.js": "2"})  # the same size, probably within the same tick of the clock
    os.utime(folder / "web" / "index.js", (1, 1))
    second = fingerprint([tmp_path])
    assert second[key] != first[key]
    assert {name: v for name, v in second.items() if name != key} == {
        name: v for name, v in first.items() if name != key
    }
    write(folder, {"extra.txt": ""})
    assert fingerprint([tmp_path])[key] != second[key]


def test_a_change_within_the_same_second_counts(tmp_path):
    folder = write(
        tmp_path / "a",
        {
            "plugin.py": f"from helpers import value\n{HEAD.format(id='a')}{ANALYSIS}",
            "helpers.py": "def value(): return 1",
        },
    )
    old = load([tmp_path])
    assert current() is old
    write(folder, {"helpers.py": "def value(): return 2"})
    new = current()
    assert new is not old
    assert (value(old), value(new)) == (1, 2)
    assert old.analysis("a.it").plugin.version != new.analysis("a.it").plugin.version
    write(folder, {"plugin.py": "1 / 0"})
    with pytest.warns(UserWarning, match=r"plugin\.py, line 1: ZeroDivisionError"):
        assert own(current()) == []


def test_what_the_import_and_the_style_take_from_plugins(tmp_path):
    reader = """
from visualizair.sources.base import TrajectoryReader
@plugin.trajectory_reader
class Mine:
    id = "mine-reader"
    title = "Mine"
    def inspect(self, con, inputs, options): return None
    def read(self, con, inspection, options, progress): return None
"""
    write(
        tmp_path / "a",
        {"plugin.py": HEAD.format(id="a") + reader, "style.toml": 'size = 3\ncolour = "#ff0000"\n'},
    )
    (tmp_path / "a" / "profiles").mkdir()
    write(tmp_path / "b", {"plugin.py": HEAD.format(id="b") + reader})
    loaded = load([tmp_path])
    assert list(readers()) == ["mine-reader"]
    assert profile_folders() == [tmp_path / "a" / "profiles"]
    assert style_defaults()["a"] == {"size": 3, "colour": "#ff0000"}
    assert style_defaults()["density"] == {}  # so that the user's file may name it
    assert 'already a reader "mine-reader"' in only_problem(loaded).message


def test_importing_visualizair_loads_no_optional_package_and_no_plugin():
    code = (
        "import sys, visualizair as vz\n"
        "from visualizair.plugins import current\n"
        "assert 'visualizair_plugins' not in sys.modules\n"
        "current()\n"
        "print(sorted({'matplotlib', 'pandas', 'polars', 'altair', 'IPython', 'numpy'} & sys.modules.keys()))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() in ("[]", "['numpy']"), done.stderr


def test_companions_of_macos_are_no_profiles(tmp_path):
    write(tmp_path / "a", {"plugin.py": HEAD.format(id="a"), "profiles/._x.toml": "\0"})
    assert not load([tmp_path / "a"]).problems
