"""Recordings from sources of plugins: what an author can do wrong, the download, breaks, keys and the command.

The source here writes files itself. Nothing uses the internet.
"""

import datetime as dt
import io
import json
import logging
import os
import re
import shlex
import shutil
import signal
import sys
import time
import warnings
from collections import namedtuple
from pathlib import Path
from typing import Literal

import pytest
from conftest import T0, track, write_points
from pydantic import BaseModel, Field, SecretStr

import visualizair as vz
from visualizair import cli, keys, plugins
from visualizair.ingest import download as running
from visualizair.ingest.download import Fetched, clean_downloads, estimate, fetch_files, import_fetched
from visualizair.ingest.run import import_from
from visualizair.plugins.check import check_plugin
from visualizair.sources.download import MissingKey, TermsNotAccepted, as_trajectory_source, source_answer

KEY = "s3cret/key+of=me"


class Choices(BaseModel):
    date: dt.date = Field(dt.date(2026, 5, 1), title="Day (UTC)")
    flights: int = Field(2, ge=1, le=9, title="Flights")
    detail: Literal["coarse", "fine"] = "coarse"


class Office:
    """Behaves as a test wants. ``asked`` holds the context of every ``fetch``."""

    id = "office"
    title = "Radar office"
    note = "Flights of a radar that nobody has built."
    licence = vz.Licence("Office terms", "Radar office (2026)", "https://office.example.org/terms", False)
    url = "https://office.example.org"
    hosts = ("office.example.org", "data.example.org")
    area = "optional"
    Options = Choices

    def __init__(self):
        self.asked = []
        self.behave = lambda ctx, options: None
        self.guess = vz.Estimate("About 1 MB from the office.", 1000, "office-2026-05-01")

    def estimate(self, options, area):
        if options.date.year < 2000:
            raise vz.DownloadError("The office began in 2000.", "date")
        return self.guess

    def fetch(self, ctx, options):
        self.asked.append(ctx)
        ctx.progress(0.5, "Half of it")
        found = self.behave(ctx, options)
        if isinstance(found, vz.Download):
            return found
        rows = [row for i in range(options.flights) for row in track(f"aa000{i}", lon=10 + i / 2)]
        return vz.Download([table(ctx.folder / "day.csv", rows)], notes=[found] if found else [])


def table(file: Path, rows: list[dict]) -> Path:
    """Without a word on where it is from."""
    lines = [
        f"{int(row['timestamp'].timestamp())},{row['icao24']},{row['latitude']},{row['longitude']}"
        for row in rows
    ]
    file.write_text("\n".join(["time,icao24,lat,lon", *lines]))
    return file


@pytest.fixture
def plugin():
    """The plugin of the tests is the only one that there is."""
    plugin = vz.Plugin(id="lab", api=1)
    with plugins.load.__globals__["instead"]([plugin]):
        yield plugin


@pytest.fixture
def office(plugin) -> Office:
    office = Office()
    plugin.trajectory_source(office)
    return office


@pytest.fixture(autouse=True)
def no_keys(tmp_path, monkeypatch):
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    monkeypatch.setattr(keys, "_seen", set())
    monkeypatch.setattr(keys, "_variables", set())


@pytest.fixture
def desk(tmp_path) -> Path:
    (tmp_path / "desk").mkdir()
    return tmp_path / "desk"


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


# --- What an author can do wrong --------------------------------------------------------------------------------


def changed(**attributes) -> type:
    return type("Mine", (Office,), attributes)


@pytest.mark.parametrize(
    "attributes, message",
    [
        ({"id": "My Office"}, "cannot be its id"),
        ({"title": ""}, "title must not be empty"),
        ({"note": None}, "note must be a text"),
        ({"url": "http://office.example.org"}, "url must begin with https://"),
        ({"keys_url": "javascript:alert(1)"}, "keys_url must begin with https://"),
        ({"licence": "CC0"}, "licence must be a vz.Licence"),
        ({"licence": vz.aero.Licence("CC0")}, "licence must be a vz.Licence"),
        ({"hosts": "office.example.org"}, "hosts must be a list"),
        ({"hosts": ()}, "hosts must be a list"),
        ({"hosts": ("https://office.example.org",)}, "hosts must be a list"),
        ({"area": "maybe"}, "area must be one of 'required', 'optional', 'none'"),
        ({"keys": ("KEY",)}, "keys must be a list of vz.Key"),
        ({"keys": (vz.Key("my-key", "Key"),)}, "must have capital letters"),
        ({"keys": (vz.Key("A", "Key"), vz.Key("A", "Key"))}, "same variable"),
        ({"fetch": None}, "fetch must be a function"),
        ({"keys_from_file": 1}, "keys_from_file must be a function"),
        ({"Options": dict}, "Options must be a Pydantic model"),
        ({"Options": type("O", (BaseModel,), {"__annotations__": {"a": int}})}, "O.a needs a default, .* download can run"),
        ({"Options": type("O", (BaseModel,), {"__annotations__": {"out": str}, "out": "x"})}, "taken by vz.download"),
        ({"Options": type("O", (BaseModel,), {"__annotations__": {"key": SecretStr}, "key": SecretStr("")})}, "is a secret, but options"),
        ({"Options": type("O", (BaseModel,), {"__annotations__": {"box": list}, "box": []})}, "no field in the page"),
        ({"__init__": lambda self, address: None}, "made without arguments"),
    ],
)  # fmt: skip
def test_mistakes_of_an_author(plugin, attributes, message):
    with pytest.raises(plugins.PluginError, match=message):
        plugin.trajectory_source(changed(**attributes))
    assert plugin.trajectory_sources == {}


def test_everything_that_is_missing_is_named(plugin):
    class Empty:
        id = "empty"
        title = "Empty"

    with pytest.raises(plugins.PluginError, match="it has no note, licence, url, hosts, area, Options, est"):
        plugin.trajectory_source(Empty)


def test_what_may_be_left_out(plugin):
    assert plugin.trajectory_source(Office) is Office  # the class stays what it is
    made = plugin.trajectory_sources["office"]
    assert (made.keys, made.keys_url, made.terms) == ((), "", "")
    assert isinstance(made, vz.TrajectorySource)
    assert as_trajectory_source(made) is made


def test_two_plugins_cannot_offer_the_same_source(tmp_path):
    code = (
        "import sys; sys.path.insert(0, {tests!r})\n"
        "import visualizair as vz\nfrom test_download import Office\n"
        "plugin = vz.Plugin(id={id!r}, api=1)\nplugin.trajectory_source(Office)\n"
    )
    for id in ("one", "two"):
        (tmp_path / id).mkdir()
        (tmp_path / id / "plugin.py").write_text(code.format(tests=str(Path(__file__).parent), id=id))
    try:
        loaded = plugins.load([tmp_path / "one", tmp_path / "two"])
        (problem,) = loaded.problems
        assert 'already a source of recordings "office"' in problem.message
        assert list(plugins.trajectory_sources()) == ["office"]
    finally:
        plugins.load()


