"""The test kit for readers: the bundled ones pass, and each kind of mistake is found and named."""

import datetime as dt
import math
import warnings

import pyarrow as pa
import pytest
from test_readsb import archive_of, document, packed, point
from test_readsb import write as write_bytes
from test_tables import flights, renamed
from test_tables import write as write_table

from visualizair.model import FT, KT, POINT_SCHEMA
from visualizair.sources.base import InputColumn, Inspection, Question, TrackData
from visualizair.sources.readsb import ReadsbReader
from visualizair.sources.tables import TableReader
from visualizair.testing import check_reader

DEGREE = 1 / 111_195
START = dt.datetime(2026, 5, 1, 10, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def no_warnings():
    """A warning says that something could not be checked. The samples here must be good enough."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


# ---------------------------------------------------------------- the bundled readers


@pytest.mark.parametrize("name", ["day.csv", "day.parquet", "day.feather"])
def test_the_table_reader_passes(tmp_path, name):
    rows = flights()
    file = write_table(tmp_path / name, rows)
    assert check_reader(TableReader, file, rows=len(rows)) == []


def test_the_table_reader_counts_what_it_loses(tmp_path):
    rows = flights()
    for row in rows[10:300]:
        row["latitude"] = None
    file = write_table(tmp_path / "day.csv", rows)
    assert check_reader(TableReader, [file], rows=len(rows)) == []


def climbing(number: int) -> list:
    """A trace that climbs to the north, in the units of readsb: knots, feet, feet per minute."""
    points = []
    for t in range(0, 600, 5):
        altitude = round((3000 + 1920 * t / 60) / 25) * 25
        latitude = 1 + number + 300 * KT * t * DEGREE
        points.append(
            point(t, latitude, 1 + number, altitude, speed=300, track=0, rate=1920, geom=altitude + 200)
        )
    return points


def test_the_readsb_reader_passes(tmp_path):
    documents = [document(f"aaaa{number:02}", climbing(number)) for number in range(4)]
    archive = write_bytes(tmp_path / "day.tar", archive_of(*documents))
    assert check_reader(ReadsbReader, archive, rows=480) == []
    single = write_bytes(tmp_path / "trace_full_aaaa00.json", packed(documents[0]))
    assert check_reader(ReadsbReader(), single, rows=120) == []


# ---------------------------------------------------------------- mistakes


def sample_rows() -> list[dict]:
    """Four aircraft that climb to the north, turn round and descend, as points of the common model."""
    rows = []
    for number in range(4):
        speed, rate = 120.0 + 5 * number, 8.13 + number
        latitude, altitude = 50.0 + number, 1000.0
        for second in range(0, 1200, 5):
            up = second < 600
            rows.append(
                {
                    "track_key": f"3c000{number}",
                    "icao24": f"3c000{number}",
                    "timestamp": START + dt.timedelta(seconds=second),
                    "latitude": latitude,
                    "longitude": 9.0 + number / 10,
                    "altitude_m": altitude,
                    "geoaltitude_m": altitude + 60,
                    "groundspeed_ms": speed,
                    "vertical_rate_ms": rate if up else -rate,
                    "track": 0.0 if up else 180.0,
                    "on_ground": False,
                    "squawk": "1000",
                }
            )
            latitude += (1 if up else -1) * 5 * speed * DEGREE
            altitude += (1 if up else -1) * 5 * rate
    return rows


class GoodReader:
    """Leaves out what lies outside, reports it, and marks the cuts."""

    id = "good"
    title = "Good"

    def rows(self):
        return sample_rows()

    def inspect(self, con, inputs, options):
        if inputs[0].suffix != ".log":
            return None
        return Inspection("good", "test", list(inputs), [InputColumn("altitude", "alt", "m")])

    def read(self, inspection, options, ctx):
        kept, cut = [], set()
        for row in self.rows():
            if options.start and not options.start <= row["timestamp"] < options.end:
                ctx.count("outside_time", 1)
            elif options.area and not self.inside(row, options.area):
                ctx.count("outside_area", 1)
                cut.add(row["track_key"])
            else:
                kept.append({**row, "removed_before": row["track_key"] in cut})
                cut.discard(row["track_key"])
        ctx.progress(1.0, "done")
        return self.answer(kept)

    def inside(self, row, area):
        return area.south <= row["latitude"] <= area.north and area.west <= row["longitude"] <= area.east

    def answer(self, rows):
        names = [name for name in POINT_SCHEMA.names if rows and name in rows[0]]
        columns = {
            name: pa.array([row[name] for row in rows], POINT_SCHEMA.field(name).type) for name in names
        }
        return TrackData(pa.table(columns))


@pytest.fixture
def check(tmp_path):
    file = tmp_path / "sample.log"
    file.write_text("anything")
    return lambda reader, **options: check_reader(reader, file, **options)


def test_a_good_reader(check):
    assert check(GoodReader, rows=len(sample_rows())) == []


def eastward(row: dict) -> dict:
    """The same row for an aircraft that flies to the east and back instead of to the north."""
    start = math.floor(row["latitude"])
    longitude = 9 + (row["latitude"] - start) / math.cos(math.radians(start))
    return {**row, "latitude": float(start), "longitude": longitude, "track": row["track"] + 90}


def test_tracks_to_the_east_are_cut_too(check):
    def inside(self, row, area):
        return area.south <= row["latitude"] <= area.north and area.west <= row["longitude"]

    rows = [eastward(row) for row in sample_rows()]
    assert check(broken(rows=lambda self: rows), rows=len(rows)) == []
    # Delivering more than wanted is allowed, but then nothing is cut and nothing may be reported.
    assert check(broken(rows=lambda self: rows, inside=inside)) == []

    def shifted(self, row, area):
        return GoodReader.inside(self, {**row, "longitude": row["longitude"] + 0.1}, area)

    findings = check(broken(rows=lambda self: rows, inside=shifted))
    assert "rows inside it, but without the limit" in findings[0]


def changed(**changes):
    """The good reader with other values in the points."""

    class Changed(GoodReader):
        def rows(self):
            return [
                {**row, **{name: change(row) for name, change in changes.items()}} for row in sample_rows()
            ]

    return Changed


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"altitude_m": lambda row: row["altitude_m"] / FT}, "altitude_m must be in m, but the values look like ft"),
        ({"groundspeed_ms": lambda row: row["groundspeed_ms"] / KT}, "groundspeed_ms must be in m/s, but the values look like kt"),
        ({"groundspeed_ms": lambda row: row["groundspeed_ms"] * 3.6}, "look like km/h"),
        ({"vertical_rate_ms": lambda row: row["vertical_rate_ms"] / FT * 60}, "vertical_rate_ms must be in m/s"),
        ({"latitude": lambda row: None}, "latitude is unusable in 960 of 960 rows, for example a missing value"),
        ({"longitude": lambda row: row["longitude"] + 360}, "longitude is unusable in 960 of 960 rows"),
        ({"timestamp": lambda row: row["timestamp"].replace(year=1970)}, "timestamp is unusable"),
        ({"track_key": lambda row: "all"}, "Perhaps track_key does not tell the aircraft apart"),
        ({"track_key": lambda row: str(row["timestamp"]) + row["track_key"]}, "Every track_key has only one point"),
        ({"track": lambda row: math.radians(row["track"]) + 1}, "track does not fit the movement"),
        ({"track": lambda row: row["track"] - 180.5}, "track has unusual values in 960 of 960 rows"),
        ({"icao24": lambda row: row["icao24"].upper()}, "icao24 has unusual values in 960 of 960 rows, for example '3C000"),
        ({"squawk": lambda row: "700"}, "squawk has unusual values in 960 of 960 rows, for example '700'"),
    ],
)  # fmt: skip
def test_wrong_values_are_named(check, changes, message):
    findings = check(changed(**changes))
    assert any(message in finding for finding in findings), findings


def test_the_unit_is_measured_only_where_aircraft_move(check):
    with pytest.warns(UserWarning, match="The units of altitude_m, vertical_rate_ms could not be checked"):
        assert check(changed(altitude_m=lambda row: 1000.0, geoaltitude_m=lambda row: None, vertical_rate_ms=lambda row: 0.0)) == []  # fmt: skip


def broken(**methods):
    return type("Broken", (GoodReader,), methods)


def test_missing_rows_must_be_reported(check):
    fewer = broken(rows=lambda self: sample_rows()[:900])
    assert check(fewer, rows=960) == ["60 of 960 rows are missing, but only 0 were reported with ctx.count."]
    assert check(fewer) == []  # nobody can know
    assert "more than the 900" in check(GoodReader, rows=900)[0]


def test_a_filter_that_loses_rows_without_a_word(check):
    class Silent(GoodReader):
        def read(self, inspection, options, ctx):
            ctx.count = lambda name, number: None
            return super().read(inspection, options, ctx)

    area, time = check(Silent)
    assert area.startswith("With a limit of the area, read() left out") and "reported only 0" in area
    assert time.startswith("With a limit of the time, read() left out") and "reported only 0" in time


def test_a_filter_that_takes_too_much(check):
    def inside(self, row, area):
        return GoodReader.inside(self, row, area) and row["latitude"] < area.north - 0.5

    (finding,) = check(broken(inside=inside))
    assert "read() delivered" in finding and "rows inside it, but without the limit" in finding


def test_cuts_must_be_marked(check):
    def answer(self, rows):
        return GoodReader.answer(self, [{**row, "removed_before": None} for row in rows])

    (finding,) = check(broken(answer=answer))
    assert "tracks were cut without a mark" in finding


def test_mistakes_in_what_is_returned(check):
    def found(**methods):
        return " ".join(check(broken(**methods)))

    def inspection(**changes):
        def inspect(self, con, inputs, options):
            result = GoodReader.inspect(self, con, inputs, options)
            for name, value in changes.items():
                setattr(result or Inspection("", "", []), name, value)
            return result

        return inspect

    assert "needs id, title, inspect() and read()" in check(type("Empty", (), {}))[0]
    assert "does not recognise the sample" in found(inspect=lambda *_: None)
    assert "accepted a list of words" in found(
        inspect=lambda self, con, inputs, _: Inspection("good", "", list(inputs))
    )
    assert "at least one Path" in found(inspect=inspection(files=[]))
    assert "the id is 'good'" in found(inspect=inspection(reader="bad"))
    assert "there is no role 'height'" in found(inspect=inspection(columns=[InputColumn("height", "h", "m")]))
    assert "altitude has no unit" in found(inspect=inspection(columns=[InputColumn("altitude", "h")]))
    assert "announced the extras ['wake']" in found(inspect=inspection(extras=["wake"]))
    question = Question("units", "altitude", "Feet or metres?", ("ft", "m"))
    assert "Answer it with units={'altitude': ...}" in found(inspect=inspection(questions=[question]))
    assert "must return TrackData" in found(read=lambda *_: None)
    assert "delivered no rows" in found(read=lambda *_: TrackData(POINT_SCHEMA.empty_table()))

    def adding(**columns):
        def answer(self, rows):
            table = GoodReader.answer(self, rows).points
            for name, value in columns.items():
                values = pa.array([value] * len(table))
                known = name in table.column_names
                table = table.set_column(table.column_names.index(name), name, values) if known else table.append_column(name, values)  # fmt: skip
            return TrackData(table)

        return answer

    assert "Did you mean 'altitude_m'" in found(answer=adding(altitude_n=1.0))
    assert "The column latitude has the type VARCHAR, but must be double" in found(
        answer=adding(latitude="50")
    )
    assert "has the type TIMESTAMP, but must be" in found(answer=adding(timestamp=dt.datetime(2026, 1, 1)))

    def with_aircraft(table):
        return lambda self, rows: TrackData(GoodReader.answer(self, rows).points, aircraft=lambda: table)

    assert "unknown columns type" in found(
        answer=with_aircraft(pa.table({"track_key": ["3c0000"], "type": ["A320"]}))
    )
    assert "lacks track_key" in found(answer=with_aircraft(pa.table({"typecode": ["A320"]})))
    assert "1 values of track_key that no point has" in found(
        answer=with_aircraft(pa.table({"track_key": ["3C0000"]}))
    )


def test_errors_of_the_reader_come_through(check):
    def read(self, inspection, options, ctx):
        raise RuntimeError("my mistake")

    with pytest.raises(RuntimeError, match="my mistake"):
        check(broken(read=read))


def test_units_of_the_table_reader_are_checked_too(tmp_path):
    """The kit measures by itself: a wrong answer of the user goes through the reader and is found in the points."""
    file = write_table(tmp_path / "day.csv", renamed(flights(smooth=True), {}))
    findings = check_reader(TableReader, file, units={"altitude": "m"})
    assert any("altitude_m must be in m, but the values look like ft" in finding for finding in findings)
