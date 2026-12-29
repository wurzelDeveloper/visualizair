"""In Jupyter DuckDB behaves differently, and more so if the package ``ipywidgets`` is missing."""

import subprocess
import sys

from conftest import track, write_points

#: What DuckDB looks at to find out that it runs in a notebook.
NOTEBOOK = """
import sys, types
shell = types.SimpleNamespace(config={"IPKernelApp": {}}, has_trait=lambda name: False)
sys.modules["IPython"] = types.SimpleNamespace(get_ipython=lambda: shell)
sys.modules["ipywidgets"] = None

import duckdb
try:
    duckdb.connect().execute("SET enable_progress_bar = false")
except duckdb.InvalidInputException as error:
    assert "ipywidgets" in str(error)
else:
    sys.exit("DuckDB does not refuse the setting, so this test shows nothing")
"""

WORK = """
import visualizair as vz
file, folder = sys.argv[1:]
units = {"altitude": "m", "groundspeed": "m/s"}
assert vz.inspect(file).ready
ds = vz.import_tracks(file, f"{folder}/ds")
assert vz.open(f"{folder}/ds").sql("SELECT count(*) FROM flights").fetchall() == [(1,)]
vz.export(ds, f"{folder}/out")
assert len(vz.run("density.map", ds).tables[0])
"""


def test_everything_works_in_a_notebook_without_ipywidgets(tmp_path):
    file = write_points(tmp_path / "in" / "points.parquet", track())
    command = [sys.executable, "-c", NOTEBOOK + WORK, str(file), str(tmp_path)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