def test_visualizair_brings_no_source_of_traffic():
    """The rule of CONTRIBUTING.md. Sources are plugins in packages of their own."""
    bundled = [plugin for plugin in plugins.load().plugins if plugin.bundled]
    assert bundled and not any(plugin.trajectory_sources for plugin in bundled)


def test_plugin_check_downloads_nothing(tmp_path):
    folder = tmp_path / "lab"
    folder.mkdir()
    code = (
        f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r})\n"
        "import visualizair as vz\nfrom test_download import Office\nplugin = vz.Plugin(id='lab', api=1)\n"
        "class Mine(Office):\n"
        "    def fetch(self, ctx, options): raise AssertionError\n"
    )
    (folder / "plugin.py").write_text(code + "plugin.trajectory_source(Mine)\n")
    found = list(check_plugin(folder))
    assert all(finding.ok for finding in found)
    assert "source of recordings office" in found[0].text
    assert '"About 1 MB from the office."' in found[1].text
    for body, ok, text in (
        ("return 'much'", False, "must return a vz.Estimate"),
        ("return 1 / 0", False, r"plugin.py, line 8: ZeroDivisionError"),
        ("raise vz.DownloadError('Choose an airport.')", True, "Choose an airport."),
    ):
        lines = f"    def estimate(self, options, area):\n        {body}\nplugin.trajectory_source(Mine)\n"
        (folder / "plugin.py").write_text(code + lines)
        finding = list(check_plugin(folder))[1]
        assert finding.ok is ok and text in finding.text


def test_the_answer_for_a_page(office):
    office.keys = (vz.Key("OFFICE_KEY", "Key", "Twelve letters"),)
    answer = json.loads(json.dumps(source_answer(office, "lab")))
    assert answer["schema"]["properties"]["date"]["format"] == "date"
    del answer["schema"]
    assert answer == {
        "id": "office",
        "title": "Radar office",
        "note": "Flights of a radar that nobody has built.",
        "licence": {
            "name": "Office terms",
            "attribution": "Radar office (2026)",
            "url": "https://office.example.org/terms",
        },
        "url": "https://office.example.org",
        "hosts": ["office.example.org", "data.example.org"],
        "area": "optional",
        "terms": "",
        "keys": [{"variable": "OFFICE_KEY", "title": "Key", "hint": "Twelve letters", "secret": True}],
        "keys_url": "",
        "plugin": "lab",
    }


# --- A download -------------------------------------------------------------------------------------------------


def test_a_download_becomes_a_recording(office, desk):
    office.behave = lambda ctx, options: "The hour 03:00 is missing."
    steps = []
    dataset = vz.download(
        "office",
        desk / "day",
        area=(9, 52, 10.2, 54),
        flights=3,
        progress=lambda fraction, text: steps.append((fraction, text)),
    )
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("aa0000",)]  # the others are outside
    download = dataset.manifest["download"]
    assert dt.datetime.fromisoformat(download.pop("time")).tzinfo is not None
    assert download == {
        "source": "office",
        "title": "Radar office",
        "url": "https://office.example.org",
        "plugin": "lab",
        "options": {"date": "2026-05-01", "flights": 3, "detail": "coarse"},
        "area": {"west": 9, "south": 52, "east": 10.2, "north": 54},
        "notes": ["The hour 03:00 is missing."],
    }
    # The files say nothing about their origin, so the source is asked.
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["input_group"]) == ("Radar office", "Radar office")
    assert source["licence"] == vars(office.licence)
    assert not any("source and licence" in note for note in source["notes"])
    assert [file["path"] for file in source["files"]] == ["day.csv"]
    assert vz.export(dataset, desk / "out", format="csv")
    assert "Radar office (2026)" in "".join(
        file.read_text() for file in (desk / "out").iterdir() if file.suffix in (".txt", ".json", ".md")
    )
    assert names(desk) == ["day", "out"]
    fractions = [fraction for fraction, _ in steps]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    assert (0.4, "Half of it") in steps  # the download has four fifths


def test_what_the_files_know_about_their_origin_stays(office, desk):
    """Here a reader that knows it, and a source that says more than its title."""
    rows = track("aa0001")
    office.behave = lambda ctx, options: vz.Download([write_points(ctx.folder / "a.synthetic", rows)])
    (source,) = vz.download("office", desk / "one").manifest["sources"]
    assert (source["name"], source["licence"]["name"]) == ("Test", "CC0")
    office.behave = lambda ctx, options: vz.Download(
        [table(ctx.folder / "a.csv", rows)], {"source_name": "Radar North", "start": T0, "gap_s": 300}
    )
    dataset = vz.download("office", desk / "two")
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["licence"]) == ("Radar North", vars(office.licence))
    assert dataset.manifest["options"]["gap_s"] == 300
    assert dataset.manifest["options"]["start"].startswith("2026-05-01T10:00")


def test_a_broken_download_is_continued(office, desk):
    def broken(ctx, options):
        found.append(names(ctx.folder))
        (ctx.folder / "first half").write_text("x")
        if len(found) == 1:
            raise vz.DownloadError("The connection broke.")

    found = []
    office.behave = broken
    with pytest.raises(vz.DownloadError, match="broke. What was downloaded is kept for 7 days, and the same"):
        vz.download("office", desk / "day", flights=3)
    (folder,) = desk.iterdir()
    assert re.fullmatch(r"\.day\.download-[0-9a-f]{12}", folder.name)
    vz.download("office", desk / "day", flights=2)  # other choices do not get its files
    vz.download("office", desk / "day", flights=3, overwrite=True)
    assert found == [["in-use.lock"], ["in-use.lock"], ["first half", "in-use.lock"]]
    assert names(desk) == ["day"]


def test_nothing_stays_of_a_download_that_got_nothing(office, desk):
    def closed(ctx, options):
        raise vz.DownloadError("The office is closed.", "date")

    office.behave = closed
    with pytest.raises(vz.DownloadError, match="^The office is closed.$") as caught:
        vz.download("office", desk / "day")
    assert caught.value.field == "date"
    assert names(desk) == []


def test_the_files_can_be_kept(office, desk):
    dataset = vz.download("office", desk / "day", keep=True)
    assert names(desk) == ["day", "day-download"]
    assert names(desk / "day-download") == ["day.csv", "import-options.json"]
    assert [Path(file["path"]) for file in dataset.manifest["sources"][0]["files"]] == [
        desk.resolve() / "day-download" / "day.csv"
    ]
    vz.download("office", desk / "day", keep=True, overwrite=True)
    assert names(desk) == ["day", "day-download", "day-download-2"]


