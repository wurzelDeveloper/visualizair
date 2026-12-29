"""Exports against the stored files, read by other programs, and imported again."""

import csv
import datetime as dt
import errno
import json
import shutil
import threading

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from conftest import T0, table, track, write_points

import visualizair as vz
from visualizair import cli, exports
from visualizair.exports.about import origins_of, types_of
from visualizair.exports.geometry import geometry_sql
from visualizair.plugins import Cancel, Cancelled, ParameterError, Scope
from visualizair.sources.base import Licence, Origin, ReaderError

FT = 0.3048
SI = ("altitude_m", "geoaltitude_m", "groundspeed_ms", "vertical_rate_ms", "track", "on_ground", "squawk")


def moment(seconds):
    return T0 + dt.timedelta(seconds=seconds)


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    """Flights with everything that can go wrong on the way into a file and back."""
    rows = track(
        "aa0001", 0.123456, altitude=37_000 * FT, callsign="AAA1", vertical_rate_ms=-0.32512, squawk="0021"
    )
    for number, row in enumerate(rows):
        row |= {
            "geoaltitude_m": 11_300.1,
            "position_age_s": 0.25,
            "note": ["007", "=1+1", "'=2", None][number % 4],
        }
    rows[300]["latitude"] += 2  # impossible: this row is no place on the map
    rows[400]["altitude_m"] = 40_000.0  # the place is right, the altitude is not
    climb = track("bb0002", 0, lat=50.0, callsign="BBB2")
    for second, row in enumerate(climb):  # up and down again, twice through every height
        row["altitude_m"] = 1000 + 10.0 * min(second, 600 - second)
    rows += climb[:200] + climb[420:]  # a hole in the reception
    rows += track("cc0003", 0, lat=48.0, speed=3.0, altitude=None, on_ground=True)  # never airborne
    pacific = track("dd0004", 0, lat=10.0, altitude=9000.0)
    for second, row in enumerate(pacific):
        row["longitude"] = (179.9005 + second * 0.001 + 180) % 360 - 180
    rows += pacific
    rows += track("ee0005", 0, lat=45.0) + track("ee0005", 1200, lat=45.6)
    for row in rows:
        row.setdefault("note", None)
        row["rules"] = {"aa0001": "IFR", "bb0002": "+VFR"}.get(row["track_key"])
        row["number"] = 7 if row["track_key"] == "aa0001" else None
    folder = tmp_path_factory.mktemp("exports")
    aircraft = [{"track_key": "aa0001", "registration": "D-AAAA", "typecode": "A320"}]
    flights = [
        {
            "track_key": "ee0005",
            "start": moment(0),
            "end": moment(700),
            "source_flight": "one",
            "callsign": "EEE1",
        }
        | {"origin": "EDDH", "destination": "EDDM"},
        {"track_key": "ee0005", "start": moment(1100), "end": moment(2000), "source_flight": "two"}
        | {"destination": "EDDF"},
    ]
    file = write_points(folder / "in" / "day.synthetic", rows, aircraft=aircraft, flights=flights)
    return vz.import_tracks(file, folder / "dataset", licence="ODbL-1.0", source_name="adsb.example")


def read(file):
    """A CSV as anybody would read it: texts, and nothing for what is missing."""
    with file.open(encoding="utf-8", newline="") as stream:
        return [{name: value or None for name, value in row.items()} for row in csv.DictReader(stream)]


# --- What is in it ----------------------------------------------------------------------------------------------

SCOPES = {
    "everything": {},
    "time": {"start": moment(100), "end": moment(310)},
    "band": {"altitude_min_m": 1500.0, "altitude_max_m": 4500.0},
    "recurring": {"recurring": vz.Recurring("Fri", "12:01", "12:03", "Europe/Berlin")},
    "flights": {"where": "callsign = 'BBB2'"},
    "nothing": {"altitude_min_m": 90_000.0},
}


def by_hand(ds, level, given, whole):
    """Flight -> (time, altitude, gap) of each row, from the stored files alone."""

    def counts(row):
        height = row["altitude_m"] if row.get("altitude_plausible", True) else None
        low, high = given.get("altitude_min_m"), given.get("altitude_max_m")
        time = row["timestamp"]
        return (
            (low is None or (height is not None and height >= low))
            and (high is None or (height is not None and height <= high))
            and given.get("start", time) <= time <= given.get("end", time)
            and ("recurring" not in given or moment(60) <= time < moment(180))
            and ("where" not in given or row["flight_id"] in second)
        )

    second = {r["flight_id"] for r in table(ds.flights) if r["callsign"] == "BBB2"}
    stored = {}
    for name in ("raw", level):
        files = sorted(ds.path.glob(f"points/day=*/{name}.parquet"))
        rows = [row for file in files for row in pq.read_table(file, partitioning=None).to_pylist()]
        stored[name] = [row for row in rows if row.get("plausible", True)]
    flights = {row["flight_id"] for row in stored["raw"] if counts(row)}
    expected = {}
    for flight in flights:
        rows = [row for row in stored[level] if row["flight_id"] == flight]
        chosen = [n for n, row in enumerate(rows) if whole or counts(row)]
        expected[flight] = [
            (
                rows[n]["timestamp"],
                rows[n]["altitude_m"] if rows[n].get("altitude_plausible", True) else None,
                before is not None and (n != before + 1 or rows[n]["gap_before"]),
            )
            for before, n in zip([None, *chosen], chosen, strict=False)
        ]
    return expected


