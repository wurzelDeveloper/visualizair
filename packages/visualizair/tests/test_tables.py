"""The table reader on small synthetic files. No real data."""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import math
import pickle
import zipfile
from collections import Counter
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.feather as feather
import pyarrow.parquet as pq
import pytest
from conftest import possible

import visualizair as vz
from visualizair.model import FT, FT_MIN, KT, POINT_SCHEMA
from visualizair.sources.base import ImportOptions, ReadContext, ReaderError
from visualizair.sources.profiles import UNIT_ROLES
from visualizair.sources.tables import TableReader
from visualizair.sources.tables.files import STATE_VECTOR_COLUMNS

T0 = 1_782_900_000  # 2026-07-01 10:00:00 UTC, a full hour

STATE_VECTORS = {
    "time": "time",
    "position_time": "lastposupdate",
    "icao24": "icao24",
    "latitude": "lat",
    "longitude": "lon",
    "altitude": "baroaltitude",
    "geoaltitude": "geoaltitude",
    "groundspeed": "velocity",
    "vertical_rate": "vertrate",
    "track": "heading",
    "on_ground": "onground",
    "callsign": "callsign",
    "squawk": "squawk",
}
TRAFFIC = {
    "time": "timestamp",
    "position_time": "last_position",
    "icao24": "icao24",
    "latitude": "latitude",
    "longitude": "longitude",
    "altitude": "altitude",
    "geoaltitude": "geoaltitude",
    "groundspeed": "groundspeed",
    "vertical_rate": "vertical_rate",
    "track": "track",
    "on_ground": "onground",
    "callsign": "callsign",
    "squawk": "squawk",
}


def flights(
    aircraft: int = 4, seconds: int = 400, *, si: bool = False, smooth: bool = False, first: int = 0, start=T0
):
    """Rows of aircraft that climb away to the north, in transponder steps unless smoothed; ft, kt, ft/min or SI."""
    rows = []
    for number in range(first, first + aircraft):
        speed_kt, rate = 240 + 7.3 * number, 1280 + 64 * number
        for second in range(seconds):
            altitude = 3000 + 500 * number + rate * second / 60
            if smooth:
                altitude += 40 * math.sin(second / 50)
            else:
                altitude = round(altitude / 25) * 25
            rows.append(
                {
                    "time": start + second,
                    "position_time": start + second - 0.25,
                    "icao24": f"3c{number:04x}",
                    "latitude": 50 + number / 10 + speed_kt * KT * second / 111_195,
                    "longitude": 9.0 + number / 10,
                    "altitude": altitude * (FT if si else 1),
                    "geoaltitude": (altitude + 200) * (FT if si else 1),
                    "groundspeed": speed_kt * (KT if si else 1),
                    "vertical_rate": (rate + (0 if smooth else 64 * (second % 2))) * (FT_MIN if si else 1),
                    "track": 0.0,
                    "on_ground": False,
                    "callsign": f"TST{number}  ",
                    "squawk": f"{number + 1:04d}",
                }
            )
    return rows


def renamed(rows: list[dict], names: dict[str, str]) -> list[dict]:
    return [
        {names.get(name, name): value for name, value in row.items() if names.get(name, name)} for row in rows
    ]


def write(path: Path, rows: list[dict]) -> Path:
    """Write rows in the format the suffix names."""
    names = list(dict.fromkeys(name for row in rows for name in row))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix in (".csv", ".gz"):
        with (
            gzip.open(path, "wt", newline="", encoding="utf-8")
            if path.suffix == ".gz"
            else path.open("w", newline="", encoding="utf-8") as file
        ):
            writer = csv.DictWriter(file, names)
            writer.writeheader()
            writer.writerows(rows)
        return path
    table = pa.table({name: [row.get(name) for row in rows] for name in names})
    if path.suffix == ".feather":
        feather.write_feather(table, path)
    else:
        pq.write_table(table, path)
    return path


@pytest.fixture
def con():
    with duckdb.connect() as connection:
        connection.execute("SET TimeZone = 'UTC'")
        yield connection


@pytest.fixture
def inspect(con):
    def run(*paths, **options):
        return TableReader().inspect(con, [Path(path) for path in paths], ImportOptions(**options))

    return run


@pytest.fixture
def read(con, inspect, tmp_path):
    """Inspect and read; return the rows sorted by track and time, and what was reported as lost."""

    def run(*paths, **options):
        inspection = inspect(*paths, **options)
        assert inspection.ready, inspection.questions
        scratch = tmp_path / "scratch"
        scratch.mkdir(exist_ok=True)
        counts = Counter()
        run.notes = []
        context = ReadContext(
            con, scratch, 2, lambda name, n: counts.update({name: n}), lambda *_: None, run.notes.append
        )
        run.data = TableReader().read(inspection, ImportOptions(**options), context)
        table = run.data.points.order("track_key, timestamp").to_arrow_table()
        assert set(table.column_names) <= set(POINT_SCHEMA.names) | set(run.data.extras)
        for field in POINT_SCHEMA:
            if (
                field.name in table.column_names and field.name != "timestamp"
            ):  # shown in the zone of the connection
                assert table.schema.field(field.name).type == field.type, field.name
        return table.to_pylist(), counts

    return run


def units(inspection) -> dict[str, str | None]:
    return {
        column.role: column.unit for column in inspection.columns if column.role in UNIT_ROLES and column.unit
    }


def text(inspection) -> str:
    return "\n".join(inspection.notes)


AVIATION = {"altitude": "ft", "geoaltitude": "ft", "groundspeed": "kt", "vertical_rate": "ft/min"}
SI = {"altitude": "m", "geoaltitude": "m", "groundspeed": "m/s", "vertical_rate": "m/s"}