def hourly(folder: Path) -> list[Path]:
    """One aircraft for two hours with a position every ten minutes, and nobody knows the unit of its altitude."""
    files = []
    for hour in range(2):
        rows = [
            f"{int(T0.timestamp()) + 3600 * hour + 600 * i},aa0001,{53 + hour * 0.6 + i / 10},10,{300 + i}"
            for i in range(6)
        ]
        files.append(folder / f"hour {hour}.csv")
        files[-1].write_text("\n".join(["time,icao24,lat,lon,altitude", *rows]))
    (folder / "raw.bin").write_bytes(b"\0what the source has sent")
    return files


HOURLY = {"units": {"altitude": "ft"}, "gap_s": 1500, "line_gap_s": 900, "source_name": "Radar North"}


@pytest.fixture
def kept(office, desk) -> vz.Dataset:
    office.behave = lambda ctx, options: vz.Download(
        hourly(ctx.folder), HOURLY, ["The hour 03:00 is missing."]
    )
    return vz.download("office", desk / "day", keep=True, area=(9, 52, 11, 54.3))


def told(dataset: vz.Dataset) -> str:
    return " ".join(dataset.manifest["sources"][0]["notes"])


def test_kept_files_make_the_same_recording_again(kept, desk):
    """Also on another computer, without the plugin and in another place."""
    shutil.move(desk / "day-download", desk / "elsewhere")
    again = vz.import_tracks(desk / "elsewhere", desk / "again")
    points = "SELECT * FROM points ORDER BY timestamp"
    assert again.sql(points).fetchall() == kept.sql(points).fetchall()
    for name in ("download", "options", "counts", "box"):
        assert again.manifest[name] == kept.manifest[name]
    (one,), (other,) = (dataset.manifest["sources"] for dataset in (kept, again))
    for name in ("name", "licence", "columns"):
        assert one[name] == other[name]
    assert "import-options.json beside them says how to import them. Used from it: " in told(again)
    assert "units altitude=ft" in told(again) and "line_gap_s 900" in told(again)
    assert "import-options" not in told(kept)
    found = vz.inspect(desk / "elsewhere")
    assert found.ready and "Used from it" in found.notes[0] and found.licence.name == "Office terms"
    assert [file.name for file in found.files] == ["hour 0.csv", "hour 1.csv"]


def test_the_file_beside_kept_files_can_be_read(kept, desk):
    content = json.loads((desk / "day-download" / "import-options.json").read_text(encoding="utf-8"))
    assert "import the folder again" in content["about"]
    assert content["files"] == ["hour 0.csv", "hour 1.csv"]
    assert content["options"]["units"] == {"altitude": "ft"}
    assert content["notes"] == ["The hour 03:00 is missing."]
    assert (content["origin"]["source"], content["origin"]["area"]["north"]) == ("office", 54.3)
    assert content["origin"]["licence"]["attribution"] == "Radar office (2026)"


def test_what_the_user_states_goes_first(kept, desk):
    again = vz.import_tracks(
        desk / "day-download", desk / "again", area=(9, 52, 11, 53.4), units={"altitude": "m"}, gap_s=1600
    )
    assert again.manifest["box"]["north"] < 53.41
    assert again.manifest["options"]["units"] == {"altitude": "m"}
    assert (again.manifest["options"]["gap_s"], again.manifest["options"]["line_gap_s"]) == (1600, 900)
    assert "You have stated yourself: units, area, gap_s." in told(again) and "altitude=ft" not in told(again)


def test_single_kept_files(kept, desk):
    folder = desk / "day-download"
    one = vz.import_tracks(folder / "hour 1.csv", desk / "one")
    assert one.manifest["download"]["source"] == "office" and one.manifest["rows"]["raw"] < 7
    for all_of_it in (
        [folder / "import-options.json"],
        [folder / "import-options.json", folder / "hour 0.csv"],
    ):
        assert vz.inspect(all_of_it).ready
    (folder / "hour 0.csv").unlink()
    assert "not there any more: hour 0.csv" in " ".join(vz.inspect(folder).notes)
    table(folder / "mine.csv", track("aa0009"))
    found = vz.inspect([folder / "mine.csv"])
    assert "because it does not name mine.csv" in found.notes[0] and found.licence is None


def test_several_kept_folders_at_once(kept, desk):
    shutil.copytree(desk / "day-download", desk / "other")
    found = vz.inspect([desk / "day-download" / "hour 0.csv", desk / "other"])
    assert "Not used: import-options.json in day-download, other." in found.notes[0]


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda c: c["options"].update(profile="../x.toml"), "not a path"),
        (lambda c: c["options"].update(profile="gone"), "no table profile 'gone'"),
        (lambda c: c["options"].update(colour="red"), "colour"),
        (lambda c: c["files"].append("../secret.csv"), "does not lie in this folder"),
        (lambda c: c["files"].append("/etc/passwd"), "does not lie in this folder"),
        (lambda c: c["files"].append("C:/x"), "does not lie in this folder"),
        (lambda c: c["origin"].update(url="javascript:alert(1)"), "must begin with https://"),
        (lambda c: c["origin"]["licence"].update(url="http://x"), "must begin with https://"),
        (lambda c: c["origin"].pop("title"), "origin.title"),
        (lambda c: c.update(format_version=2), "format_version"),
    ],
)
def test_a_changed_file_beside_kept_files(kept, desk, change, message):
    file = desk / "day-download" / "import-options.json"
    content = json.loads(file.read_text(encoding="utf-8"))
    change(content)
    file.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(vz.ReaderError, match=re.escape(message)) as caught:
        vz.inspect(desk / "day-download")
    assert "delete it and state units" in str(caught.value)


def test_a_damaged_file_beside_kept_files(kept, desk):
    file = desk / "day-download" / "import-options.json"
    file.write_text('{"half')
    with pytest.raises(vz.ReaderError, match="it is damaged"):
        vz.inspect(desk / "day-download")
    file.write_text('{"half": "of another program"}')
    assert not any("from a download" in note for note in vz.inspect(desk / "day-download").notes)


def test_threads_of_another_computer_are_not_taken(kept, desk):
    file = desk / "day-download" / "import-options.json"
    content = json.loads(file.read_text(encoding="utf-8"))
    content["options"] |= {"threads": 100_000, "memory_limit": "1TB"}
    file.write_text(json.dumps(content), encoding="utf-8")
    assert vz.inspect(desk / "day-download").ready