@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("level", ["raw", "5s", "30s"])
@pytest.mark.parametrize("name", SCOPES)
def test_flights_positions_and_gaps_as_found_by_hand(ds, tmp_path, name, level, whole):
    choice = {"scope": Scope(**SCOPES[name]), "level": level, "whole_flights": whole}
    vz.export(ds, tmp_path / "out", **choice)
    found = {row["flight_id"]: [] for row in pq.read_table(tmp_path / "out" / "flights.parquet").to_pylist()}
    counted = pq.read_table(tmp_path / "out" / "flights.parquet")["n_points_exported"].to_pylist()
    rows = pq.read_table(tmp_path / "out" / "points.parquet").to_pylist()
    for row in rows:
        found[row["flight_id"]].append((row["timestamp"], row["altitude_m"], row["gap_before"]))
    assert found == by_hand(ds, level, SCOPES[name], whole)
    assert counted == [len(found[flight]) for flight in sorted(found)]
    assert rows == sorted(rows, key=lambda row: (row["flight_id"], row["timestamp"]))
    preview = exports.preview(ds, **choice)
    assert (preview.flights, preview.rows) == (len(found), len(rows))


def test_a_climb_through_a_band_is_not_joined_by_a_line(ds, tmp_path):
    vz.export(
        ds, tmp_path / "out", scope=Scope(where="callsign = 'BBB2'", altitude_max_m=2000), format="geojson"
    )
    (feature,) = json.loads((tmp_path / "out" / "flights.geojson").read_text())["features"]
    up, down = feature["geometry"]["coordinates"]
    assert up[-1][2] == down[0][2] == 2000
    assert "Positions without an altitude" in (tmp_path / "out" / "README.txt").read_text()


def test_impossible_positions_only_on_request(ds, tmp_path):
    scope = Scope(where="callsign = 'AAA1'")
    vz.export(ds, tmp_path / "usual", scope=scope)
    vz.export(ds, tmp_path / "all", scope=scope, implausible=True)
    usual, everything = (pq.read_table(tmp_path / name / "points.parquet") for name in ("usual", "all"))
    assert (len(usual), len(everything)) == (600, 601)
    assert "plausible" not in usual.column_names
    assert [row["altitude_m"] for row in usual.to_pylist() if not row["altitude_plausible"]] == [None]
    assert [row["altitude_m"] for row in everything.to_pylist() if not row["altitude_plausible"]] == [40_000]
    (wrong,) = [row for row in everything.to_pylist() if not row["plausible"]]
    assert wrong["timestamp"] == moment(300.123456) and wrong["gap_before"]
    assert "NO AIRCRAFT" in (tmp_path / "all" / "README.txt").read_text()


def test_positions_are_the_same_whatever_the_size_of_a_chunk(ds, tmp_path, monkeypatch):
    vz.export(ds, tmp_path / "one")
    monkeypatch.setattr("visualizair.exports.rows.CHUNK_ROWS", 100)
    seen = []
    vz.export(ds, tmp_path / "many", progress=lambda fraction, text: seen.append(fraction))
    vz.export(ds, tmp_path / "text", format="csv")
    one, many = (pq.read_table(tmp_path / name / "points.parquet") for name in ("one", "many"))
    assert many.equals(one)
    assert [row["timestamp"] for row in read(tmp_path / "text" / "points.csv")] == [
        f"{value:%Y-%m-%dT%H:%M:%S.%fZ}" for value in one["timestamp"].to_pylist()
    ]
    assert seen == sorted(seen) and len(seen) > 5 and seen[-1] == 1


def test_only_flights(ds, tmp_path):
    files = vz.export(ds, tmp_path / "out", points=False, format="csv", scope=Scope(where="kind = 'ground'"))
    assert [file.name for file in files] == ["README.txt", "about.json", "flights.csv"]
    (flight,) = read(tmp_path / "out" / "flights.csv")
    assert flight["icao24"] == "cc0003" and "n_points_exported" not in flight
    assert "1 flights" in (tmp_path / "out" / "README.txt").read_text().replace("1 flight,", "1 flights,")
    assert exports.preview(ds, points=False).rows == 0


# --- CSV --------------------------------------------------------------------------------------------------------