# --- Layouts ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("suffix", [".csv", ".csv.gz", ".parquet", ".feather"])
@pytest.mark.parametrize(
    ("names", "si", "variant", "expected"),
    [
        (STATE_VECTORS, True, "opensky-state-vectors", SI),
        (TRAFFIC, False, "opensky-traffic", AVIATION),
        (TRAFFIC, True, "opensky-traffic", SI),
    ],
)
def test_same_result_for_every_layout_and_format(
    tmp_path, read, inspect, suffix, names, si, variant, expected
):
    file = write(tmp_path / f"day{suffix}", renamed(flights(si=si), names))
    inspection = inspect(file)
    assert inspection.variant == variant
    assert units(inspection) == expected
    assert inspection.licence.redistributable is False and "Schäfer" in inspection.licence.attribution

    rows, counts = read(file)
    assert len(rows) == 1600 and not counts
    row = rows[401]
    assert row["track_key"] == row["icao24"] == "3c0001"
    assert row["timestamp"] == dt.datetime.fromtimestamp(T0 + 0.75, dt.UTC)
    assert row["position_age_s"] == pytest.approx(0.25)
    assert row["altitude_m"] == pytest.approx(3525 * FT)
    assert row["geoaltitude_m"] == pytest.approx(3725 * FT)
    assert row["groundspeed_ms"] == pytest.approx(247.3 * KT)
    assert row["vertical_rate_ms"] == pytest.approx(1408 * FT_MIN)
    assert (row["callsign"], row["squawk"], row["on_ground"]) == ("TST1", "0002", False)


def test_names_are_compared_without_case(tmp_path, inspect):
    names = {
        **STATE_VECTORS,
        "altitude": "baroAltitude",
        "position_time": "lastPosUpdate",
        "on_ground": "onGround",
    }
    inspection = inspect(write(tmp_path / "a.parquet", renamed(flights(si=True), names)))
    assert inspection.variant == "opensky-state-vectors" and units(inspection) == SI


def test_rebuild_with_mixed_units(tmp_path, read, inspect):
    names = {**TRAFFIC, "groundspeed": "velocity", "position_time": "mintime"}
    rows = renamed(flights(), names)
    for row in rows:
        row["velocity"] *= KT
        row["vertical_rate"] *= FT_MIN
        row["geominurbaro"] = None
    file = write(tmp_path / "rebuild.csv", rows)
    inspection = inspect(file)
    assert inspection.variant == "opensky-rebuild"
    assert units(inspection) == {"altitude": "ft", "groundspeed": "m/s", "vertical_rate": "m/s"}
    assert "geoaltitude' is left out" in text(inspection)
    assert "geoaltitude_m" not in read(file)[0][0]


def test_table_without_speed_is_accepted(tmp_path, read, inspect):
    keep = ("time", "icao24", "latitude", "longitude")
    file = write(tmp_path / "mlat.csv", [{name: row[name] for name in keep} for row in flights()])
    assert inspect(file).variant == "generic"
    assert inspect(file).licence is None
    rows, _ = read(file)
    assert len(rows) == 1600 and "position_age_s" not in rows[0]


def test_the_unit_of_a_time_as_a_number_is_a_unit_and_no_reason(tmp_path, inspect):
    file = write(tmp_path / "a.parquet", flights())
    (time,) = [column for column in inspect(file).columns if column.role == "time"]
    assert (time.unit, time.evidence) == ("s", "counted from 1970")


def test_unit_in_the_column_name_is_used(tmp_path, inspect):
    names = {"altitude": "altitude_m", "groundspeed": "groundspeed_ms", "vertical_rate": "vertical_rate_ms"}
    inspection = inspect(
        write(tmp_path / "own.parquet", renamed(flights(aircraft=1, seconds=10, si=True), names))
    )
    assert {role: unit for role, unit in units(inspection).items() if role != "geoaltitude"} == {
        "altitude": "m",
        "groundspeed": "m/s",
        "vertical_rate": "m/s",
    }


def test_named_source_and_licence(tmp_path, inspect):
    """Column names do not prove an origin, so what the user says about it wins."""
    file = write(tmp_path / "a.parquet", [{**row, "hour": 1} for row in renamed(flights(), TRAFFIC)])
    assert "do not prove it" in text(inspect(file)) and "repeat things: hour." in text(inspect(file))
    assert inspect(file, source_name="OpenSky Network").licence.redistributable is False
    assert inspect(file, source_name="My receiver").licence is None
    assert inspect(file, licence="CC BY 4.0").licence.name == "CC BY 4.0"

    unknown = write(tmp_path / "b.csv", flights())
    assert "does not say where the data comes from" in text(inspect(unknown))
    assert "does not say where" not in text(inspect(unknown, source_name="My receiver"))