def test_the_origin_of_a_download_is_no_guess(office, desk, monkeypatch):
    """The names of the columns are those of OpenSky. Whoever has downloaded the files knows it without them."""

    def like_opensky(ctx, options):
        rows = [
            f"{int(T0.timestamp()) + 10 * i},aa0001,{53 + i / 100},10,100,0,0,ABC,false,false,false,1000,1000,1000,"
            f"{int(T0.timestamp()) + 10 * i},{int(T0.timestamp()) + 10 * i},{int(T0.timestamp())}"
            for i in range(60)
        ]
        head = (
            "time,icao24,lat,lon,velocity,heading,vertrate,callsign,onground,alert,spi,squawk,baroaltitude,"
            "geoaltitude,lastposupdate,lastcontact,hour"
        )
        file = ctx.folder / "states.csv"
        file.write_text("\n".join([head, *rows]))
        return vz.Download([file], {"units": {"altitude": "m", "groundspeed": "m/s"}})

    office.behave = like_opensky
    dataset = vz.download("office", desk / "day", keep=True)
    assert "do not prove it" not in told(dataset)
    (source,) = dataset.manifest["sources"]
    assert source["name"].startswith("OpenSky") and source["licence"]["name"] != "Office terms"
    assert "do not prove it" not in told(vz.import_tracks(desk / "day-download", desk / "again"))
    (desk / "day-download" / "import-options.json").unlink()
    alone = vz.import_tracks(
        desk / "day-download", desk / "alone", units={"altitude": "m", "groundspeed": "m/s"}
    )
    assert "do not prove it" in told(alone)


def test_nothing_interrupts_once_the_recording_takes_its_place(office, desk):
    calls = []

    def finishing():
        calls.append(((desk / "day").exists(), names(desk)))

    file = table(desk / "a.csv", track("aa0001"))
    import_from(file, desk / "one", running.make_options({}), finishing=finishing)
    import_fetched(fetch_files("office", desk / "day"), desk / "day", finishing=finishing)
    assert len(calls) == 2 and not any(there for there, _ in calls)

    def too_late():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):  # a cancel that arrives here still works
        import_from(file, desk / "two", running.make_options({}), finishing=too_late)
    assert names(desk) == ["a.csv", "day", "one"]


def test_an_import_that_fails_keeps_the_files(office, desk):
    with pytest.raises(vz.DownloadError, match="No usable positions .* What was downloaded is kept"):
        vz.download("office", desk / "day", area=(100, 0, 110, 5))
    (folder,) = desk.iterdir()
    assert "day.csv" in names(folder)


def test_open_questions_name_the_files(office, desk):
    rows = track("aa0001")
    office.behave = lambda ctx, options: vz.Download(
        [write_points(ctx.folder / "a.synthetic", rows, ask=True)]
    )
    with pytest.raises(vz.DownloadError, match="unit of the altitude is unclear.*visualizair import .*--out"):
        vz.download("office", desk / "day")
    # The command in the message only asks for what the source could not say.
    (folder,) = desk.iterdir()
    again = vz.inspect(folder)
    assert [question.option for question in again.questions] == ["units"]
    assert again.licence.name == "CC0"


def test_both_halves_in_two_processes(office, desk):
    """As the server does it: what is between them is JSON."""
    fetched = fetch_files(
        "office", desk / "day", {"flights": "1"}, area={"west": 9, "south": 52, "east": 11, "north": 54}
    )
    assert not (desk / "day").exists()
    again = Fetched.of(json.loads(json.dumps(fetched.answer())))
    assert again == fetched
    dataset = import_fetched(again, desk / "day")
    assert dataset.manifest["download"]["options"]["flights"] == 1
    assert names(desk) == ["day"]


# --- What is checked before anything is downloaded --------------------------------------------------------------


@pytest.mark.parametrize(
    "choices, message, field",
    [
        ({"date": "tomorrow"}, 'date must be a day such as 2026-12-29, not "tomorrow"', "date"),
        ({"date": "1999-01-01"}, "The office began in 2000", "date"),
        ({"flights": 10}, "flights must be at most 9, not 10", "flights"),
        ({"detail": "much"}, "detail must be one of", "detail"),
        ({"flight": 1}, 'There is no option "flight".*flights', None),
        ({"area": (1, 2, 3)}, "The area needs four numbers", "area"),
        ({"area": (9, 54, 10, 53)}, "South must be below north", "area"),
        ({"area": "9,53,10,54"}, "The area needs four numbers", "area"),
        (
            {"area": (11, 53, 9, 54)},
            "crosses 180 degrees and is 358 degrees wide. Should west be smaller than",
            "area",
        ),
        ({"area": vz.Area(west=1, south=53, east=0, north=54)}, "is 359 degrees wide", "area"),
    ],
)
def test_wrong_choices(office, desk, choices, message, field):
    with pytest.raises(vz.DownloadError, match=message) as caught:
        vz.download("office", desk / "day", **choices)
    assert caught.value.field == field
    assert office.asked == [] and names(desk) == []


def test_an_area_across_180_degrees(office):
    assert estimate("office", area=(170, -50, -170, -30))
    assert estimate("office", area=(-180, -90, 180, 90))  # the whole world crosses nothing
    assert estimate("office", area=(90, -50, -90, -30))
    with pytest.raises(vz.DownloadError, match="Should west be smaller than east"):
        estimate("office", area=(89, -50, -90, -30))


def test_whether_an_area_is_needed(office, desk):
    office.area = "required"
    with pytest.raises(vz.DownloadError, match="Radar office needs an area") as caught:
        vz.download("office", desk / "day")
    assert caught.value.field == "area"
    office.area = "none"
    with pytest.raises(vz.DownloadError, match="takes no area"):
        vz.download("office", desk / "day", area=(9, 53, 10, 54))
    assert estimate("office").name == "office-2026-05-01"


def test_terms_have_to_be_accepted_each_time(office, desk):
    office.terms = "Only for looking."
    with pytest.raises(TermsNotAccepted, match="Only for looking.") as caught:
        vz.download("office", desk / "day")
    assert caught.value.terms == "Only for looking." and office.asked == []
    vz.download("office", desk / "day", accept_terms=True)


def test_a_missing_key(office, desk, monkeypatch):
    office.keys = (vz.Key("OFFICE_USER", "User"), vz.Key("OFFICE_KEY", "Key"))
    office.keys_url = "https://office.example.org/keys"
    monkeypatch.setenv("OFFICE_USER", "somebody")
    with pytest.raises(MissingKey) as caught:
        vz.download("office", desk / "day")
    assert caught.value.variables == ("OFFICE_KEY",)
    for part in ("Key (OFFICE_KEY)", "https://office.example.org/keys", "visualizair keys set office"):
        assert part in str(caught.value)
    assert "OFFICE_USER" not in str(caught.value) and office.asked == []
    keys.store("OFFICE_KEY", KEY)
    office.behave = lambda ctx, options: got.append((ctx.key("OFFICE_USER"), ctx.key("OFFICE_KEY")))
    got = []
    vz.download("office", desk / "day")
    assert got == [("somebody", KEY)]
    office.behave = lambda ctx, options: ctx.key("OTHER_KEY")
    with pytest.raises(plugins.PluginError, match="'OTHER_KEY' is not among the keys"):
        vz.download("office", desk / "day", overwrite=True)


