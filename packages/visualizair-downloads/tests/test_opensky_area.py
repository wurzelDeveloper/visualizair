"""An area in the last hour, from an invented OpenSky to the finished recording."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys

import pyarrow.parquet as pq
import pytest
import visualizair as vz
from invented_opensky import CLIENT, SECRET, Flight, last_hour
from pydantic import ValidationError
from visualizair import keys

from visualizair_downloads.opensky import about, area
from visualizair_downloads.opensky.area import OpenskyArea, Options, boxes_of, price, rows_in

#: Around Hamburg, 14 square degrees.
HAMBURG = (7.0, 52.0, 12.0, 54.8)
NOW = 1_767_100_807


@pytest.fixture
def clock(opensky, monkeypatch):
    """The same time here and at the server. ``clock[0] += 60``: a minute goes by."""
    now = [NOW]
    opensky.now = lambda: now[0]
    opensky.flights = last_hour(NOW)
    monkeypatch.setattr(area, "_now", lambda: dt.datetime.fromtimestamp(now[0], dt.UTC))
    return now


def get(out, box=HAMBURG, **options) -> vz.Dataset:
    return vz.download("opensky-area", out, area=box, accept_terms=True, **options)


def estimate(box=HAMBURG, **options) -> vz.Estimate:
    return OpenskyArea().estimate(Options(**options), square(*box))


def square(west, south, east, north) -> vz.Area:
    return vz.Area(west=west, south=south, east=east, north=north)


def names(folder) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def answers(tmp_path) -> list[str]:
    (folder,) = tmp_path.glob(".*.download-*")
    return names(folder / ".answers")


def notes(dataset: vz.Dataset) -> str:
    return " ".join(dataset.manifest["download"]["notes"])


def test_an_area(opensky, clock, tmp_path):
    steps = []
    dataset = vz.download(
        "opensky-area",
        tmp_path / "now",
        area=HAMBURG,
        accept_terms=True,
        progress=lambda fraction, text: steps.append((fraction, text)),
    )
    rows = dataset.sql(
        'SELECT icao24, callsign, epoch(start)::BIGINT, epoch("end")::BIGINT FROM flights ORDER BY icao24'
    ).fetchall()
    begin, end = NOW - 7 - 1800 + 10, NOW - 7
    # INV2 is there until it lands, INV3 from its start. INV1 passes by further east than the area reaches for some time.
    assert [row[:2] for row in rows] == [("3c0001", "INV1"), ("3c0002", "INV2"), ("3c0003", None)]
    assert begin - 7 <= rows[1][2] <= begin and NOW - 1207 <= rows[1][3] <= NOW - 1200
    assert NOW - 600 <= rows[2][2] <= NOW - 580
    # What was asked: half an hour, the oldest first, one after the other.
    asked = opensky.questions("/states/all")
    assert [int(question["time"]) for question in asked] == list(range(begin, end + 1, 10))
    assert opensky.most_at_once == 1
    assert opensky.spent["states"] == 180
    # Units and times: a point lies where the aircraft was when it sent the position.
    invented = {row["time"]: row for row in opensky.flights[1].rows}
    points = dataset.sql(
        "SELECT epoch(timestamp)::BIGINT, latitude, longitude, altitude_m, geoaltitude_m, groundspeed_ms, vertical_rate_ms,"
        " track, on_ground FROM points JOIN flights USING (flight_id) WHERE icao24 = '3c0002' ORDER BY 1"
    ).fetchall()
    assert len(points) > 50
    for moment, *values, ground in points:
        true = invented[moment]
        expected = [
            true[name]
            for name in ("lat", "lon", "baroaltitude", "geoaltitude", "velocity", "vertrate", "heading")
        ]
        assert values == pytest.approx(expected, rel=1e-5, abs=1e-3)
        assert ground == true["onground"]
    # Where it is from.
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["licence"]["name"]) == ("OpenSky Network", about.LICENCE.name)
    assert source["licence"]["attribution"] == about.LICENCE.attribution
    assert {column["role"]: column["unit"] for column in source["columns"]}["altitude"] == "m"
    download = dataset.manifest["download"]
    assert (download["source"], download["options"]) == ("opensky-area", {"minutes": 30, "step": 10})
    assert download["notes"] == ["OpenSky was asked for the positions every 10 seconds."]
    assert names(tmp_path) == ["now"]
    fractions = [fraction for fraction, _ in steps]
    assert fractions == sorted(fractions)
    assert any("(2 of 180 moments, 3,999 credits left)" in text for _, text in steps)


def test_repeated_positions_are_left_out(opensky, clock, tmp_path):
    """Every seventh second a new one, and a question every five."""
    get(tmp_path / "now", minutes=5, step=5, keep=True)
    table = pq.read_table(tmp_path / "now-download" / "opensky-states.parquet").to_pylist()
    positions = [(row["icao24"], row["lastposupdate"]) for row in table]
    assert len(set(positions)) == len(positions)
    assert max(row["time"] - row["lastposupdate"] for row in table) < 7
    # The single answers are not read a second time.
    again = vz.import_tracks(tmp_path / "now-download", tmp_path / "again")
    assert again.manifest["counts"] == vz.open(tmp_path / "now").manifest["counts"]
    assert again.manifest["sources"][0]["licence"]["name"] == about.LICENCE.name


def test_across_180_degrees(opensky, clock, tmp_path):
    fiji, samoa = (-18.0, 178.0), (-14.0, -172.0 + 360)
    flight = Flight("c80001", "INV7", None, None, (fiji, samoa), NOW - 3000, NOW + 600)
    for row in flight.rows:
        row["lon"] = (row["lon"] + 180) % 360 - 180
    opensky.flights = [flight]
    dataset = get(tmp_path / "pacific", (175.0, -20.0, -170.0, -10.0), minutes=55, step=60)
    assert opensky.spent["states"] == 55 * (2 + 2)
    asked = opensky.questions("/states/all")
    west, east = zip(*((float(q["lomin"]), float(q["lomax"])) for q in asked), strict=True)
    assert all(a < b for a, b in zip(west, east, strict=True)) and max(east) == 180 and min(west) == -180
    assert dataset.sql("SELECT count(*), min(west), max(east) FROM flights").fetchall()[0][0] == 1
    box = dataset.manifest["box"]
    assert box["west"] > 177 and box["east"] < -169
    assert dataset.sql("SELECT count(*) FROM points WHERE gap_before").fetchall() == [(0,)]


def test_strange_rows(opensky, clock, tmp_path):
    good = [
        *("3cffff", "GOOD    ", "X", NOW - 250, NOW, 9.5, 53.5, 1000.0, False, 100.0, 45.0, 0.0),
        *(None, 1050.0, "1000", False, 0),
    ]

    def bad(**changes) -> list:
        return [changes.get(f"at{i}", value) for i, value in enumerate(good)]

    opensky.more_states = [
        *(None, "text", {}, [], good[:8]),
        *(bad(at0="xyz"), bad(at0=None), bad(at0=5)),
        *(bad(at5=200.0), bad(at6="53"), bad(at6=float("nan")), bad(at5=True)),
        *(bad(at3="now"), bad(at3=NOW + 10**6), bad(at3=-1)),
        *(bad(at3=None), bad(at5=None, at6=None)),  # known, but not where
        bad(at0="3cfff0", at3=NOW - 63 * 3600),  # a position of the day before yesterday
        # Only what is wrong is missing, and not the position. The last value may be there or not.
        [*bad(at0="3CFFF1", at1="\u0000\u0000", at7="high", at8="no", at9=-3, at10=720, at14=1000), 0],
    ]
    opensky.flights = []
    dataset = get(tmp_path / "now", minutes=5, step=60)
    assert dataset.sql("SELECT icao24, callsign FROM flights").fetchall() == [("3cfff1", None)]
    values = "altitude_m, groundspeed_ms, track, on_ground, squawk"
    assert dataset.sql(f"SELECT DISTINCT {values} FROM points").fetchall() == [(None,) * 5]
    assert "75 aircraft in the answers of OpenSky" in notes(dataset)  # 15 in each of 5 answers
    assert dataset.manifest["counts"]["removed"]["position_too_old"] == 1


@pytest.mark.parametrize("answer", [None, [], {}, {"time": None, "states": []}, {"time": NOW, "states": "x"}])
def test_answer_without_sense(answer):
    with pytest.raises((KeyError, TypeError, ValueError)):
        rows_in(answer, NOW)


def test_a_server_that_ignores_the_moment():
    with pytest.raises(ValueError):
        rows_in({"time": NOW, "states": []}, NOW - 1800)


def test_single_answers_without_sense_are_a_note(opensky, clock, tmp_path):
    opensky.faults = [None, ("answer", b"{"), ("status", 400)]
    dataset = get(tmp_path / "now", minutes=5, step=60)
    assert "gave no usable answer for 13:17:00 to 13:18:00 UTC." in notes(dataset)


def test_nothing_there(opensky, clock, tmp_path):
    for _ in range(2):  # the next try asks again
        with pytest.raises(
            vz.DownloadError, match="has no aircraft in this area between .* Check the area"
        ) as caught:
            get(tmp_path / "now", (100, 0, 101, 1), minutes=5, step=60)
        assert "kept for" not in str(caught.value)
    assert len(opensky.asked) == 10
    assert names(tmp_path) == []


# --- Credits ------------------------------------------------------------------------------------------------------------


def test_quota_ends_in_the_middle(opensky, clock, tmp_path):
    opensky.credits["states"] = 100
    dataset = get(tmp_path / "now")
    last = dataset.sql("SELECT max(epoch(timestamp)) FROM points").fetchall()[0][0]
    assert last <= NOW - 7 - 1800 + 100 * 10
    first, second = dataset.manifest["download"]["notes"]
    assert first.startswith("The recording ends before ") and "are used up. There are new ones from " in first
    assert second.startswith("OpenSky was asked")
    assert len(opensky.asked) == 101  # and no further question
    assert names(tmp_path) == ["now"]


def test_quota_used_up_from_the_beginning(opensky, clock, tmp_path):
    opensky.credits["states"] = 0
    with pytest.raises(vz.DownloadError, match="used up. There are new ones from") as caught:
        get(tmp_path / "now")
    assert "kept for" not in str(caught.value)
    assert names(tmp_path) == []


# --- Breaks -------------------------------------------------------------------------------------------------------------


def broken_after(opensky, tmp_path, moments: int, name: str = "now", **options) -> None:
    opensky.faults = [None] * moments + [("status", 503)] * 9
    with pytest.raises(vz.DownloadError, match="has trouble at the moment .* the same download continues"):
        get(tmp_path / name, **options)
    opensky.faults = []
    opensky.asked.clear()


def test_goes_on_after_a_break(opensky, clock, tmp_path):
    broken_after(opensky, tmp_path, 100)
    assert len(answers(tmp_path)) == 100
    clock[0] += 600
    dataset = get(tmp_path / "now")
    asked = [int(question["time"]) for question in opensky.questions("/states/all")]
    assert asked == list(range(NOW - 7 - 1800 + 1010, NOW - 7 + 1, 10))  # the same half hour
    assert len(dataset.manifest["download"]["notes"]) == 1


def test_goes_on_with_what_is_still_there(opensky, clock, tmp_path):
    broken_after(opensky, tmp_path, 60)  # the first 10 of 30 minutes
    clock[0] += 45 * 60
    dataset = get(tmp_path / "now")
    asked = [int(question["time"]) for question in opensky.questions("/states/all")]
    assert min(asked) >= clock[0] - 3600 and max(asked) == NOW - 7
    assert "Nothing could be downloaded for " in notes(dataset)
    assert dataset.sql("SELECT min(epoch(start)) FROM flights").fetchall()[0][0] < NOW - 1700


def test_the_same_command_goes_on_in_the_next_hour(opensky, clock, tmp_path):
    broken_after(opensky, tmp_path, 100, name=estimate().name)
    clock[0] += 3600 - NOW % 3600  # it is another hour now
    get(tmp_path / estimate().name)
    assert len(opensky.questions("/states/all")) == 80
    assert names(tmp_path) == ["opensky-area-2025-12-30"]


def test_begins_anew_if_all_the_rest_is_gone(opensky, clock, tmp_path):
    broken_after(opensky, tmp_path, 60)
    clock[0] += 2 * 3600
    opensky.flights = last_hour(clock[0])
    dataset = get(tmp_path / "now")
    assert len(opensky.asked) == 180
    assert dataset.manifest["download"]["notes"][0].startswith("An earlier try had brought positions from ")
    assert dataset.sql("SELECT min(epoch(start)) FROM flights").fetchall()[0][0] > NOW


def test_only_the_import_was_missing(opensky, clock, tmp_path, monkeypatch):
    """Everything is there, so nothing is asked again, however late it is."""
    from visualizair.ingest import download

    whole = download.import_from
    monkeypatch.setattr(
        download, "import_from", lambda *a, **k: (_ for _ in ()).throw(OSError("the disk is full"))
    )
    with pytest.raises(vz.DownloadError, match="the disk is full"):
        get(tmp_path / "now", minutes=5)
    monkeypatch.setattr(download, "import_from", whole)
    opensky.asked.clear()
    clock[0] += 5 * 3600
    get(tmp_path / "now", minutes=5)
    assert opensky.asked == []


def test_damaged_answer_is_asked_for_again(opensky, clock, tmp_path):
    broken_after(opensky, tmp_path, 20, minutes=5)
    file = sorted(tmp_path.glob(".*/.answers/*.parquet"))[4]
    file.write_bytes(file.read_bytes()[:50])
    get(tmp_path / "now", minutes=5)
    assert len(opensky.asked) == 11


def test_cancel_keeps_the_folder(opensky, clock, tmp_path):
    def cancel(fraction: float, text: str) -> None:
        if "(11 of 180" in text:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        get(tmp_path / "now", progress=cancel)
    assert len(answers(tmp_path)) == 10
    assert not (tmp_path / "now").exists()


def test_token_runs_out_in_the_middle(opensky, clock, tmp_path):
    opensky.token_good_for = 50
    dataset = get(tmp_path / "now")
    assert len(opensky.all_tokens) == 4
    assert opensky.spent["states"] == 180
    assert len(dataset.manifest["download"]["notes"]) == 1


# --- Keys ---------------------------------------------------------------------------------------------------------------


def test_without_a_key(opensky, clock, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENSKY_CLIENT_SECRET")
    with pytest.raises(
        vz.DownloadError, match="needs your own key.*OPENSKY_CLIENT_SECRET.*my-opensky/account"
    ):
        get(tmp_path / "now")
    assert opensky.asked == [] and opensky.all_tokens == []


def test_command_line(opensky, tmp_path, monkeypatch):
    """In a process of its own, with keys from the private file, and with the real clock."""
    for name in ("OPENSKY_CLIENT_ID", "OPENSKY_CLIENT_SECRET"):
        monkeypatch.delenv(name)
    file = tmp_path / "credentials.json"
    file.write_text(json.dumps({"clientId": CLIENT, "clientSecret": SECRET}), encoding="utf-8")
    opensky.flights = last_hour(opensky.now())
    saved = run("keys", "set", "opensky-area", "--from-file", str(file))
    assert saved.returncode == 0, saved.stdout
    file.unlink()
    more = ["--set", "minutes=5", "--set", "step=60", "--accept-terms"]
    done = run(
        "download", "opensky-area", "--area=7,52,12,54.8", "--out", str(tmp_path / "now"), "--keep", *more
    )
    assert done.returncode == 0, done.stdout
    assert vz.open(tmp_path / "now").sql("SELECT count(*) FROM flights").fetchall()[0][0] >= 2
    opensky.secret = "changed meanwhile"
    refused = run("download", "opensky-area", "--area=7,52,12,54.8", "--out", str(tmp_path / "x"), *more)
    assert refused.returncode != 0 and "does not accept your API client" in refused.stdout
    nothing_private(opensky, tmp_path, saved.stdout + done.stdout + refused.stdout)


def run(*arguments: str) -> subprocess.CompletedProcess:
    code = "import sys; from visualizair.cli import main; sys.exit(main())"
    return subprocess.run(
        [sys.executable, "-c", code, *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=120,
    )


def nothing_private(opensky, folder, said: str = "") -> None:
    """Neither key nor token, in any form, in what was said and in any file."""
    assert opensky.all_tokens
    for secret in (CLIENT, SECRET, *opensky.all_tokens):
        keys.hide(secret)
        assert keys.mask(secret) == "***"
    assert keys.mask(said) == said
    files = [path for path in folder.rglob("*") if path.is_file()]
    assert files
    for file in files:
        content = file.read_bytes().decode("latin-1")
        assert keys.mask(content) == content, file


def test_nothing_private_in_the_recording(opensky, clock, tmp_path):
    said = []
    get(tmp_path / "now", minutes=5, keep=True, progress=lambda fraction, text: said.append(text))
    opensky.faults = [None] * 3 + [("echo", 500)] * 9
    with pytest.raises(vz.DownloadError) as caught:
        get(tmp_path / "broken", minutes=5, progress=lambda fraction, text: said.append(text))
    nothing_private(opensky, tmp_path, " ".join([*said, str(caught.value)]))


# --- Choices ------------------------------------------------------------------------------------------------------------


def test_estimate(clock):
    one = estimate()
    assert one.text == (
        "180 requests, which cost about 180 of the 4,000 credits that a normal account has for positions per day."
        " They take at least 3 minutes."
    )
    assert one.name == "opensky-area-2025-12-30"
    assert "360 requests, which cost about 1,440" in estimate((-10, 35, 30, 60), minutes=30, step=5).text
    assert "more credits than one day" not in estimate((-180, -90, 180, 90), minutes=55, step=5).text
    pacific = estimate((100, -40, -100, 40), minutes=55, step=5).text
    assert "1,320 requests" in pacific and "crosses 180 degrees" in pacific
    assert "5,280 of the 4,000" in pacific and "more credits than one day has" in pacific


@pytest.mark.parametrize(
    ("box", "credits"),
    [
        ((5, 50, 10, 55), 1),  # exactly 25, so nothing is added around it
        ((5, 50, 10.1, 55), 2),
        ((0, 50, 10, 60), 2),
        ((0, 40, 20, 60), 3),
        ((0, 40, 20.1, 60), 4),
        ((-180, -90, 180, 90), 4),
        ((175, 0, -175, 5), 2),
        ((179, 0, 180, 1), 1),
        ((-180, 0, -179, 1), 1),
        ((180, 0, -179, 1), 1),
    ],
)
def test_price_of_an_area(box, credits):
    boxes = boxes_of(square(*box))
    assert sum(map(price, boxes)) == credits
    assert all(-180 <= b.west < b.east <= 180 and -90 <= b.south < b.north <= 90 for b in boxes)


def test_a_little_more_than_the_area_if_it_costs_nothing():
    (wide,) = boxes_of(square(9, 53, 11, 54))
    assert wide.west < 9 - 0.24 and wide.east > 11 + 0.24 and (wide.south, wide.north) == (52.85, 54.15)
    assert boxes_of(square(5, 50, 10, 55)) == [(5, 50, 10, 55)]


def test_area_without_width():
    with pytest.raises(vz.DownloadError, match="no width") as caught:
        estimate((5, 50, 5, 55))
    assert caught.value.field == "area"


@pytest.mark.parametrize("given", [{"minutes": 4}, {"minutes": 56}, {"step": 7}, {"step": 1}])
def test_wrong_choices(given):
    with pytest.raises(ValidationError):
        Options(**given)


def test_needs_an_area(opensky, tmp_path):
    with pytest.raises(vz.DownloadError, match="needs an area") as caught:
        get(tmp_path / "now", None)
    assert caught.value.field == "area"