def test_own_profile_by_path(tmp_path, read, inspect):
    profile = tmp_path / "radar.toml"
    profile.write_text(
        'title = "Radar log"\nsource_name = "My radar"\n[match]\ncolumns = ["Zeit", "Höhe"]\n[columns]\ntime = "Zeit"\n'
        'icao24 = "adr"\nlatitude = "y"\nlongitude = "x"\naltitude = {column = "Höhe", unit = "ft"}\n',
        encoding="utf-8",
    )
    names = {"time": "Zeit", "icao24": "adr", "latitude": "y", "longitude": "x", "altitude": "Höhe"}
    file = write(tmp_path / "log.csv", renamed(flights(), names))
    inspection = inspect(file, profile=str(profile))
    assert (inspection.variant, inspection.source_name) == ("radar", "My radar")
    assert read(file, profile=str(profile))[0][0]["altitude_m"] == pytest.approx(3000 * FT)

    for encoding, message in (
        ("utf-8-sig", None),
        ("utf-16", "is not saved as UTF-8"),
    ):  # as editors of Windows do
        other = tmp_path / encoding / "radar.toml"
        other.parent.mkdir()
        other.write_text(profile.read_text(encoding="utf-8"), encoding=encoding)
        if message is None:
            assert inspect(file, profile=str(other)).variant == "radar"
        else:
            with pytest.raises(ReaderError, match=message):
                inspect(file, profile=str(other))

    with profile.open("a", encoding="utf-8") as out:
        out.write('callsign = ["Rufzeichn", "cs"]\n')
    assert "Columns of the profile that no file has: callsign (Rufzeichn or cs)." in text(
        inspect(file, profile=profile)
    )

    other = write(tmp_path / "other.csv", flights())
    with pytest.raises(ReaderError, match="does not fit the profile radar: it needs the columns Zeit, Höhe"):
        inspect(other, profile=str(profile))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("title = ", "not valid TOML"),
        ('title = "x"\n[match]\ncolumns = []\n[columns]\nheight = "a"', "unknown role 'height'"),
        (
            'title = "x"\n[match]\ncolumns = []\n[columns]\naltitude = {column = "a", unit = "kt/h"}',
            "unit 'kt/h'; possible are: m, ft, km",
        ),
    ],
)
def test_bad_profile_is_explained(tmp_path, inspect, content, message):
    (tmp_path / "bad.toml").write_text(content)
    file = write(tmp_path / "a.csv", flights(aircraft=1))
    with pytest.raises(ReaderError, match=message):
        inspect(file, profile=str(tmp_path / "bad.toml"))
    with pytest.raises(ReaderError, match="no table profile 'nope'"):
        inspect(file, profile="nope")


def test_user_assigns_columns_and_source(tmp_path, read, inspect):
    file = write(
        tmp_path / "a.parquet", renamed(flights(), {"latitude": "y", "longitude": "x", "time": 'my "time"'})
    )
    with pytest.raises(ReaderError, match="no columns with positions") as error:
        inspect(file)
    # The page shows it too, where nobody writes Python.
    assert "columns for time, latitude and longitude" in str(error.value) and "{" not in str(error.value)
    question = inspect(file, columns={"latitude": "y", "longitude": "x"}).questions[0]
    assert (question.option, question.key) == ("columns", "time") and 'my "time"' in question.choices
    columns = {"latitude": "y", "longitude": "X", "time": 'my "time"'}
    inspection = inspect(file, columns=columns, source_name="Me", licence="CC0")
    assert (inspection.source_name, inspection.licence.name) == ("Me", "CC0")
    assert len(read(file, columns=columns)[0]) == 1600
    with pytest.raises(ReaderError, match="no column 'z'"):
        inspect(file, columns={**columns, "altitude": "z"})
    with pytest.raises(ReaderError, match="no role 'height'"):
        inspect(file, columns={"height": "y"})
    with pytest.raises(ReaderError, match="'on_ground' cannot be used as altitude, because it holds: bool"):
        inspect(file, columns={**columns, "altitude": "on_ground"})


def test_an_altitude_with_an_unusual_name_is_not_lost_without_a_word(tmp_path, read, inspect):
    file = write(tmp_path / "a.csv", renamed(flights(), {**TRAFFIC, "altitude": "FL"}))
    inspection = inspect(file)
    assert "FL" in inspection.free_columns and inspection.free_roles["altitude"] == ("ft", "m")
    assert "No altitude (barometric) was found" in text(inspection)
    # Used already, or useless alone.
    assert not {"latitude", "callsign", "flight_start"} & inspection.free_roles.keys()
    options = {"columns": {"altitude": "FL"}, "units": {"altitude": "ft"}}
    inspection = inspect(file, **options)
    assert "No altitude (barometric) was found" not in text(inspection)
    assert "altitude" not in inspection.free_roles and "FL" not in inspection.free_columns
    assert all(row["altitude_m"] is not None for row in read(file, **options)[0])


# --- Units --------------------------------------------------------------------------------------------------------


def test_smoothed_file_is_measured_by_its_movement(tmp_path, inspect):
    for si, expected in ((True, SI), (False, AVIATION)):
        file = write(tmp_path / f"smooth_{si}.parquet", renamed(flights(si=si, smooth=True), TRAFFIC))
        assert units(inspect(file)) == expected


def test_documented_unit_that_contradicts_the_values_is_asked(tmp_path, read, inspect):
    file = write(tmp_path / "a.parquet", renamed(flights(si=False), STATE_VECTORS))
    inspection = inspect(file)
    asked = {question.key: question for question in inspection.questions}
    assert set(asked) == {"altitude", "geoaltitude", "groundspeed", "vertical_rate"}
    assert asked["altitude"].option == "units" and asked["altitude"].choices == ("ft", "m")
    assert "documented is m, but the values look like ft" in asked["altitude"].text
    assert next(c for c in inspection.columns if c.role == "altitude").unit is None
    assert read(file, units=AVIATION)[0][0]["altitude_m"] == pytest.approx(3000 * FT)


def test_nothing_is_asked_about_an_empty_column(tmp_path, read, inspect):
    rows = renamed(flights(), {**TRAFFIC, "groundspeed": "speed"})
    for row in rows:
        row["speed"] = None
    table = pa.Table.from_pylist(rows)
    index = table.schema.get_field_index("speed")
    pq.write_table(
        table.set_column(index, "speed", pa.nulls(len(rows), pa.float64())), tmp_path / "a.parquet"
    )
    write(tmp_path / "b.csv", rows)
    write(tmp_path / "c.parquet", renamed(flights(first=10), {**TRAFFIC, "groundspeed": "speed"}))
    for name in ("a.parquet", "b.csv"):
        inspection = inspect(tmp_path / name)
        assert inspection.ready and "'speed' has no number in 1 file" in text(inspection)
    speeds = [row["groundspeed_ms"] for row in read(tmp_path / "a.parquet", tmp_path / "c.parquet")[0]]
    assert speeds.count(None) == 1600 and len(speeds) == 3200