def test_what_must_not_be_replaced_is_noticed_first(office, desk):
    (desk / "mine").mkdir()
    (desk / "mine" / "thesis.txt").touch()
    with pytest.raises(vz.ReaderError, match="already exists"):
        vz.download("office", desk / "mine")
    with pytest.raises(vz.ReaderError, match="is not a visualizair dataset"):
        vz.download("office", desk / "mine", overwrite=True)
    assert office.asked == [] and names(desk) == ["mine"]


def test_too_little_room(office, desk, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(10_000, 0, 5_000_000))
    office.guess = vz.Estimate("Much.", 3_000_000_000)
    with pytest.raises(vz.DownloadError, match="needs 3.0 GB more, but .* only 5 MB free. Make room"):
        vz.download("office", desk / "day")
    assert office.asked == [] and names(desk) == []
    office.guess = vz.Estimate("Nobody knows.")
    office.behave = lambda ctx, options: ctx.need(6_000_000)  # what the server has said
    with pytest.raises(vz.DownloadError, match="needs 6 MB more"):
        vz.download("office", desk / "day")
    office.behave = lambda ctx, options: ctx.need(4_000_000)
    vz.download("office", desk / "day")


def test_the_same_download_twice_at_once(office, desk):
    def second(ctx, options):
        office.behave = lambda ctx, options: None
        with pytest.raises(vz.DownloadError, match="The same download is running already"):
            vz.download("office", desk / "day")
        vz.download("office", desk / "day", flights=1)  # with other choices it does not disturb

    office.behave = second
    with pytest.raises(vz.ReaderError, match="already exists"):  # the other one was quicker
        vz.download("office", desk / "day")


@pytest.mark.parametrize(
    "found, message",
    [
        ("day.csv", "must return a vz.Download, not str"),
        (vz.Download([]), "has returned no files"),
        (vz.Download([Path("gone.csv")]), "which does not exist"),
        (vz.Download([Path(__file__)], {"colour": "red"}), "options that the import does not take. .*colour"),
    ],
)
def test_a_source_that_returns_something_odd(office, desk, monkeypatch, found, message):
    monkeypatch.setattr(office, "fetch", lambda ctx, options: found)
    with pytest.raises(plugins.PluginError, match=message):
        vz.download("office", desk / "day")


@pytest.mark.parametrize("name", ["a/b", "../x", ".hidden", "x" * 101, "end.", "a:b"])
def test_a_suggested_name_works_on_every_system(office, name):
    office.guess = vz.Estimate("Some.", name=name)
    with pytest.raises(plugins.PluginError, match="cannot be the name of a folder"):
        estimate("office")


def test_no_source(plugin, desk):
    # The name alone could be that of somebody else on PyPI.
    with pytest.raises(vz.DownloadError, match="pip install ./packages/visualizair-downloads"):
        vz.download("office", desk / "day")
    plugin.trajectory_source(Office)
    for name, message in (
        ("ofice", 'There is no source "ofice", did you mean "office"? Available: office'),
        ("xyz", 'There is no source "xyz". Available: office'),
    ):
        with pytest.raises(vz.DownloadError) as caught:
            vz.download(name, desk / "day")
        assert str(caught.value) == message


# --- What is left over ------------------------------------------------------------------------------------------


def test_old_downloads_are_cleaned(office, desk):
    def interrupted(ctx, options):
        (ctx.folder / "half").touch()
        raise vz.DownloadError("Broken.")

    office.behave = interrupted
    for flights in (1, 2):
        with pytest.raises(vz.DownloadError):
            vz.download("office", desk / "day", flights=flights)
    old, new = sorted(desk.iterdir())
    (desk / ".day.download-0123456789ab").mkdir()  # not from us: it has no lock
    (desk / ".day.download-0123456789ab" / "mine").touch()
    (desk / ".notes").mkdir()
    long_ago = time.time() - 8 * 86_400
    for place in (*old.iterdir(), old, *(desk / ".notes", desk / ".day.download-0123456789ab" / "mine")):
        os.utime(place, (long_ago, long_ago))
    with running.alone(old):
        for place in (*old.iterdir(), old):
            os.utime(place, (long_ago, long_ago))
        assert clean_downloads(desk) == []  # somebody works in it
    for place in (*old.iterdir(), old):
        os.utime(place, (long_ago, long_ago))
    office.behave = lambda ctx, options: None
    vz.download("office", desk / "other")  # the next download beside it cleans up
    assert names(desk) == sorted([new.name, ".day.download-0123456789ab", ".notes", "other"])
    assert clean_downloads(desk / "missing") == []


def aged(folder: Path) -> Path:
    """A download that nobody has touched for a month."""
    folder.mkdir()
    for file in ("in-use.lock", "half"):
        (folder / file).touch()
    return folder


def make_old(*places: Path) -> None:
    for place in places:
        os.utime(place, (time.time() - 30 * 86_400,) * 2, follow_symlinks=place.is_symlink() is False)


@pytest.mark.skipif(sys.platform == "win32", reason="not everybody may make links there")
def test_a_link_in_an_old_download_does_not_keep_the_others(desk):
    folders = [aged(desk / f".day.download-{number:012x}") for number in range(6)]
    (folders[2] / "gone").symlink_to(desk / "nowhere")
    os.utime(folders[2] / "gone", (0, 0), follow_symlinks=False)
    for folder in folders:
        make_old(folder / "in-use.lock", folder / "half", folder)
    assert sorted(clean_downloads(desk)) == folders and names(desk) == []


@pytest.mark.skipif(sys.platform == "win32", reason="not everybody may make links there")
@pytest.mark.parametrize("what", ["lock", "folder"])
def test_a_planted_link_leads_nowhere(office, desk, tmp_path, what):
    """The name of the folder can be foreseen. In a folder of several people somebody could put a link there."""
    precious = tmp_path / "precious"
    precious.mkdir()
    (precious / "in-use.lock").write_text("mine")
    folder = running.working_folder(
        desk.resolve() / "day", "office", {"date": "2026-05-01", "flights": 2, "detail": "coarse"}, None
    )
    if what == "lock":
        folder.mkdir()
        (folder / "in-use.lock").symlink_to(precious / "in-use.lock")
        make_old(folder)
    else:
        folder.symlink_to(precious)
    make_old(precious / "in-use.lock", precious)
    os.utime(folder / "in-use.lock" if what == "lock" else folder, (0, 0), follow_symlinks=False)
    assert clean_downloads(desk) == []
    with pytest.raises(vz.DownloadError, match="is a link to another place.* Delete it and try again"):
        vz.download("office", desk / "day")
    assert names(precious) == ["in-use.lock"] and (precious / "in-use.lock").read_text() == "mine"
    assert office.asked == []