def test_csv_is_plain_and_runs_no_formula(ds, tmp_path):
    vz.export(ds, tmp_path / "out", format="csv")
    text = (tmp_path / "out" / "points.csv").read_bytes()
    assert b"\r" not in text and not text.startswith(b"\xef\xbb\xbf")
    rows = read(tmp_path / "out" / "points.csv")
    assert rows[0]["timestamp"] == "2026-05-01T10:00:00.000000Z"
    first = [row for row in rows if row["callsign"] == "AAA1"]
    assert first[0]["timestamp"] == "2026-05-01T10:00:00.123456Z"
    assert [row["note"] for row in first[:4]] == ["007", "'=1+1", "''=2", None]
    assert first[0]["altitude_m"] == "11277.6" and first[0]["vertical_rate_ms"] == "-0.32512"
    assert {row["rules"] for row in rows} == {"IFR", "'+VFR", None}


def test_the_readme_of_csv_says_how_addresses_stay_addresses(ds, tmp_path):
    for points, file in ((True, "points.csv"), (False, "flights.csv")):
        vz.export(ds, tmp_path / file, format="csv", points=points)
        readme = (tmp_path / file / "README.txt").read_text()
        assert f'\n- Python: pd.read_csv("{file}", dtype={{"icao24": str,' in readme  # not cut by a new line
        assert f'\n- R: t <- "character"; read.csv("{file}", colClasses = c(icao24=t,' in readme
        assert "squawk=t))\n" in readme and "Data > From Text/CSV" in readme


def test_flights_that_a_filter_of_the_page_has_chosen(ds, tmp_path):
    vz.export(ds, tmp_path / "page", points=False, scope=Scope(flights=[1, 2]), filters=["Through Test Box"])
    vz.export(ds, tmp_path / "own", points=False, scope=Scope(flights=[1, 2]))
    page, own = ((tmp_path / name / "README.txt").read_text() for name in ("page", "own"))
    assert "Filters: Through Test Box." in page
    assert "Filters: flights chosen one by one: 2." in own


# --- Imported again ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("format", ["parquet", "csv"])
def test_the_way_back(ds, tmp_path, format):
    vz.export(ds, tmp_path / "out", format=format)
    assert vz.inspect(tmp_path / "out").ready
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    before, after = (
        table(
            d.sql(
                "SELECT f.track_key, p.* FROM points p JOIN flights f USING (flight_id) ORDER BY 1, timestamp"
            )
        )
        for d in (ds, again)
    )
    before = [row for row in before if row["plausible"]]
    assert len(before) == len(after)
    for one, two in zip(before, after, strict=True):
        if not one["altitude_plausible"]:
            one["altitude_m"] = one["geoaltitude_m"] = None
        for name in (
            "track_key",
            "flight_id",
            "timestamp",
            "latitude",
            "longitude",
            "gap_before",
            "note",
            *SI,
        ):
            assert one[name] == two[name], name
        assert one["position_age_s"] == two["position_age_s"]
    same = 'flight_id, track_key, icao24, callsign, registration, typecode, start, "end", kind, origin, destination, rules, number'
    query = f"SELECT {same}, start_reason, end_reason FROM flights ORDER BY flight_id"
    assert table(ds.sql(query)) == table(again.sql(query))
    assert again.manifest["extra_columns"] == ds.manifest["extra_columns"]
    (source,) = again.manifest["sources"]
    assert source["name"] == "adsb.example"
    assert source["licence"]["name"] == "ODbL-1.0" and source["licence"]["redistributable"] is True
    assert exports.terms(again).sentences == exports.terms(ds).sentences


@pytest.mark.parametrize("format", ["parquet", "csv"])
def test_wrong_positions_make_no_gaps_on_the_way_back(ds, tmp_path, format):
    vz.export(ds, tmp_path / "out", format=format, implausible=True)
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    assert again.manifest["rows"] == ds.manifest["rows"]
    for view in ("points", "points_5s", "points_30s"):
        query = f"SELECT flight_id, timestamp, gap_before, dt_s FROM {view} ORDER BY ALL"
        assert again.sql(query).fetchall() == ds.sql(query).fetchall(), view