def test_answer_against_the_measurement_is_noted(tmp_path, inspect):
    file = write(tmp_path / "a.parquet", renamed(flights(), TRAFFIC))
    inspection = inspect(file, units={"altitude": "m"})
    assert inspection.ready and "although the values look like ft" in text(inspection)
    with pytest.raises(ReaderError, match="'miles' is not known for altitude"):
        inspect(file, units={"altitude": "miles"})


def test_short_file(tmp_path, inspect):
    """The state vector table is documented; the names used by traffic are not enough."""
    short = flights(aircraft=1, seconds=10, si=True)
    documented = inspect(write(tmp_path / "a.csv", renamed(short, STATE_VECTORS)))
    assert documented.ready and units(documented) == SI
    assert (
        "too few or too even values to check"
        in next(c for c in documented.columns if c.role == "altitude").evidence
    )
    ambiguous = inspect(write(tmp_path / "b.csv", renamed(short, TRAFFIC)))
    assert {question.key for question in ambiguous.questions} == set(SI)


def test_units_differ_between_files(tmp_path, read, inspect):
    feet = write(tmp_path / "feet.parquet", renamed(flights(), TRAFFIC))
    metres = write(tmp_path / "metres.parquet", renamed(flights(si=True, first=10), TRAFFIC))
    inspection = inspect(feet, metres)
    assert inspection.ready
    assert {c.unit for c in inspection.columns if c.role == "altitude"} == {"ft", "m"}
    assert "metres.parquet" in text(inspection) and "converted on its own" in text(inspection)
    rows, _ = read(feet, metres)
    start = {row["track_key"]: row["altitude_m"] for row in reversed(rows)}
    assert start["3c0000"] == pytest.approx(3000 * FT) and start["3c000a"] == pytest.approx(8000 * FT)

    # A file too short to measure takes the unit of its neighbours only if they agree.
    short = write(tmp_path / "short.parquet", renamed(flights(aircraft=1, seconds=10, first=20), TRAFFIC))
    assert (
        "as in the other files"
        in next(c for c in inspect(feet, short).columns if c.role == "altitude").evidence
    )
    assert {question.key for question in inspect(feet, metres, short).questions} == set(SI)


@pytest.mark.parametrize("smooth", [False, True])
def test_mixed_units_inside_a_file_are_asked(tmp_path, inspect, smooth):
    n_metres = 5 if smooth else 1
    rows = flights(aircraft=20, smooth=smooth) + flights(aircraft=n_metres, first=30, si=True, smooth=smooth)
    asked = {
        q.key: q.text for q in inspect(write(tmp_path / "mix.parquet", renamed(rows, TRAFFIC))).questions
    }
    assert "the aircraft disagree" in asked["altitude"]


def test_unit_change_after_the_sampled_beginning_stops_the_import(tmp_path, read, monkeypatch):
    monkeypatch.setattr("visualizair.sources.tables.survey.CSV_SAMPLE_PER_FILE", (1000, 1000))
    rows = flights() + flights(aircraft=2, first=10, si=True)
    with pytest.raises(ReaderError, match="in the whole file the aircraft disagree"):
        read(write(tmp_path / "a.csv", renamed(rows, TRAFFIC)))


# --- Time ---------------------------------------------------------------------------------------------------------

NAIVE = dt.datetime(2026, 7, 1, 10)


@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
@pytest.mark.parametrize(
    ("write_time", "is_naive"),
    [
        (lambda t: t, False),
        (lambda t: float(t), False),
        (lambda t: t * 1000, False),
        (lambda t: t * 10**6, False),
        (lambda t: t * 10**9, False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC), False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC).replace(tzinfo=None), True),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC).isoformat(), False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=2))).isoformat(), False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%d %H:%M:%S.000 UTC"), False),
        (lambda t: dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%d %H:%M:%S"), True),
    ],
)
@pytest.mark.parametrize("zone", ["UTC", "America/New_York"])
def test_time_formats(tmp_path, con, read, inspect, suffix, write_time, is_naive, zone):
    con.execute(f"SET TimeZone = '{zone}'")
    rows = [{**row, "time": write_time(row["time"])} for row in flights(aircraft=1, seconds=60)]
    for row in rows:
        del row["position_time"]
    file = write(tmp_path / f"a{suffix}", rows)
    answers = {"units": AVIATION}
    assert ("read as UTC" in text(inspect(file, **answers))) == is_naive
    table, _ = read(file, **answers)
    assert table[5]["timestamp"] == dt.datetime.fromtimestamp(T0 + 5, dt.UTC)


def test_missing_position_time_falls_back_to_the_row_time(tmp_path, read):
    rows = flights()
    for row in rows[::2]:
        row["position_time"] = None
    for suffix in (".csv", ".parquet"):
        table, counts = read(write(tmp_path / f"a{suffix}", renamed(rows, TRAFFIC)))
        assert len(table) == 1600 and not counts
        assert (
            table[0]["timestamp"] == dt.datetime.fromtimestamp(T0, dt.UTC)
            and table[0]["position_age_s"] is None
        )
        assert table[1]["position_age_s"] == pytest.approx(0.25)