# --- Keys that a careless source shows --------------------------------------------------------------------------


ADDRESS = f"https://office.example.org/data?key={KEY}"


def message(ctx):
    raise vz.DownloadError(f"{ADDRESS} does not answer")


def system_error(ctx):
    raise OSError(5, "broken", ADDRESS)


def mistake(ctx):
    raise ValueError(ADDRESS)


def cause(ctx):
    try:
        raise ValueError(ADDRESS)
    except ValueError as error:
        raise RuntimeError("It did not work") from error


def context(ctx):
    try:
        raise vz.DownloadError(ADDRESS)
    except ValueError:
        raise vz.DownloadError("It did not work")  # noqa: B904


def note_on_error(ctx):
    error = ValueError("It did not work")
    error.add_note(ADDRESS)
    raise error


def printed(ctx):
    print(ADDRESS)
    print(ADDRESS, file=sys.stderr)
    raise RuntimeError("It did not work")


def token(ctx):
    ctx.hide("a-token-for-the-key")
    raise vz.DownloadError("Bearer a-token-for-the-key was refused")


def left(ctx):
    sys.exit(ADDRESS)


def warned(ctx):
    warnings.warn(ADDRESS, stacklevel=1)
    raise RuntimeError("It did not work")


def in_pieces(ctx):
    for letter in ADDRESS:
        print(letter, end="")
    raise RuntimeError("It did not work")


def file_name(ctx):
    file = ctx.folder / f"{KEY.replace('/', '')}.csv"
    keys.hide(KEY.replace("/", ""))
    return vz.Download([table(file, track("aa0001"))])


FAILURES = (message, system_error, mistake, cause, context, note_on_error, printed, warned, in_pieces, token, left,
            file_name)  # fmt: skip


@pytest.fixture
def careless(office):
    office.keys = (vz.Key("OFFICE_KEY", "Key"),)
    keys.store("OFFICE_KEY", KEY)
    return office


@pytest.mark.parametrize("failure", FAILURES, ids=lambda failure: failure.__name__)
def test_no_failure_shows_a_key_in_the_terminal(careless, desk, capsys, caplog, failure):
    careless.behave = lambda ctx, options: failure(ctx)
    assert cli.main(["download", "office", "--out", str(desk / "day")]) in (1, 2)
    text = "".join(capsys.readouterr()) + caplog.text
    assert "Error" in text
    for secret in ("s3cret", "key+of", "a-token"):
        assert secret not in text


@pytest.mark.parametrize("failure", FAILURES, ids=lambda failure: failure.__name__)
def test_no_error_carries_a_key_into_a_notebook(careless, desk, capsys, monkeypatch, failure):
    """Notebooks save what they show. So nothing that belongs to the error may hold the key, however it is shown, and
    neither what is printed."""
    monkeypatch.setattr(  # pytest collects them, but a notebook prints them
        warnings, "showwarning", lambda text, *more, **_: print(text, file=sys.stderr)
    )
    careless.behave = lambda ctx, options: failure(ctx)
    with warnings.catch_warnings(), pytest.raises(Exception) as caught:
        warnings.simplefilter("always")
        vz.download("office", desk / "day")
    shown = "".join(capsys.readouterr())
    assert "s3cret" not in shown and "key+of" not in shown
    assert ("***" in shown) == (failure in (printed, warned, in_pieces))
    error, seen = caught.value, []
    while error is not None:
        seen += [str(error), repr(error.args), repr(vars(error))]
        error = error.__cause__ or error.__context__
    assert "s3cret" not in "".join(seen) and "a-token" not in "".join(seen)


def test_a_source_that_ends_the_program(office, desk, capsys):
    """In a notebook, SystemExit would only say "To exit: use quit"."""

    def leave(ctx, options):
        (ctx.folder / "half").touch()
        sys.exit("I have had enough")

    office.behave = leave
    with pytest.raises(
        vz.DownloadError, match=r"sys.exit\('I have had enough'\).* download continues"
    ) as caught:
        vz.download("office", desk / "day")
    assert "in leave" in caught.value.detail
    assert cli.main(["download", "office", "--out", str(desk / "day")]) == 2
    assert "in leave" in capsys.readouterr().err


def test_no_key_in_what_is_kept(careless, desk):
    said = []

    def talk(ctx, options):
        ctx.progress(0.7, f"Asking {ADDRESS}")
        return vz.Download(
            [table(ctx.folder / "a.csv", track("aa0001"))],
            {"source_name": f"Office {KEY}"},
            [f"From {ADDRESS}"],
        )

    careless.behave = talk
    logging.getLogger().debug("")
    dataset = vz.download("office", desk / "day", keep=True, progress=lambda share, text: said.append(text))
    assert "Asking https://office.example.org/data?key=***" in said
    assert dataset.manifest["download"]["notes"] == ["From https://office.example.org/data?key=***"]
    for file in desk.rglob("*"):
        assert "s3cret" not in str(file)
        assert not file.is_file() or b"s3cret" not in file.read_bytes()


# --- The command ------------------------------------------------------------------------------------------------


# --- Signing in in the browser ----------------------------------------------------------------------------------

SIGN_IN = "https://data.example.org/oauth2/start/4f1d9a7be2c84d0f?state=for%20one%20person%20only"


def test_a_sign_in_is_shown_and_taken_away(office, desk):
    shown = []

    def signing_in(ctx, options):
        ctx.sign_in(SIGN_IN, "The office asks you to sign in.")
        ctx.progress(0.1, f"Waiting for {SIGN_IN}")
        ctx.sign_in(None)
        ctx.sign_in(None)
        return f"Signed in at {SIGN_IN}, that is 4f1d9a7be2c84d0f"

    office.behave = signing_in
    texts = []
    fetched = fetch_files(
        "office",
        desk / "day",
        sign_in=lambda *said: shown.append(said),
        progress=lambda _, t: texts.append(t),
    )
    assert shown == [(SIGN_IN, "The office asks you to sign in."), (None, "")]
    assert fetched.facts["notes"] == ["Signed in at ***, that is ***"]
    assert "4f1d9a7be2c84d0f" not in json.dumps([fetched.answer(), texts])


def test_a_sign_in_ends_with_the_download(office, desk):
    shown = []

    def nobody_came(ctx, options):
        ctx.sign_in(SIGN_IN)
        raise vz.DownloadError(f"Nobody has signed in at {SIGN_IN}.")

    office.behave = nobody_came
    with pytest.raises(vz.DownloadError, match=r"^Nobody has signed in at \*\*\*\.$"):
        fetch_files("office", desk / "day", sign_in=lambda *said: shown.append(said))
    assert shown == [(SIGN_IN, "Sign in in your browser to go on."), (None, "")]


