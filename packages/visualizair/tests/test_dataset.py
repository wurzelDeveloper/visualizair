import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import T0, table, track

import visualizair as vz
from visualizair import airports

HOUR = 3600
MIDNIGHT = 14 * HOUR  # seconds after T0


@pytest.fixture
def ds(load):
    """A flight in the morning, one from 23:55 to 00:05, and one the next morning."""
    rows = track("aa", callsign="AAA1", vertical_rate_ms=5.08)
    rows += track("bb", start=MIDNIGHT - 300, lat=50.0)
    rows += track("cc", start=24 * HOUR, lat=47.0)
    rows[300]["latitude"] += 2
    return load(rows)


def count(relation):
    return relation.aggregate("count(*)").fetchall()[0][0]


def test_views_and_aviation_units(ds):
    row = table(ds.sql("SELECT * FROM points WHERE vertical_rate_ms IS NOT NULL LIMIT 1"))[0]
    assert row["altitude_ft"] == pytest.approx(3280.84, abs=0.01)
    assert row["groundspeed_kt"] == pytest.approx(194.384, abs=0.001)
    assert row["vertical_rate_fpm"] == pytest.approx(1000, abs=0.1)
    assert row["geoaltitude_ft"] is None
    for view in ("points_5s", "points_30s"):
        assert {"altitude_ft", "geoaltitude_ft", "groundspeed_kt", "vertical_rate_fpm"} < set(
            ds.sql(f"FROM {view}").columns
        )
    assert count(ds.sql("FROM coverage")) == 25


def test_flight_levels_are_whole_feet(load):
    """The files hold metres as numbers of 4 bytes. A flight level must not end up a little below itself, because
    ``floor(altitude_ft / 1000)`` would then put it into the band below."""
    rows = track(seconds=1100, step=20)
    for i, row in enumerate(rows):
        row["altitude_m"] = i * 1000 * 0.3048
    found = (
        load(rows)
        .sql("SELECT altitude_ft, floor(altitude_ft / 1000) FROM points ORDER BY timestamp")
        .fetchall()
    )
    assert found == [(1000 * i, i) for i in range(56)]


def test_sql_takes_parameters_and_joins(ds):
    found = ds.sql(
        "SELECT count(*) FROM points_5s JOIN flights USING (flight_id) WHERE callsign = $c", c="AAA1"
    )
    assert found.fetchall() == [(121,)]


def test_a_time_range_finds_flights_that_started_the_day_before(ds):
    midnight = T0 + dt.timedelta(seconds=MIDNIGHT)
    assert count(ds.points(start=midnight)) == 301 + 601
    assert count(ds.points(start=midnight, end=midnight + dt.timedelta(seconds=10))) == 10
    assert count(ds.points("30s", start="2026-05-02", end="2026-05-02T01:00")) == 11
    assert count(ds.points(end=T0)) == 0
    assert ds.points(end=T0).columns == ds.points().columns


def test_filters_by_area_and_flights(ds):
    ids = [row["flight_id"] for row in table(ds.flights.order("flight_id"))]
    assert count(ds.points(flights=ids[1:])) == 2 * 601
    assert count(ds.points(flights=[])) == 0
    assert count(ds.points("5s", area=(9, 46, 11, 51), flights=ids[:2])) == 121
    assert count(ds.points(area=vz.Area(west=170, south=0, east=-170, north=90))) == 0
    assert count(ds.points().filter("plausible")) == 3 * 601 - 1


def test_a_chunk_holds_the_drawable_points_of_the_flights_that_start_then(ds):
    day = dt.date(2026, 5, 1)
    assert ds.chunk(day, "raw").num_rows == 2 * 601 - 1
    evening = ds.chunk("2026-05-01", "5s", hour=23)
    assert evening.num_rows == 121
    assert evening["timestamp"][-1].as_py() == T0 + dt.timedelta(seconds=MIDNIGHT + 300)
    empty = ds.chunk(day, "30s", hour=3)
    assert (empty.num_rows, empty.schema) == (0, evening.schema)
    assert ds.chunk("2030-01-01", "raw").num_rows == 0


def test_days_can_be_given_as_dates(ds):
    day = dt.date(2026, 5, 2)
    assert count(ds.points(start=day)) == count(ds.points(start="2026-05-02")) == 301 + 601
    assert ds.chunk(dt.datetime(2026, 5, 1, 10), "5s").num_rows == ds.chunk("2026-05-01", "5s").num_rows


def test_own_files_can_be_joined(ds, tmp_path):
    (tmp_path / "mine.csv").write_text("track_key,rules\naa,VFR\nbb,IFR\n")
    found = ds.sql(
        f"SELECT rules FROM flights JOIN '{tmp_path / 'mine.csv'}' USING (track_key) ORDER BY rules"
    )
    assert found.fetchall() == [("IFR",), ("VFR",)]


def test_every_thread_has_the_views_and_functions(ds):
    query = """
        SELECT count(DISTINCT hex_cell(longitude, latitude, 14)),
            (SELECT count(*) FROM airports WHERE distance_m(latitude, longitude, 53.63, 9.99) < 3000)
        FROM points_5s"""
    here = ds.sql(query).fetchall()
    assert here[0][0] > 50 and here[0][1] >= 1
    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(lambda _: ds.sql(query).fetchall(), range(6))) == [here] * 6


def test_the_airports_are_read_only_when_they_are_used(ds, tmp_path, monkeypatch):
    """Opening is what a list of many datasets does, so it must not wait for a file that few queries need."""
    broken = tmp_path / "airports.parquet"
    broken.write_text("not a Parquet file")
    monkeypatch.setattr(airports, "FILE", broken)
    again = vz.open(ds.path)
    assert count(again.sql("FROM points_5s")) == count(ds.sql("FROM points_5s"))
    with pytest.raises(Exception, match="airports.parquet"):
        again.sql("FROM airports").fetchall()


def test_large_queries_leave_nothing_where_the_user_works(ds):
    folder = ds.sql("SELECT current_setting('temp_directory')").fetchall()[0][0]
    assert Path(folder).is_absolute() and "visualizair-" in folder
    assert folder != vz.open(ds.path).sql("SELECT current_setting('temp_directory')").fetchall()[0][0]


def test_mistakes_are_explained(ds, tmp_path):
    with pytest.raises(ValueError, match="raw, 5s, 30s"):
        ds.points("10s")
    with pytest.raises(ValueError, match="west, south, east, north"):
        ds.points(area=(1, 2, 3))
    with pytest.raises(ValueError, match="hour"):
        ds.chunk("2026-05-01", "raw", hour=24)
    with pytest.raises(vz.ReaderError, match="not a visualizair dataset"):
        vz.open(tmp_path)
    manifest = ds.path / "manifest.json"
    manifest.write_text(manifest.read_text().replace('"format_version": 1', '"format_version": 99'))
    with pytest.raises(vz.ReaderError, match="newer version"):
        vz.open(ds.path)


def test_other_tools_can_read_the_files(ds):
    import pyarrow.parquet as pq

    flights = pq.read_table(ds.path / "flights.parquet")
    assert flights["flight_id"].to_pylist() == sorted(flights["flight_id"].to_pylist())
    metadata = pq.read_metadata(ds.path / "points" / "day=2026-05-01" / "raw.parquet")
    assert metadata.row_group(0).column(0).compression == "ZSTD"
    assert repr(ds).startswith("Dataset(")