@pytest.mark.parametrize("value", ["01.07.2026 10:00", 12.5])
def test_unusable_times_are_explained(tmp_path, inspect, value):
    file = write(tmp_path / "a.csv", [{**row, "time": value} for row in flights(aircraft=1)])
    with pytest.raises(
        ReaderError, match="column 'time' holds no usable times, for example '(01.07.2026|12.5)"
    ):
        inspect(file)


# --- CSV ----------------------------------------------------------------------------------------------------------


def test_addresses_that_look_like_numbers_stay_text(tmp_path, read):
    rows = flights(aircraft=3)
    addresses = {"3c0000": "440604", "3c0001": "3e1234", "3c0002": "004AB2"}
    for row in rows:
        row["icao24"] = addresses[row["icao24"]]
    table, _ = read(write(tmp_path / "a.csv", renamed(rows, TRAFFIC)))
    assert {row["icao24"] for row in table} == {"440604", "3e1234", "004ab2"}


def test_address_saved_as_number_is_not_trusted(tmp_path, inspect):
    file = write(
        tmp_path / "a.parquet", [{**row, "icao24": 440604 + int(row["icao24"], 16)} for row in flights()]
    )
    inspection = inspect(file)
    assert "destroys addresses" in text(inspection)
    assert next(q for q in inspection.questions if q.option == "key").choices == ("icao24", "callsign")


def test_unreadable_values_and_lines_are_counted(tmp_path, read):
    rows = renamed(flights(), TRAFFIC)
    rows[0]["altitude"] = "n/a"
    rows[1]["latitude"] = "north"
    rows[2]["timestamp"] = rows[2]["last_position"] = "x"
    rows[3]["icao24"] = ""
    rows[4]["icao24"] = "TIS-B"
    file = write(tmp_path / "a.csv", rows)
    with file.open("a", newline="") as out:
        out.write('1,2\r\n"broken"x,' + "," * 11 + "\r\n")
    table, counts = read(file)
    assert counts == {
        "unreadable_line": 2,
        "unreadable_altitude": 1,
        "unreadable_latitude": 1,
        "row_without_position": 1,
        "row_without_time": 1,
        "row_without_track_key": 1,
        "invalid_icao24": 1,
    }
    assert len(table) == 1597
    assert [row["track_key"] for row in table if row["icao24"] is None] == ["tis-b"]


def quoted(rows, *stray):
    """CSV text with a quote too many before the callsign in some rows."""
    lines = [",".join(map(str, row.values())) for row in rows]
    for i in stray:
        lines[i] = lines[i].replace("TST", '"TST', 1)
    return "\n".join([",".join(rows[0]), *lines, ""])


@pytest.mark.parametrize("sample", [100, 1_000_000])
@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_a_quote_that_is_never_closed_does_not_lose_the_rest_of_the_file(
    tmp_path, read, monkeypatch, sample, ending
):
    monkeypatch.setattr("visualizair.sources.tables.survey.CSV_SAMPLE_PER_FILE", (sample, sample))
    file = tmp_path / "a.csv"
    file.write_bytes(quoted(renamed(flights(), TRAFFIC), 700).replace("\n", ending).encode())
    with pytest.raises(ReaderError, match="a.csv, line 702: a quote is opened and never closed"):
        read(file)
    file.write_bytes(
        quoted(renamed(flights(), TRAFFIC), 1599).replace("\n", ending).encode()
    )  # only the last line
    table, counts = read(file)
    assert len(table) == 1599 and counts == {"unreadable_line": 1}


def test_a_quote_that_is_closed_much_later_is_noticed(tmp_path, read):
    text_ = quoted(renamed(flights(), TRAFFIC), 700)
    lines = text_.split("\n")
    lines[1201] = lines[1201].replace("TST3  ", 'TST3"')
    (tmp_path / "a.csv").write_text("\n".join(lines))
    with pytest.raises(ReaderError, match="a.csv: a value holds complete lines of the table"):
        read(tmp_path / "a.csv")


def test_line_breaks_inside_a_value_are_allowed(tmp_path, read):
    rows = [
        {**row, "note": "windy,\ncold" if i == 7 else "x"}
        for i, row in enumerate(renamed(flights(), TRAFFIC))
    ]
    table, counts = read(write(tmp_path / "a.csv", rows))
    assert len(table) == 1600 and not counts and table[7]["note"] == "windy,\ncold"


def test_another_encoding_is_refused_because_it_drops_names_with_accents(tmp_path, inspect):
    rows = [
        {**row, "operator": "Müller" if i % 3 else "x"} for i, row in enumerate(renamed(flights(), TRAFFIC))
    ]
    file = write(tmp_path / "a.csv", rows)
    file.write_bytes(file.read_text(encoding="utf-8").encode("latin-1"))
    with pytest.raises(ReaderError, match="a.csv, line 3: the file is not saved as UTF-8"):
        inspect(file)


def test_too_many_unreadable_lines_stop_the_import(tmp_path, read):
    file = write(tmp_path / "a.csv", renamed(flights(), TRAFFIC))
    with file.open("a", newline="") as out:
        out.write("1,2\r\n" * 10)
    read(file)
    assert read.notes == [
        f"10 lines cannot be read and were left out. The first is {file}, line 1602: "
        "Expected Number of Columns: 13 Found: 2"
    ]
    with file.open("a", newline="") as out:
        out.write("1,2\r\n" * 10)
    with pytest.raises(ReaderError, match="20 of 1,620 lines cannot be read, more than 1%"):
        read(file)


def test_decimal_commas_are_named(tmp_path, inspect):
    rows = [{**row, "latitude": f"{row['latitude']:.4f}".replace(".", ",")} for row in flights()]
    lines = [";".join(map(str, row.values())) for row in rows]
    (tmp_path / "a.csv").write_text("\n".join([";".join(rows[0]), *lines]))
    with pytest.raises(ReaderError, match="a.csv: numbers are written with a decimal comma, such as 50,0000"):
        inspect(tmp_path / "a.csv")