@pytest.mark.parametrize(
    "address",
    [
        "http://data.example.org/start",
        "javascript:alert(1)",
        "https://evil.example/start",
        "https://data.example.org.evil.example/start",
        "https://data.example.org@evil.example/start",
        "https://evil.example\\@data.example.org/start",
        "https://user:word@data.example.org/start",
        "https://data.example.org/start\nhttps://evil.example",
        "https://[data.example.org/start",
        "",
    ],
)
def test_a_sign_in_leads_only_to_the_source(office, desk, address):
    shown = []
    office.behave = lambda ctx, options: ctx.sign_in(address)
    with pytest.raises(vz.DownloadError, match="wants to send you to an address to sign in, but") as error:
        fetch_files("office", desk / "day", sign_in=lambda *said: shown.append(said))
    assert shown == []
    assert not address or address not in str(error.value)


def test_a_sign_in_that_nobody_can_see(office, desk):
    office.behave = lambda ctx, options: ctx.sign_in(SIGN_IN)
    with pytest.raises(vz.DownloadError, match="not possible here"):
        fetch_files("office", desk / "day")


def test_a_sign_in_in_a_notebook(office, desk, capsys):
    office.behave = lambda ctx, options: ctx.sign_in(SIGN_IN, "The office asks you to sign in.")
    vz.download("office", desk / "day")
    assert capsys.readouterr().out == f"The office asks you to sign in.\n{SIGN_IN}\n"


def test_a_sign_in_in_the_terminal(office, desk, capsys):
    def signing_in(ctx, options):
        ctx.sign_in(SIGN_IN, "The office asks you to sign in.")
        print(f"careless {SIGN_IN}")
        ctx.sign_in(None)

    office.behave = signing_in
    assert cli.main(["download", "office", "--out", str(desk / "day")]) == 0
    out, err = capsys.readouterr()
    assert f"The office asks you to sign in.\n{SIGN_IN}\n" in err
    assert (out + err).count(SIGN_IN) == 1 and "careless ***" in out


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_command(office, desk, capsys, monkeypatch):
    monkeypatch.chdir(desk)
    office.behave = lambda ctx, options: "The hour 03:00 is missing."
    arguments = ["download", "office", "--set", "flights=1", "--area", "-9,52,11,54"]
    assert cli.main([*arguments, "--keep"]) == 0
    out, err = capsys.readouterr()
    assert "Downloaded from Radar office on 20" in out and "  flights  1\n" in out
    assert "  area     -9, 52, 11, 54\n" in out and "Note: The hour 03:00 is missing." in out
    assert "Radar office: Radar office, Office terms" in out and "Attribution: Radar office (2026)" in out
    assert f"Files:    {desk.resolve() / 'office-2026-05-01-download'}" in out
    assert "About 1 MB from the office." in err and "Half of it" in err
    assert names(desk) == ["office-2026-05-01", "office-2026-05-01-download"]  # the name of the estimate
    assert cli.main(["info", "office-2026-05-01"]) == 0
    assert capsys.readouterr().out in out


def test_command_lists_and_explains(office, capsys, desk, monkeypatch):
    monkeypatch.chdir(desk)
    office.keys = (vz.Key("OFFICE_KEY", "Key"),)
    office.terms = "Only for looking."
    assert cli.main(["download"]) == 0
    assert "office  Radar office\n  Flights of a radar" in (text := capsys.readouterr().out)
    assert "Needs your own key: not set" in text
    assert cli.main(["download", "office", "--help"]) == 0
    text = capsys.readouterr().out
    for part in ("--set date=2026-05-01  Day (UTC)", "one of coarse, fine", "Only for looking.", "About 1 MB",
                 "data.example.org", "OFFICE_KEY  Key: not set", "--area W,S,E,N"):  # fmt: skip
        assert part in text
    assert cli.main(["download", "--help"]) == 0
    assert "--accept-terms" in capsys.readouterr().out
    assert cli.main(["download", "office", "--set", "flights=3", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "--set flights=3" in text and "Nothing was downloaded." in text
    assert cli.main(["download", "office", "--dry-run"]) == 0
    assert capsys.readouterr().out.count("About 1 MB") == 1
    assert office.asked == [] and names(desk) == []


def test_command_without_sources(plugin, capsys):
    assert cli.main(["download"]) == 0
    assert "pip install ./packages/visualizair-downloads" in capsys.readouterr().out


@pytest.mark.parametrize("answer, code", [("y\n", 0), ("yes\n", 0), ("n\n", 2), ("\n", 2), ("", 2)])
def test_command_asks_for_the_terms(office, desk, capsys, monkeypatch, answer, code):
    office.terms = "Only for looking."
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    assert cli.main(["download", "office", "--out", str(desk / "day")]) == code
    err = capsys.readouterr().err
    assert "Only for looking." in err and "(y/N)" in err
    assert len(office.asked) == (code == 0)


def test_command_without_a_terminal_needs_the_terms_accepted(office, desk, capsys, monkeypatch):
    office.terms = "Only for looking."
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    arguments = ["download", "office", "--out", str(desk / "day")]
    assert cli.main(arguments) == 2
    assert "--accept-terms" in capsys.readouterr().err and office.asked == []
    assert cli.main([*arguments, "--accept-terms"]) == 0


def test_how_a_command_without_a_name_goes_on(office, desk, capsys, monkeypatch):
    """The proposed name can hold the hour. Then the same command looks for another folder an hour later."""
    monkeypatch.chdir(desk)

    def broken(ctx, options):
        (ctx.folder / "half").touch()
        raise problems.pop()

    office.behave = broken
    office.guess = vz.Estimate("Some.", name="office-14h")
    arguments = ["download", "office", "--set", "flights=1", "--area", "-9,52,11,54"]
    command = "visualizair download office --out office-14h --set flights=1 --area=-9,52,11,54 --keep"
    problems = [KeyboardInterrupt(), vz.DownloadError("The connection broke.")]
    for code in (2, 130):
        assert cli.main([*arguments, "--keep"]) == code
        assert capsys.readouterr().err.rstrip().endswith(command)
    office.guess = vz.Estimate("Some.", name="office-15h")
    office.behave = lambda ctx, options: found.append(names(ctx.folder))
    found = []
    assert cli.main(shlex.split(command)[1:]) == 0
    assert found == [["half", "in-use.lock"]]
    problems = [vz.DownloadError("Better take another one.", continues=False)]
    office.behave = broken
    assert cli.main(arguments) == 2
    assert capsys.readouterr().err.rstrip().endswith("Error: Better take another one.")


@pytest.mark.parametrize("command", ["download", "import"])
def test_ctrl_c_comes_too_late(office, desk, capsys, monkeypatch, command):
    """The recording is there, so nobody may say that nothing was written."""
    from visualizair.ingest import run

    def publish(*given):
        original(*given)
        signal.raise_signal(signal.SIGINT)

    original = run.publish
    monkeypatch.setattr(run, "publish", publish)
    file = table(desk / "a.csv", track("aa0001"))
    before = signal.getsignal(signal.SIGINT)
    what = "office" if command == "download" else str(file)
    assert cli.main([command, what, "--out", str(desk / "day")]) == 0
    assert signal.getsignal(signal.SIGINT) is before
    assert names(desk) == ["a.csv", "day"] and "Dataset" in capsys.readouterr().out


def test_command_stopped(office, desk, capsys):
    def stop(ctx, options):
        (ctx.folder / "half").touch()
        raise KeyboardInterrupt

    office.behave = stop
    assert cli.main(["download", "office", "--out", str(desk / "day")]) == 130
    assert "the same command continues it" in capsys.readouterr().err


@pytest.fixture
def two_keys(office, monkeypatch):
    office.keys = (vz.Key("OFFICE_USER", "User", secret=False), vz.Key("OFFICE_KEY", "Key", "Twelve letters"))
    office.keys_url = "https://office.example.org/keys"
    return office


def test_keys_from_a_pipe(two_keys, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{KEY}\n"))
    assert cli.main(["keys", "set", "OFFICE_KEY"]) == 0
    assert keys.find("OFFICE_KEY") == KEY
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"somebody\r\n{KEY}2\r\n"))
    assert cli.main(["keys", "set", "office"]) == 0
    assert (keys.find("OFFICE_USER"), keys.find("OFFICE_KEY")) == ("somebody", f"{KEY}2")
    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY))
    assert cli.main(["keys", "set", "office"]) == 2
    text = "".join(capsys.readouterr())
    assert "2 lines are needed" in text and str(keys.file()) in text and "s3cret" not in text