def test_extra_columns_of_every_kind_survive_csv(tmp_path):
    """Times as pandas writes them, words that others use for a missing value, and names that a spreadsheet would run."""
    noon = 1_783_684_800_123_456_789
    rows = track("aa0001", seconds=100) + track("bb0002", seconds=100, lat=48)
    words = ["NULL", "null", "None", "nan", "NaN", "\\N", "", None, "'NULL"]
    count = len(rows)
    extra = {
        "with_zone": pa.array([noon] * count, pa.timestamp("ns", "UTC")),
        "without_zone": pa.array([noon] * count, pa.timestamp("ns")),
        "micro": pa.array([noon // 1000] * count, pa.timestamp("us")),
        "clock": pa.array([dt.time(6, 30)] * count),
        "word": pa.array([words[n % len(words)] for n in range(count)]),
        "ratio": pa.array([float("nan") if n % 2 else 0.5 for n in range(count)]),
        "=1+1": pa.array(range(count)),
        "'+x": pa.array(["constant"] * count),
    }
    file = write_points(tmp_path / "in" / "day.synthetic", rows)
    table_ = pq.read_table(file)
    for name, values in extra.items():
        table_ = table_.append_column(name, values)
    pq.write_table(table_, file)
    ds = vz.import_tracks(file, tmp_path / "dataset")
    vz.export(ds, tmp_path / "out", format="csv")
    header, first = (tmp_path / "out" / "points.csv").read_text().splitlines()[:2]
    assert ",'=1+1" in header and ",''+x" in header
    noon = "2026-07-10T12:00:00.123456"
    assert {f"{noon}789Z", f"{noon}789", noon} <= set(first.split(","))
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    assert again.manifest["extra_columns"] == ds.manifest["extra_columns"]
    names = ", ".join(f'"{name}"' for name in extra)
    query = f"SELECT flight_id, timestamp, {names} FROM points JOIN flights USING (flight_id) ORDER BY 1, 2"
    assert repr(again.sql(query).fetchall()) == repr(ds.sql(query).fetchall())  # nan is not equal to nan
    assert vz.export(ds, tmp_path / "map", format="geojson")


def test_the_edge_of_the_area_is_known_after_the_way_back(tmp_path):
    """Nothing else than the options of the first import says that these flights went on."""
    rows = [row for n in range(3) for row in track(f"aa000{n}", lat=50 + n / 10, lon=10 + n)]
    file = write_points(tmp_path / "in" / "day.synthetic", rows)
    area = (5.0, 49.0, 15.0, 50.4)
    ds = vz.import_tracks(
        file, tmp_path / "ds", area=dict(zip(("west", "south", "east", "north"), area, strict=True))
    )
    query = "SELECT track_key, start_reason, end_reason FROM flights ORDER BY 1"
    assert "area_edge" in {row[2] for row in ds.sql(query).fetchall()}
    for number in range(2):
        vz.export(ds, tmp_path / f"out {number}", format="csv")
        again = vz.import_tracks(tmp_path / f"out {number}", tmp_path / f"again {number}")
        assert again.sql(query).fetchall() == ds.sql(query).fetchall()
        ds = again


@pytest.mark.parametrize("format", ["parquet", "csv"])
def test_holes_made_by_filters_are_still_there_after_the_way_back(ds, tmp_path, format):
    vz.export(
        ds, tmp_path / "out", format=format, scope=Scope(where="callsign = 'BBB2'", altitude_max_m=3950)
    )
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    ((flights,),) = again.sql("SELECT count(*) FROM flights").fetchall()
    gaps = again.sql("SELECT count(*) FROM points WHERE gap_before").fetchall()
    assert flights == 1 and gaps == [(1,)]
    assert again.sql("SELECT origin FROM flights").fetchall() == [(None,)]


def test_a_flight_that_filters_cut_in_two_comes_back_as_one(tmp_path):
    rows = track("aa0001", seconds=9 * 3600, step=60, speed=100.0, lat=20.0)
    ds = vz.import_tracks(write_points(tmp_path / "in" / "day.synthetic", rows), tmp_path / "dataset")
    vz.export(ds, tmp_path / "out", scope=Scope(recurring=vz.Recurring(None, "18:00", "11:00")))
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    assert again.sql("SELECT count(*), max(duration_s) FROM flights").fetchall() == [(1, 9 * 3600)]
    assert again.sql("SELECT count(*) FROM points WHERE gap_before").fetchall() == [(1,)]


def test_what_only_looks_like_a_repeated_position_is_not_lost(tmp_path):
    """A slow helicopter comes back to the place of an earlier position, and the filter takes away what was between."""
    rows = track("aa0001", seconds=100, speed=5.0, altitude=100.0)
    rows[50] |= {"latitude": rows[48]["latitude"], "altitude_m": 100.0}
    rows[49]["altitude_m"] = 130.0
    ds = vz.import_tracks(write_points(tmp_path / "in" / "day.synthetic", rows), tmp_path / "dataset")
    vz.export(ds, tmp_path / "out", scope=Scope(altitude_max_m=120))
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    assert again.manifest["rows"]["raw"] == 100


@pytest.mark.parametrize("format", ["parquet", "csv"])
def test_the_way_back_without_addresses(tmp_path, format):
    """Tracks with another key. Two of them share an address, which must not make one of them."""
    rows = (
        track("Glider 1", icao24=None)
        + track("=2", icao24="aa0001", lat=50)
        + track("3", icao24="aa0001", lat=47)
    )
    ds = vz.import_tracks(write_points(tmp_path / "in" / "day.synthetic", rows), tmp_path / "dataset")
    vz.export(ds, tmp_path / "out", format=format)
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    query = "SELECT track_key, icao24, n_points_raw FROM flights ORDER BY 1"
    assert again.sql(query).fetchall() == ds.sql(query).fetchall()
    assert again.sql(query).fetchall()[0] == ("3", "aa0001", 601)


def test_without_about_json_the_licence_is_unknown_and_somebody_says_so(ds, tmp_path):
    vz.export(ds, tmp_path / "out")
    alone = tmp_path / "alone"
    alone.mkdir()
    (tmp_path / "out" / "points.parquet").rename(alone / "points.parquet")
    found = vz.inspect(alone)
    assert found.ready and found.licence is None
    assert any("about.json" in note for note in found.notes)


def test_an_export_without_positions_cannot_come_back(ds, tmp_path):
    vz.export(ds, tmp_path / "out", format="geojson")
    with pytest.raises(ReaderError, match="without a table of positions"):
        vz.inspect(tmp_path / "out")


def test_other_columns_named_by_the_user_are_measured_as_always(ds, tmp_path):
    vz.export(ds, tmp_path / "out")
    found = vz.inspect(tmp_path / "out", columns={"altitude": "geoaltitude_m"}, units={"altitude": "m"})
    assert "set by you" in next(column.evidence for column in found.columns if column.role == "altitude")


def test_about_json_of_a_stranger_does_no_harm():
    columns = [
        {"name": "a", "type": "BIGINT"},
        {"name": "b", "type": "BIGINT); DROP TABLE x; --"},
        {"name": 3},
        7,
    ]
    assert types_of({"files": [{"name": "points.csv", "columns": columns}, None]}, "points.csv") == {
        "a": "BIGINT"
    }
    assert types_of({"files": 3}, "points.csv") == {}
    assert origins_of({"sources": "x"}) == []
    assert origins_of({"sources": [{"name": 3, "licence": {"name": ["x"]}}, 7]}) == [Origin()]
    (origin,) = origins_of({"sources": [{"name": "X", "licence": {"name": "Y", "redistributable": "yes"}}]})
    assert origin == Origin("X", Licence("Y"))


# --- Source and licence -----------------------------------------------------------------------------------------

CLOSED = Licence("Research only", "Somebody (2020)", "https://example.org", redistributable=False)
OPEN = Licence("ODbL-1.0", "Contains information from X", "", redistributable=True)


def with_sources(ds, *sources):
    ds = vz.open(ds.path)
    entries = [
        {"name": name, "licence": licence and dict(vars(licence)), "files": [{"path": "/home/me/secret"}]}
        for name, licence in sources
    ]
    ds.manifest = {**ds.manifest, "sources": entries}
    return ds


@pytest.mark.parametrize(
    "sources, allowed, first",
    [
        ([("X", OPEN)], True, "may be passed on"),
        ([("X", Licence("CC0-1.0"))], True, "may be passed on"),
        ([("X", Licence("CC BY 4.0"))], True, "may be passed on"),
        ([("X", Licence("CC BY-NC 4.0"))], None, "NOBODY HAS SAID"),
        ([("X", Licence("my own words"))], None, "NOBODY HAS SAID"),
        ([(None, None)], None, "NOBODY HAS SAID"),
        ([("X", CLOSED)], False, "DO NOT PASS THIS DATA ON. The terms of X"),
        ([("X", OPEN), ("Y", CLOSED)], False, "The terms of Y do not allow it. This holds for the whole"),
        ([("X", OPEN), ("Y", None)], None, "NOBODY HAS SAID"),
    ],
)
def test_the_strictest_licence_counts_and_stands_first(ds, tmp_path, sources, allowed, first):
    ds = with_sources(ds, *sources)
    vz.export(ds, tmp_path / "out", format="csv", level="30s")
    readme = (tmp_path / "out" / "README.txt").read_text()
    about = json.loads((tmp_path / "out" / "about.json").read_text())
    assert first in " ".join(readme.split("\n\n")[0].split())
    assert about["redistributable"] is allowed
    assert [source["name"] for source in about["sources"]] == [name for name, _ in sources]
    for name, licence in sources:
        assert (name or "unknown") in readme and (licence is None or licence.name in readme)
    inspection = vz.inspect(tmp_path / "out")
    assert (inspection.licence.redistributable if inspection.licence else None) is allowed
    assert "/home/me" not in readme + json.dumps(about) and str(ds.path.parent) not in readme + json.dumps(
        about
    )


def test_several_sources_in_one_recording(tmp_path):
    """Two exports from different places are imported together, and that recording is exported and imported again."""
    for name, licence in (("one", "ODbL-1.0"), ("two", "all rights reserved")):
        rows = track(f"aa000{len(licence) % 7}", lat=50 + len(licence) % 7)
        file = write_points(tmp_path / f"{name} in" / "day.synthetic", rows)
        ds = vz.import_tracks(file, tmp_path / f"{name} ds", licence=licence, source_name=name)
        vz.export(ds, tmp_path / name)
    both = vz.import_tracks([tmp_path / "one", tmp_path / "two"], tmp_path / "both")
    terms = exports.terms(both)
    assert [source["licence"]["name"] for source in terms.sources] == ["ODbL-1.0", "all rights reserved"]
    assert terms.redistributable is None
    vz.export(both, tmp_path / "out")
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again").manifest
    assert again["counts"]["flights"]["total"] == 2
    (source,) = again["sources"]
    assert source["name"] == "one and two" and source["licence"]["redistributable"] is None
    assert "ODbL-1.0" in source["licence"]["name"] and "all rights reserved" in source["licence"]["name"]
    assert "one" in source["licence"]["attribution"]


@pytest.mark.parametrize(
    "sources",
    [
        [("X", CLOSED), (None, None)],
        [("X", Licence("CC0-1.0")), ("Y", OPEN)],
        [("X", Licence("CC0-1.0")), ("Y", CLOSED)],
        [("X", OPEN), ("Y", None)],
        [("X", CLOSED)],
    ],
)
def test_nothing_about_the_sources_is_lost_on_the_way_back(ds, tmp_path, sources):
    """Names, conditions and prohibitions stay with the source that they belong to."""
    ds = with_sources(ds, *sources)
    vz.export(ds, tmp_path / "out", level="30s")
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again")
    assert exports.terms(again) == exports.terms(ds)
    vz.export(again, tmp_path / "second", level="30s")
    third = vz.import_tracks(tmp_path / "second", tmp_path / "third")
    assert exports.terms(third) == exports.terms(ds)


def test_the_user_can_only_add_to_what_an_export_says(ds, tmp_path):
    vz.export(with_sources(ds, ("X", CLOSED), (None, None)), tmp_path / "out", level="30s")
    said = {"source_name": "Hamburg study", "licence": "CC0-1.0"}
    again = vz.import_tracks(tmp_path / "out", tmp_path / "again", **said)
    terms = exports.terms(again)
    assert terms.redistributable is False and "Hamburg study (X)" in terms.sentences[0]
    assert [(source["name"], source["licence"]["name"]) for source in terms.sources] == [
        ("Hamburg study (X)", "Research only"),
        ("Hamburg study", "CC0-1.0"),
    ]
    (source,) = again.manifest["sources"]
    assert source["name"] == "Hamburg study" and source["licence"]["redistributable"] is False
    assert any("is kept" in note and "Research only" in note for note in source["notes"])


def test_the_notice_that_adsb_lol_needs(ds):
    terms = exports.terms(with_sources(ds, ("adsb.lol", Licence("ODbL-1.0"))))
    assert (
        "Contains information from adsb.lol, which is made available here under the Open Database License"
        in terms.sentences[1]
    )
    assert terms.sources[0]["licence"]["url"].startswith("https://opendatacommons.org")


@pytest.mark.parametrize(
    "format, level", [("parquet", "raw"), ("csv", "5s"), ("geojson", "30s"), ("traffic", "raw")]
)
def test_every_column_is_explained(ds, tmp_path, format, level):
    out = tmp_path / "out"
    vz.export(
        ds, out, format=format, level=level, scope=Scope(altitude_max_m=3048), filters=["Runway\n23\x00 ", ""]
    )
    about, readme = json.loads((out / "about.json").read_text()), (out / "README.txt").read_text()
    for file in about["files"]:
        path = out / file["name"]
        if path.suffix == ".parquet":
            names = pq.read_schema(path).names
        elif path.suffix == ".csv":
            names = list(read(path)[0])
        else:
            names = list(json.loads(path.read_text())["features"][0]["properties"])
        assert [column["name"] for column in file["columns"]] == names
        for column in file["columns"]:
            of_source = column["name"] in ("note", "rules", "number")
            assert (column["meaning"] == "column of the source") is of_source, column["name"]
            assert f"\n{column['name']} " in readme
    assert "Filters: below 10,000 ft; Runway 23." in readme
    assert about["filters"] == ["Runway 23"] and about["scope"]["altitudeMax"] == 3048
    assert max(map(len, readme.splitlines())) <= 110


# --- GeoJSON and traffic ----------------------------------------------------------------------------------------


def test_geojson_as_the_standard_wants_it(ds, tmp_path):
    vz.export(ds, tmp_path / "out", format="geojson")
    content = json.loads((tmp_path / "out" / "flights.geojson").read_text(), parse_constant=pytest.fail)
    features = {
        feature["properties"]["callsign"] or feature["properties"]["icao24"]: feature
        for feature in content["features"]
    }
    assert len(content["features"]) == exports.preview(ds).flights
    for feature in features.values():
        shape = shapely.geometry.shape(feature["geometry"])
        assert shape.is_valid and not shape.is_empty and feature["type"] == "Feature"
        assert shape.bounds[0] >= -180 and shape.bounds[2] <= 180
        lines = shape.geoms if shape.geom_type == "MultiLineString" else [shape]
        assert all(
            abs(a[0] - b[0]) < 1 for line in lines for a, b in zip(line.coords, line.coords[1:], strict=False)
        )
    assert features["AAA1"]["geometry"]["type"] == "LineString"
    assert features["AAA1"]["geometry"]["coordinates"][0] == [10, 53, 11277.6]
    assert features["AAA1"]["properties"]["start"] == "2026-05-01T10:00:00.123456Z"
    assert len(features["BBB2"]["geometry"]["coordinates"]) == 2
    west, east = features["dd0004"]["geometry"]["coordinates"]
    assert west[-1][0] == 180 and east[0][0] == -180 and west[-1][1:] == east[0][1:]
    assert west[-2][1] < west[-1][1] < east[1][1]
    # On the ground nothing says how high it is.
    assert all(len(position) == 2 for position in features["cc0003"]["geometry"]["coordinates"])


def test_two_positions_exactly_on_the_180th_meridian():
    """180 and -180 are the same place, so there is no way between them that could be shared out."""
    positions = """
        SELECT 1 AS flight_id, make_timestamp(n * 1000000) AS timestamp, longitude::DOUBLE AS longitude,
            50.0 + n AS latitude, 100.0 AS altitude_m, false AS gap_before
        FROM (VALUES (0, 179.9), (1, 180), (2, -180), (3, -179.9)) AS t (n, longitude)"""
    _, type_, coordinates, _ = duckdb.sql(geometry_sql(positions)).fetchall()[0]
    west, east = json.loads(coordinates, parse_constant=pytest.fail)
    assert type_ == "MultiLineString" and west[-1] == [180, 51, 100] and east[0] == [-180, 51, 100]


def test_a_position_alone_is_a_point(ds, tmp_path):
    scope = Scope(start=moment(5), end=moment(5), where="callsign = 'BBB2'")
    vz.export(ds, tmp_path / "out", format="geojson", scope=scope)
    (feature,) = json.loads((tmp_path / "out" / "flights.geojson").read_text())["features"]
    assert feature["geometry"]["type"] == "Point" and feature["geometry"]["coordinates"][2] == 1050


def test_an_aircraft_that_stands_still_is_no_line(tmp_path):
    """Programs refuse a line without a length. What was left out is counted in README.txt."""
    stands = track("aa0001", 0, seconds=10, speed=0.0)
    waits = track("bb0002", 0, seconds=10, speed=0.0) + track("bb0002", 300, seconds=10, lat=53.2)
    file = write_points(tmp_path / "in" / "day.synthetic", stands + waits)
    ds = vz.import_tracks(file, tmp_path / "ds")
    vz.export(ds, tmp_path / "out", format="geojson")
    first, second = json.loads((tmp_path / "out" / "flights.geojson").read_text())["features"]
    assert first["geometry"]["type"] == "Point"
    assert second["geometry"]["type"] == "LineString"
    assert all(shapely.geometry.shape(feature["geometry"]).is_valid for feature in (first, second))
    assert "did not move" in " ".join((tmp_path / "out" / "README.txt").read_text().split())


def test_traffic_has_the_names_and_units_of_the_library(ds, tmp_path):
    vz.export(ds, tmp_path / "out", format="traffic", scope=Scope(where="callsign = 'AAA1'"))
    found = pq.read_table(tmp_path / "out" / "traffic.parquet")
    first = found.to_pylist()[0]
    assert first["flight_id"] == str(
        ds.sql("SELECT flight_id FROM flights WHERE callsign = 'AAA1'").fetchall()[0][0]
    )
    assert first["timestamp"] == moment(0.123456)
    assert (first["altitude"], first["vertical_rate"], first["onground"]) == (37_000, -64, False)
    assert first["groundspeed"] == pytest.approx(194.384, abs=1e-3)
    assert {"icao24", "callsign", "latitude", "longitude", "track", "squawk", "typecode"} <= set(
        found.column_names
    )
    with pytest.raises(ParameterError, match="no mark"):
        vz.export(ds, tmp_path / "other", format="traffic", implausible=True)
    # It can be imported like any other table, and about.json beside it says where it comes from.
    again = vz.inspect(tmp_path / "out")
    assert (again.source_name, again.licence.name) == ("adsb.example", "ODbL-1.0")
    assert not any("does not say where" in note for note in again.notes)


# --- Folders, errors, cancelling --------------------------------------------------------------------------------


def test_only_older_exports_are_replaced(ds, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / ".DS_Store").touch()  # macOS puts it into every folder that somebody has looked at
    vz.export(ds, out, points=False)  # an empty folder is as good as none
    with pytest.raises(ParameterError, match="already exists"):
        vz.export(ds, out, points=False)
    vz.export(ds, out, points=False, format="csv", overwrite=True)
    assert not (out / "flights.parquet").exists()
    other = tmp_path / "other"
    other.mkdir()
    (other / "thesis.txt").write_text("years of work")
    for folder in (other, ds.path):
        with pytest.raises(ParameterError, match="will not be replaced"):
            vz.export(ds, folder, points=False, overwrite=True)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other", "out"]


def test_what_somebody_has_put_into_an_older_export_is_not_lost(ds, tmp_path):
    out = tmp_path / "out"
    vz.export(ds, out, points=False)
    for name in (".DS_Store", "._flights.parquet"):
        (out / name).touch()
    vz.export(ds, out, points=False, overwrite=True)
    (out / "notes.txt").write_text("precious")
    with pytest.raises(ParameterError, match="would be lost: notes.txt"):
        vz.export(ds, out, points=False, overwrite=True)
    (out / "notes.txt").unlink()
    shutil.copytree(ds.path, out / "work" / "ds")
    with pytest.raises(ParameterError, match="dataset lies inside"):
        vz.export(out / "work" / "ds", out, points=False, overwrite=True)
    assert vz.open(out / "work" / "ds").version


@pytest.mark.parametrize("change", ["removed", "replaced"])
def test_a_recording_that_disappears_meanwhile(ds, tmp_path, change):
    copy = shutil.copytree(ds.path, tmp_path / "ds")

    def progress(fraction, text):
        if text.startswith("Writing") and copy.exists():
            if change == "removed":
                shutil.rmtree(copy)
            else:
                (copy / "manifest.json").touch()

    with pytest.raises(OSError, match="was removed or replaced during the export"):
        vz.export(copy, tmp_path / "out", format="csv", progress=progress)
    assert {path.name for path in tmp_path.iterdir()} <= {"ds"}


@pytest.mark.parametrize("format", exports.FORMATS)
def test_cancelling_leaves_nothing(ds, tmp_path, format):
    cancel = Cancel()

    def progress(fraction, text):
        if text.startswith("Writing"):
            cancel.cancel()

    with pytest.raises(Cancelled):
        vz.export(ds, tmp_path / "out", format=format, progress=progress, cancel=cancel)
    assert list(tmp_path.iterdir()) == []
    assert not [thread for thread in threading.enumerate() if thread.name.startswith("visualizair")]
    assert vz.export(ds, tmp_path / "out", format=format)  # the recording is as before


def test_a_full_disk_is_explained(ds, tmp_path, monkeypatch):
    def fail(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("visualizair.exports.files.ParquetFile.add", fail)
    with pytest.raises(OSError, match="is full. Nothing was written") as caught:
        vz.export(ds, tmp_path / "out")
    assert caught.value.errno == errno.ENOSPC
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "wrong, message",
    [
        ({"format": "xlsx"}, "format must be one of"),
        ({"level": "1s"}, "level must be one of"),
        ({"format": "geojson", "points": False}, "holds the tracks"),
        ({"implausible": True, "level": "5s"}, "only at the level raw"),
        ({"scope": {"start": 1}}, "must be a vz.Scope"),
        ({"scope": Scope(where="nonsense = 1")}, "cannot be used"),
    ],
)
def test_what_does_not_work_is_said(ds, tmp_path, wrong, message):
    with pytest.raises(ParameterError, match=message):
        vz.export(ds, tmp_path / "out", **wrong)
    assert list(tmp_path.iterdir()) == []


def test_the_limits_of_the_recording_are_put_back(ds, tmp_path):
    ds.sql("SET memory_limit = '300 MiB'")
    vz.export(ds, tmp_path / "out")
    assert ds.sql("SELECT current_setting('memory_limit')").fetchall() == [("300.0 MiB",)]


# --- Command line -----------------------------------------------------------------------------------------------


def test_the_command(ds, tmp_path, capsys):
    out = tmp_path / "out"
    flags = ["--format", "csv", "--level", "5s", "--altitude-max-ft", "9000", "--time", "12:00-12:30"]
    assert cli.main(["export", str(ds.path), "--out", str(out), *flags, "--zone", "Europe/Berlin"]) == 0
    printed = capsys.readouterr().out
    assert "points.csv" in printed and "may be passed on" in printed and "adsb.example" in printed
    readme = (out / "README.txt").read_text()
    assert "12:00 to 12:30 Europe/Berlin; below 9,000 ft" in readme
    assert cli.main(["export", str(ds.path), "--out", str(out)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert cli.main(["export", str(ds.path), "--out", str(out), "--overwrite", "--flights-only"]) == 0
    assert not (out / "points.parquet").exists()
    assert cli.main(["import", str(out), "--out", str(tmp_path / "again")]) == 2
    assert "without a table of positions" in capsys.readouterr().err