def test_a_csv_file_that_cannot_be_recognised_is_explained(tmp_path, inspect):
    text_ = quoted(renamed(flights(), TRAFFIC))
    for i, content in enumerate(
        (
            f"sep=;\n{text_}".encode(),
            f"# exported\n{text_}".encode(),
            text_.encode("utf-16"),
            b"a b c d\n1 2 3 4\n",
        )
    ):
        (tmp_path / f"{i}.csv").write_bytes(content)
        with pytest.raises(
            ReaderError, match=f"{i}.csv: (no table was found in it. Needed is text in UTF-8|the first line)"
        ):
            inspect(tmp_path / f"{i}.csv")


def test_a_file_that_only_has_the_name_of_a_table_is_explained(tmp_path, inspect):
    for suffix, name in (("parquet", "Parquet"), ("feather", "Feather")):
        file = tmp_path / f"a.{suffix}"
        file.write_bytes(b"\x00\x01\x02" * 500)
        with pytest.raises(ReaderError, match=f"a.{suffix}: this is not a readable {name} file"):
            inspect(file)


def test_a_progress_log_beside_the_data_does_no_harm(tmp_path, inspect):
    write(tmp_path / "a.csv", renamed(flights(), TRAFFIC))
    (tmp_path / "progress.log").write_bytes(b"10%\r20%\r30%\n")
    inspection = inspect(tmp_path)
    assert [file.name for file in inspection.files] == ["a.csv"] and "progress.log: not a table" in text(
        inspection
    )


def test_a_damaged_parquet_file_is_named(tmp_path, inspect):
    for name in "abc":
        write(tmp_path / f"{name}.parquet", renamed(flights(), TRAFFIC))
    content = bytearray((tmp_path / "b.parquet").read_bytes())
    content[100 : len(content) * 3 // 4] = bytes(len(content) * 3 // 4 - 100)
    (tmp_path / "b.parquet").write_bytes(content)
    with pytest.raises(ReaderError, match="b.parquet is damaged"):
        inspect(tmp_path)


def test_hopeless_csv_is_explained(tmp_path, inspect):
    file = write(tmp_path / "a.csv", renamed(flights(), TRAFFIC))  # lines end in \\r\\n
    with file.open("a", newline="") as out:
        out.write('1,2\n"broken"x,' + "," * 11 + "\n")
    with pytest.raises(ReaderError, match="a.csv.*lines that end in different ways"):
        inspect(file)


def test_files_without_usable_rows(tmp_path, inspect):
    (tmp_path / "header.csv").write_text("time,icao24,lat,lon\n")
    with pytest.raises(ReaderError, match="header.csv: it has no rows"):
        inspect(tmp_path / "header.csv")
    (tmp_path / "ragged.csv").write_text("time,icao24,lat,lon\n" + "1,2,3,4,5\n" * 9)
    with pytest.raises(ReaderError, match="first line has 4 columns, but the others have 5"):
        inspect(tmp_path / "ragged.csv")
    (tmp_path / "twice.csv").write_text("time,icao24,lat,lon,Lat\n1,2,3,4,5\n")
    with pytest.raises(ReaderError, match="several columns named lat"):
        inspect(tmp_path / "twice.csv")


def test_other_delimiters_quotes_and_index_column(tmp_path, read, inspect):
    rows = renamed(flights(), TRAFFIC)
    lines = [";".join(["", *rows[0], "note"])]
    lines += [";".join([str(i), *map(str, row.values()), '"a; ""b"""']) for i, row in enumerate(rows)]
    file = tmp_path / "a.txt"
    file.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(lines).encode())
    assert inspect(file).extras == ["note"]
    table, counts = read(file)
    assert len(table) == 1600 and not counts and table[0]["note"] == 'a; "b"'


def test_columns_about_the_aircraft_are_kept(tmp_path):
    """An operator says something about the flight, and a category need not be the one of ADS-B."""
    rows = [
        {
            **row,
            "operator": "Lufthansa",
            "category": "training",
            "aircraft_description": "Airbus",
            "speed": "low",
        }
        for row in flights(aircraft=2)
    ]
    ds = vz.import_tracks(write(tmp_path / "a.parquet", rows), tmp_path / "dataset")
    found = ds.sql(
        "SELECT DISTINCT operator, category, aircraft_description, speed_source FROM flights"
    ).fetchall()
    assert found == [("Lufthansa", "training", "Airbus", "low")]


def test_types_of_extras_from_csv(tmp_path, read):
    extras = {
        "number": "7",
        "share": "0.25",
        "code": "007",
        "flag": "True",
        "hexlike": "3e1234",
        "nothing": "",
    }
    rows = [{**row, **extras} for row in flights()]
    rows[5] = {**rows[5], "number": ""}
    table, _ = read(write(tmp_path / "a.csv", rows))
    assert {name: table[0][name] for name in extras} == {
        "number": 7,
        "share": 0.25,
        "code": "007",
        "flag": True,
        "hexlike": "3e1234",
        "nothing": None,
    }


def test_squawk_damaged_by_pandas(tmp_path, read):
    for suffix in (".csv", ".parquet"):
        rows = [{**row, "squawk": 21.0} for row in flights()]
        assert read(write(tmp_path / f"a{suffix}", rows))[0][0]["squawk"] == "0021"


