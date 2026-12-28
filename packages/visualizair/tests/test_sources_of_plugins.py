"""Readers and table profiles that come with plugins take part in every import."""

import csv
import os
from pathlib import Path

import pytest
from conftest import T0, track, write_points

import visualizair as vz
from visualizair.sources import readers
from visualizair.sources.profiles import available_profiles, named_profile

READER = """
import visualizair as vz
from visualizair.sources import Inspection, TrackData
import pyarrow.parquet as pq

plugin = vz.Plugin(id="radar", api=1, title="Radar")

@plugin.trajectory_reader
class RadarLog:
    id = "{id}"
    title = "Radar log"

    def inspect(self, con, inputs, options):
        {check}
        if inputs[0].suffix != ".radar":
            return None
        return Inspection("{id}", "test", list(inputs))

    def read(self, inspection, options, ctx):
        return TrackData(pq.read_table(inspection.files[0]))
"""
PROFILE = """
title = "Log of my radar"
source_name = "My radar"

[match]
columns = ["moment", "plane", "y", "x", "height"]

[columns]
time = "moment"
icao24 = "plane"
latitude = "y"
longitude = "x"
altitude = { column = "height", unit = "m" }
"""


@pytest.fixture
def plugins(nothing_of_the_user):
    """The folder with the plugins of the user, empty afterwards."""
    folder = Path(os.environ["XDG_CONFIG_HOME"]) / "visualizair" / "plugins"
    written = []

    def write(name: str, text: str) -> Path:
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        written.append(file)
        return file

    yield write
    for file in written:
        file.unlink()


def test_a_reader_of_a_plugin_imports_its_files(plugins, tmp_path):
    file = write_points(tmp_path / "day.synthetic", track()).rename(tmp_path / "day.radar")
    assert vz.inspect(file).reader == "tables"  # which takes everything that is a table, and is asked last
    plugins("radar/plugin.py", READER.format(id="radar-log", check=""))
    assert "radar-log" in readers()
    assert vz.inspect(file).reader == "radar-log"
    ds = vz.import_tracks(file, tmp_path / "dataset")
    assert len(ds.flights.fetchall()) == 1
    assert ds.manifest["sources"][0]["reader"] == "radar-log"


def test_a_reader_of_a_plugin_that_fails_does_not_stop_the_others(plugins, tmp_path):
    file = write_points(tmp_path / "day.synthetic", track())
    plugins("radar/plugin.py", READER.format(id="a-radar-log", check="raise RuntimeError('oops')"))
    # A registered reader is asked before it, so take one of the bundled ones, which come after it.
    table = tmp_path / "day.csv"
    table.write_text("time,icao24,lat,lon\n")
    with pytest.warns(UserWarning, match="'a-radar-log' failed and is passed over .RuntimeError: oops"):
        with pytest.raises(vz.ReaderError):
            vz.inspect(table)
    with pytest.raises(RuntimeError, match="oops"):  # asked for by name, the reason matters
        vz.inspect(file, reader="a-radar-log")


def test_a_plugin_cannot_replace_a_bundled_reader(plugins):
    bundled = readers()["tables"]
    plugins("radar/plugin.py", READER.format(id="tables", check=""))
    assert readers()["tables"] is bundled


@pytest.mark.filterwarnings("ignore:A plugin cannot be used")  # the broken one
def test_a_profile_of_a_plugin_is_used(plugins, tmp_path):
    file = tmp_path / "log.csv"
    with file.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["moment", "plane", "y", "x", "height"])
        for i in range(600):
            writer.writerow([int(T0.timestamp()) + i, "3c0001", 50 + i / 1000, 9.0, 1000 + i])
    plugins("radar/profiles/my-radar.toml", PROFILE)
    plugins("radar/profiles/generic.toml", PROFILE.replace("Log of my radar", "Not used"))
    plugins("radar/profiles/broken.toml", "title = ")
    with pytest.warns(UserWarning, match="already a table profile 'generic'"):
        assert list(available_profiles())[-1] == "my-radar"
        assert named_profile("generic").title != "Not used"
        found = vz.inspect(file)
        assert found.source_name == "My radar"
        assert any("Log of my radar (my-radar)" in note for note in found.notes)
        assert vz.inspect(file, profile="my-radar").columns == found.columns
        with pytest.raises(vz.ReaderError, match="Available: .*my-radar"):
            vz.inspect(file, profile="other")