def test_keys_typed_into_a_terminal(two_keys, capsys, monkeypatch):
    asked = []
    monkeypatch.setattr(sys, "stdin", Terminal("somebody\n"))
    monkeypatch.setattr("getpass.getpass", lambda text: asked.append(text) or KEY)
    monkeypatch.setenv("OFFICE_USER", "another")
    assert cli.main(["keys", "set", "office"]) == 0
    assert asked == ["Key (Twelve letters): "] and keys.find("OFFICE_KEY") == KEY
    assert "OFFICE_USER is set as well, and it goes first" in capsys.readouterr().out


def test_keys_are_listed_without_their_values(two_keys, capsys, monkeypatch):
    monkeypatch.setenv("OFFICE_USER", "somebody")
    keys.store("OFFICE_KEY", KEY)
    keys.store("OLD_KEY", "of a plugin that is gone")
    keys.store("OFFICE_TOKEN", "gone tomorrow", dt.datetime.now(dt.UTC) + dt.timedelta(days=1))
    for arguments in (["keys"], ["keys", "list"]):
        assert cli.main(arguments) == 0
        text = capsys.readouterr().out
        assert "OFFICE_USER  User: from the environment variable OFFICE_USER\n  for Radar office" in text
        assert "OFFICE_KEY  Key: saved on this computer" in text and "OLD_KEY: saved" in text
        assert "OFFICE_TOKEN: from your sign-in, saved on this computer until 20" in text
        assert "somebody" not in text and "s3cret" not in text and "gone" not in text
    assert cli.main(["keys", "forget", "OLD_KEY"]) == 0
    assert cli.main(["keys", "forget", "office"]) == 0
    text = capsys.readouterr().out
    assert "OFFICE_KEY is deleted." in text and "OFFICE_USER is still set" in text
    assert keys.stored() == ["OFFICE_TOKEN"]


def test_a_key_behind_the_command_is_not_repeated(two_keys, capsys):
    assert cli.main(["keys", "set", "OFFICE_KEY", KEY]) == 2
    assert cli.main(["keys", "set", KEY]) == 2
    text = "".join(capsys.readouterr())
    assert "history of your terminal" in text and "There are: OFFICE_USER, OFFICE_KEY, office" in text
    assert "s3cret" not in text and keys.stored() == []


@pytest.mark.parametrize(
    "arguments",
    [
        ("keys", KEY),
        ("keys", "--key", KEY),
        ("keys", f"--{KEY}"),
        ("keys", "list", KEY),
        ("keys", "set", "office", f"--key={KEY}"),
        ("keys", "set", "office", f"--help={KEY}"),
        ("keys", "set", "office", f"-{KEY}"),
        ("keys", "forget", "office", KEY),
        ("download", "office", KEY),
        ("download", "office", "--key", KEY),
        ("download", "office", f"--api-key={KEY}"),
    ],
)
def test_a_key_that_argparse_does_not_understand_is_not_repeated(two_keys, capsys, arguments):
    with pytest.raises(SystemExit) as stop:
        cli.main(list(arguments))
    text = "".join(capsys.readouterr())
    assert stop.value.code == 2 and "s3cret" not in text
    assert ("replace it with a new one" if arguments[0] == "keys" else "visualizair keys set SOURCE") in text


def test_what_is_missing_is_still_said(two_keys, capsys):
    for arguments, message in (
        (["keys", "set"], "the following arguments are required: VARIABLE|SOURCE"),
        (["keys", "set", "office", "--from-file"], "argument --from-file: expected one argument"),
    ):
        with pytest.raises(SystemExit):
            cli.main(arguments)
        assert message in capsys.readouterr().err


def test_keys_from_the_file_of_a_source(two_keys, desk, capsys):
    file = desk / "credentials.json"
    file.write_text(json.dumps({"user": "somebody", "key": KEY}))
    assert cli.main(["keys", "set", "office", "--from-file", str(file)]) == 2
    assert "gives out no file with keys" in capsys.readouterr().err

    def read(text):
        found = json.loads(text)
        return {"OFFICE_USER": found["user"], "OFFICE_KEY": found["key"]}

    two_keys.keys_from_file = read
    assert cli.main(["keys", "set", "office", "--from-file", str(file)]) == 0
    assert (keys.find("OFFICE_USER"), keys.find("OFFICE_KEY")) == ("somebody", KEY)
    for wrong in (f"{KEY}", json.dumps({"user": KEY}), json.dumps({"user": KEY, "key": 5})):
        file.write_text(wrong)
        assert cli.main(["keys", "set", "office", "--from-file", str(file)]) == 2
        err = capsys.readouterr().err
        assert "does not hold what is needed" in err and "s3cret" not in err
    assert cli.main(["keys", "set", "office", "--from-file", str(desk / "gone")]) == 2


def test_recordings_from_before_have_no_download(tmp_path, capsys):
    file = write_points(tmp_path / "a.synthetic", track())
    dataset = vz.import_tracks(file, tmp_path / "day")
    assert "download" not in dataset.manifest
    assert cli.main(["info", str(tmp_path / "day")]) == 0
    assert "Downloaded" not in capsys.readouterr().out