def test_export_without_header(tmp_path, read, inspect):
    rows = []
    for row in renamed(flights(si=True), STATE_VECTORS):
        row |= {"alert": False, "spi": False, "lastcontact": row["time"], "serials": "[1 2]", "hour": T0}
        rows.append([str(row[name]) for name in STATE_VECTOR_COLUMNS])

    def save(name, lines):
        with (tmp_path / name).open("w", newline="") as file:
            csv.writer(file, quoting=csv.QUOTE_ALL).writerows(lines)
        return tmp_path / name

    file = save("trino.csv", rows)
    assert inspect(file).variant == "opensky-state-vectors"
    assert len(read(file)[0]) == 1600

    # Without alert and spi all later names would shift by two columns.
    fewer = save("fewer.csv", [row[:9] + row[11:] for row in rows])
    with pytest.raises(ReaderError, match="values, not column names.*CSV_HEADER"):
        inspect(fewer)
    swapped = save("swapped.csv", [[*row[:12], row[14], row[13], row[12], *row[15:]] for row in rows])
    with pytest.raises(ReaderError, match="values, not column names"):
        inspect(swapped)


# --- Files --------------------------------------------------------------------------------------------------------


class Trap:
    """Unpickling this would create a file."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return Path.touch, (self.path,)


@pytest.mark.parametrize("compress", [bytes, gzip.compress])
def test_pickle_is_refused_and_not_opened(tmp_path, inspect, compress):
    file = tmp_path / "flights.parquet"
    file.write_bytes(compress(pickle.dumps(Trap(tmp_path / "executed"))))
    with pytest.raises(ReaderError, match="to_parquet"):
        inspect(file)
    assert not (tmp_path / "executed").exists()


def test_format_is_recognised_by_content(tmp_path, read):
    file = write(tmp_path / "a.parquet", renamed(flights(), TRAFFIC)).rename(tmp_path / "cache.parquet.gz")
    assert len(read(file)[0]) == 1600


def test_other_files(tmp_path, inspect):
    for name, content in (
        ("a.json", b'{"a": 1}'),
        ("a.txt", b"just words\n" * 5),
        ("a.bin", b"\0\1\2" * 100),
    ):
        (tmp_path / name).write_bytes(content)
        assert inspect(tmp_path / name) is None
    whole = write(tmp_path / "a.parquet", flights()).read_bytes()
    (tmp_path / "cut.parquet").write_bytes(whole[: len(whole) // 2])
    with pytest.raises(ReaderError, match="cut.parquet is damaged or incomplete"):
        inspect(tmp_path / "cut.parquet")
    with zipfile.ZipFile(tmp_path / "export.zip", "w") as archive:
        archive.write(tmp_path / "cut.parquet")
    with pytest.raises(ReaderError, match="export.zip: it is a zip file. Unpack it and import the folder"):
        inspect(tmp_path / "export.zip")
    (tmp_path / "a.h5").write_bytes(b"\x89HDF\r\n")
    with pytest.raises(ReaderError, match="HDF5 is not supported"):
        inspect(tmp_path / "a.h5")
    with pytest.raises(ReaderError, match="does not exist"):
        inspect(tmp_path / "missing.csv")


def test_folder_with_differing_files(tmp_path, read, inspect):
    """Files with fewer, more or differently typed columns fit together; others are named."""
    folder = tmp_path / possible("it's [a] *day*?")
    day = renamed(flights(), TRAFFIC)
    write(
        folder / "a [1].parquet",
        [{**row, "__index_level_0__": i, "hour": 1, "wind": 1} for i, row in enumerate(day)],
    )
    fewer = [
        {name: value for name, value in row.items() if name != "squawk"}
        for row in renamed(flights(first=10), TRAFFIC)
    ]
    write(folder / "b.parquet", [{**row, "wind": 1.5, "Time": "x"} for row in fewer])
    write(folder / "c.feather", renamed(flights(first=20), TRAFFIC))
    write(folder / "d.csv", renamed(flights(first=30), TRAFFIC))
    write(folder / "flights.csv", [{"icao24": "3c0001", "firstseen": T0, "lastseen": T0 + 9}])
    (folder / "readme.txt").write_text("nothing to see here")
    (folder / "empty.csv").touch()

    inspection = inspect(folder)
    assert [file.name for file in inspection.files] == ["a [1].parquet", "b.parquet", "c.feather", "d.csv"]
    assert inspection.extras == ["wind", "Time"]
    for name in (
        "flights.csv: no columns with positions",
        "readme.txt: not a table",
        "empty.csv: the file is empty",
    ):
        assert name in text(inspection)
    rows, counts = read(folder)
    assert len(rows) == 6400 and not counts
    assert {row["track_key"]: row["wind"] for row in rows}["3c000a"] == 1.5
    assert {row["track_key"]: row["squawk"] for row in rows}["3c000a"] is None


def test_extra_that_clashes_with_the_point_model_is_renamed(tmp_path, read, inspect):
    rows = [{**row, "Position_Age_S": 1, 'odd "name"': 2} for row in renamed(flights(), TRAFFIC)]
    file = write(tmp_path / "a.parquet", rows)
    assert inspect(file).extras == ["Position_Age_S_source", 'odd "name"']
    row = read(file)[0][0]
    assert (row["Position_Age_S_source"], row['odd "name"']) == (1, 2)


# --- Identity, flights, filters ------------------------------------------------------------------------------------


def test_file_without_address_asks_for_a_key(tmp_path, read, inspect):
    rows = [
        {
            **row,
            "callsign_id": f"{row['callsign'].strip()}_1",
            "rules": "VFR" if row["squawk"] > "0002" else "IFR",
            "mostly_right": "TST0" if i % 10 == 0 else row["callsign"],
        }
        for i, row in enumerate(renamed(flights(), {"icao24": "", "position_time": ""}))
    ]
    file = write(tmp_path / "a.parquet", rows)
    inspection = inspect(file)
    (question,) = inspection.questions
    assert (question.option, question.key, question.choices) == ("key", None, ("callsign_id", "callsign"))
    assert units(inspection) == AVIATION  # measured although the key is open

    table, _ = read(file, key="Callsign_ID")
    assert table[0]["track_key"] == "TST0_1" and table[0]["callsign"] == "TST0" and "icao24" not in table[0]
    assert read.data.extras == ["rules", "mostly_right"]
    assert read(file, key="callsign")[0][0]["callsign"] == "TST0"
    with pytest.raises(ReaderError, match="key: there is no column 'nope'"):
        inspect(file, key="nope")
    assert "does not follow" not in text(inspect(file, key="callsign_id"))
    for wrong in ("rules", "mostly_right"):
        assert f"{wrong!r} does not follow single aircraft" in text(found := inspect(file, key=wrong))
        assert "Columns that do: callsign_id, callsign." in text(found)


def test_airport_code_is_not_an_address(tmp_path, inspect):
    rows = [{**row, "icao": "EDDH"} for row in renamed(flights(), {"icao24": ""})]
    inspection = inspect(write(tmp_path / "a.csv", rows))
    assert "six hexadecimal digits" in text(inspection) and inspection.questions[0].option == "key"


def test_flight_key_is_used_only_if_plausible(tmp_path, read, inspect):
    rows = renamed(flights(aircraft=2, seconds=2000), TRAFFIC)
    good = [{**row, "flight_id": f"F{i // 1000}"} for i, row in enumerate(rows)]
    file = write(tmp_path / "good.parquet", good)
    assert "used to split" in text(inspect(file))
    assert {row["source_flight"] for row in read(file)[0]} == {"F0", "F1", "F2", "F3"}

    for name, key in (("flips", lambda i: f"F{i // 5 % 2}"), ("rows", str)):
        bad = [{**row, "flight_id": key(i)} for i, row in enumerate(rows)]
        inspection = inspect(write(tmp_path / f"{name}.parquet", bad))
        assert "not used to split" in text(inspection) and "flight_id" in inspection.extras


def test_joined_flight_table(tmp_path, read):
    """Rows of overlapping flights stay without a key; the flights are delivered as a table."""
    rows = [
        {
            **row,
            "firstseen": T0 + 200 * i,
            "lastseen": T0 + 200 * i + 199,
            "origin": "EDDH",
            "destination": None,
        }
        for i in range(2)
        for row in renamed(flights(aircraft=1), TRAFFIC)
    ]
    table, _ = read(write(tmp_path / "a.parquet", rows))
    assert "source_flight" not in table[0] and not read.data.extras
    found = read.data.flights().sort_by("start").to_pylist()
    assert [flight["source_flight"] for flight in found] == [f"3c0000_{T0}", f"3c0000_{T0 + 200}"]
    assert (found[0]["callsign"], found[0]["origin"], found[0]["destination"]) == ("TST0", "EDDH", None)


def test_aircraft_table(tmp_path, read):
    rows = [{**row, "typecode": "A320", "category": "A3"} for row in flights(aircraft=2)]
    read(write(tmp_path / "a.csv", rows))
    aircraft = read.data.aircraft().sort_by("track_key").to_pylist()
    assert aircraft[1]["typecode"] == "A320" and aircraft[1]["emitter_category"] == "A3"
    assert set(aircraft[1]) == {"track_key", "typecode", "emitter_category"}


def test_area_and_time(tmp_path, read):
    file = write(tmp_path / "a.parquet", renamed(flights(), TRAFFIC))
    box = {"west": 9.05, "south": 50, "east": 9.25, "north": 50.25}
    start = dt.datetime.fromtimestamp(T0 + 10, dt.UTC)
    rows, lost = read(file, area=box, start=start, end=start + dt.timedelta(seconds=20), line_gap_s=1)
    assert Counter(row["track_key"] for row in rows) == {"3c0001": 20, "3c0002": 20}
    assert min(row["timestamp"] for row in rows) >= start
    assert sum(lost.values()) + len(rows) == len(flights())
    assert "removed_before" not in rows[0]


def test_no_line_is_drawn_across_the_outside_of_the_area(tmp_path):
    rows = [dict(row, longitude=9.0) for row in flights(aircraft=1)]
    for second, row in enumerate(rows):  # out over the eastern border for 100 s, and back
        if 150 <= second < 250:
            row["longitude"] += 0.002 * min(second - 149, 250 - second)
    file = write(tmp_path / "a.parquet", renamed(rows, TRAFFIC))
    ds = vz.import_tracks(file, tmp_path / "out", area=(8, 49, 9.001, 52), reader="tables")
    assert ds.sql("SELECT count(*) FILTER (gap_before), max(longitude) FROM points").fetchall() == [(1, 9.0)]
    assert ds.manifest["counts"]["removed"]["outside_area"] == 100
    assert ds.manifest["counts"]["flights"]["total"] == 1


def test_area_across_the_180th_meridian(tmp_path, read):
    rows = [{**row, "longitude": {9.0: 179.5, 9.1: -179.5}.get(row["longitude"], 0.0)} for row in flights()]
    file = write(tmp_path / "a.parquet", rows)
    kept, _ = read(file, area={"west": 179, "south": 40, "east": -179, "north": 60})
    assert {row["track_key"] for row in kept} == {"3c0000", "3c0001"}


def test_read_refuses_open_questions(tmp_path, con, inspect):
    inspection = inspect(write(tmp_path / "a.parquet", renamed(flights(), {"icao24": ""})))
    with pytest.raises(ReaderError, match="Which column tells the tracks apart"):
        TableReader().read(inspection, ImportOptions(), ReadContext(con, tmp_path, 1, print, print))
