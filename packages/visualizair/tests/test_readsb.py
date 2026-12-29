"""The readsb reader on small synthetic traces. No recorded data is used."""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import multiprocessing
import os
import subprocess
import sys
import tarfile
import textwrap
from collections import Counter
from itertools import islice
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
from conftest import possible

from visualizair.model import AIRCRAFT_SCHEMA, POINT_SCHEMA
from visualizair.sources.base import Area, ImportOptions, ReadContext, ReaderError, TrajectoryReader
from visualizair.sources.readsb import ReadsbReader, archives, trace, workers

DAY1 = 1_700_006_400  # 2023-11-15 00:00 UTC
DAY2 = DAY1 + 86_400
BOX = Area(west=0, south=0, east=10, north=10)


def point(t, lat=1.0, lon=1.0, alt=1000, flags=0, details=None, **changes) -> list:
    """One point with 14 elements, as readsb writes them today."""
    values = {"speed": 100, "track": 90, "rate": 600, "source": "adsb_icao", "geom": 1100, **changes}
    return [t, lat, lon, alt, values["speed"], values["track"], flags, values["rate"], details]+ [
        values["source"], values["geom"], None, None, None]  # fmt: skip


def document(address="aaaa01", points=None, base=DAY1, **facts) -> dict:
    return {
        "icao": address,
        **facts,
        "timestamp": base,
        "trace": points or [point(t) for t in range(0, 50, 10)],
    }


def packed(doc: dict) -> bytes:
    return gzip.compress(json.dumps(doc).encode(), 1)


def member_name(address: str) -> str:
    return f"./traces/{address[-2:]}/trace_full_{address}.json"


def tar_bytes(files: dict[str, bytes], tar_format=tarfile.GNU_FORMAT) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tar_format) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def archive_of(*documents: dict, **other: bytes) -> bytes:
    return tar_bytes({**other, **{member_name(d["icao"]): packed(d) for d in documents}})


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class Import:
    """Run the reader and keep everything it reports."""

    def __init__(self, *inputs: Path, threads: int = 1, **options) -> None:
        self.counts: Counter[str] = Counter()
        self.notes: list[str] = []
        self.progress: list[float] = []
        reader = ReadsbReader()
        settings = ImportOptions(**options)
        con = duckdb.connect()
        self.inspection = reader.inspect(con, inputs, settings)
        assert self.inspection is not None
        context = ReadContext(
            con=con,
            tmp=Path(),
            threads=threads,
            count=lambda name, n: self.counts.update({name: n}),
            progress=lambda share, _: self.progress.append(share),
            note=self.notes.append,
        )
        self.data = reader.read(self.inspection, settings, context)
        self.table = self.data.points.read_all()
        self.aircraft = self.data.aircraft()

    def __getitem__(self, column: str) -> list:
        return self.table[column].to_pylist()


def inspect(*inputs: Path):
    return ReadsbReader().inspect(duckdb.connect(), inputs, ImportOptions())


def read_points(tmp_path: Path, points: list[list], **options) -> Import:
    return Import(write(tmp_path / "one.json", packed(document(points=points))), **options)


# Mapping


def test_units_and_schema(tmp_path):
    result = read_points(tmp_path, [point(12.34, 48.5, 9.25, details={"squawk": "1000"})])
    row = result.table.to_pylist()[0]
    assert row["track_key"] == row["icao24"] == "aaaa01"
    assert row["timestamp"] == dt.datetime.fromtimestamp(DAY1, dt.UTC) + dt.timedelta(seconds=12.34)
    assert (row["latitude"], row["longitude"]) == (48.5, 9.25)
    assert row["altitude_m"] == pytest.approx(304.8)
    assert row["geoaltitude_m"] == pytest.approx(335.28)
    assert row["groundspeed_ms"] == pytest.approx(51.4444, abs=1e-3)
    assert row["vertical_rate_ms"] == pytest.approx(3.048)
    assert (row["track"], row["heading"], row["on_ground"]) == (90, None, False)
    assert (row["squawk"], row["position_source"], row["position_age_s"]) == ("1000", "adsb_icao", None)
    assert result.table.schema.names[: len(POINT_SCHEMA)] == POINT_SCHEMA.names
    assert result.table.schema.names[len(POINT_SCHEMA) :] == result.data.extras
    assert isinstance(ReadsbReader(), TrajectoryReader)


def test_altitude_flags_and_ground(tmp_path):
    result = read_points(
        tmp_path,
        [
            point(0, alt=1000, geom=1000, flags=8),
            point(1, alt="ground", geom=None, track=270),
            point(2, alt="ground", geom=50, flags=8),
            point(3, alt=None),
            point(4, flags=1 | 4),
        ],
    )
    assert result["altitude_m"][:4] == [None] * 4
    assert result["geoaltitude_m"][:2] == [pytest.approx(304.8), None]
    assert result["on_ground"] == [False, True, True, False, False]
    assert result["track"][:2] == [90, None]
    assert result["heading"][:2] == [None, 270]
    assert result["stale"] == [False] * 4 + [True]
    assert result["vertical_rate_geometric"] == [False] * 4 + [True]


@pytest.mark.parametrize("width", [9, 11, 14, 15])
def test_number_of_elements(tmp_path, width):
    full = [*point(0, alt=2000, geom=2000, flags=8), "uuid"]
    result = read_points(tmp_path, [full[:width]])
    assert result["altitude_m"] == [None]
    assert result["geoaltitude_m"] == [pytest.approx(609.6)]
    assert result["position_source"] == [None if width == 9 else "adsb_icao"]


def test_base_time_is_not_assumed_to_be_midnight(tmp_path):
    path = write(
        tmp_path / "live.json", json.dumps(document(points=[point(0), point(20)], base=DAY1 + 0.5)).encode()
    )
    seconds = [t.timestamp() - DAY1 for t in Import(path)["timestamp"]]
    assert seconds == [0.5, 20.5]


def test_callsign_stays_in_its_leg(tmp_path):
    points = [point(t) for t in range(20)]
    points[2][8] = {"flight": "ONE     "}
    points[6][8] = {"flight": "@@@@@@@@"}
    points[10][6] = trace.NEW_LEG
    points[13][8] = {"flight": "TWO"}
    result = read_points(tmp_path, points)
    assert result["callsign"] == ["ONE"] * 10 + ["TWO"] * 10


def test_callsign_is_neither_filled_far_back_nor_across_a_hole(tmp_path):
    points = [point(t, details={"flight": "ONE"} if t == 0 else None) for t in range(4)]
    points += [point(2000 + t) for t in range(12)]
    points[-1][8] = {"flight": "TWO"}
    result = read_points(tmp_path, points)
    assert result["callsign"] == ["ONE"] * 4 + [None] * 11 + ["TWO"]


def test_repeated_times_are_kept_and_counted(tmp_path):
    result = read_points(tmp_path, [point(0), point(1), point(1, lat=2.0), point(2)])
    assert result["latitude"] == [1, 1, 2, 1]
    assert result.counts == {"repeated_time_kept": 1}


def test_unsorted_points_are_sorted(tmp_path):
    result = read_points(tmp_path, [point(5), point(1), point(3)])
    assert [t.timestamp() - DAY1 for t in result["timestamp"]] == [1, 3, 5]


def test_missing_position_is_counted(tmp_path):
    result = read_points(tmp_path, [point(0), point(1, lat=None), point(2)])
    assert result.table.num_rows == 2
    assert result.counts == {"missing_position": 1}


def test_aircraft_table_and_foreign_addresses(tmp_path):
    transmitter = document("~aaaa01", [point(0, details={"category": "C2"})], t="GND")
    plane = document(
        "aaaa01",
        [
            point(0, details={"category": "A3"}),
            point(1, details={"category": "A0"}),
            point(2, details={"category": "A3"}),
        ],
        r="D-TEST",
        t="A320",
    )
    result = Import(write(tmp_path / "day.tar", archive_of(plane, transmitter)))
    assert result["track_key"] == ["aaaa01"] * 3 + ["~aaaa01"]  # ground stations are reported, not dropped
    assert result.aircraft.schema == AIRCRAFT_SCHEMA
    assert result.aircraft.to_pylist() == [
        dict(zip(AIRCRAFT_SCHEMA.names, row, strict=True))
        for row in [
            ("aaaa01", "D-TEST", "A320", "A3"),
            ("~aaaa01", None, "GND", "C2"),
        ]
    ]


# Filters and flight boundaries


def test_boundary_and_removal_survive_the_area_filter(tmp_path):
    points = [
        point(0),
        point(1, lat=20.0),
        point(2, lat=20.0, flags=trace.NEW_LEG),
        point(3),
        point(4),
        point(5, flags=trace.NEW_LEG),
    ]
    result = read_points(tmp_path, points, area=BOX)
    assert result["source_break"] == [False, True, False, True]
    assert result["removed_before"] == [False, True, False, False]
    assert result.counts == {"outside_area": 2}


def test_area_across_the_180th_meridian(tmp_path):
    points = [point(0, lon=179.5), point(1, lon=-179.5), point(2, lon=0.0)]
    result = read_points(tmp_path, points, area=Area(west=179, south=0, east=-179, north=10))
    assert result["longitude"] == [179.5, -179.5]


def test_time_filter_is_half_open(tmp_path):
    start = dt.datetime.fromtimestamp(DAY1 + 10, dt.UTC)
    result = Import(
        write(tmp_path / "a.json", packed(document())), start=start, end=start + dt.timedelta(seconds=20)
    )
    assert [t.timestamp() - DAY1 for t in result["timestamp"]] == [10, 20]
    assert result["removed_before"] == [True, False]
    assert result.counts == {"outside_time": 3}


def two_days(tmp_path: Path, first: list[list], second: list[list], **options) -> Import:
    # The later day comes first, to show that the order of the inputs does not matter.
    day2 = write(
        tmp_path / "2.tar", archive_of(document(points=second, base=DAY2), document("bbbb02", base=DAY2))
    )
    day1 = write(tmp_path / "1.tar", archive_of(document(points=first)))
    result = Import(day2, day1, **options)
    keys = result["track_key"]
    assert keys == sorted(keys)  # each track in one piece
    result.table = result.table.slice(0, keys.count("aaaa01"))
    assert result["timestamp"] == sorted(result["timestamp"])
    return result


def test_flight_across_midnight_is_not_cut(tmp_path):
    result = two_days(tmp_path, [point(86_390), point(86_399)], [point(5), point(15)])
    assert result["source_break"] == [False] * 4
    assert result["removed_before"] == [False] * 4


def test_what_was_removed_before_midnight_is_known_after_it(tmp_path):
    first = [point(100), point(200, lat=20.0), point(300, lat=20.0, flags=trace.NEW_LEG)]
    result = two_days(tmp_path, first, [point(5), point(15)], area=BOX)
    assert result["source_break"] == [False, True, False]
    assert result["removed_before"] == [False, True, False]


def test_boundary_reported_on_the_first_point_of_a_day(tmp_path):
    # readsb does this when an aircraft lands before midnight and is seen again in the morning.
    result = two_days(tmp_path, [point(80_000)], [point(20_000, flags=trace.NEW_LEG)])
    assert result["source_break"] == [False, True]


def test_same_day_twice_stays_sorted(tmp_path):
    data = archive_of(document())
    result = Import(write(tmp_path / "a.tar", data), write(tmp_path / "b.tar", data))
    assert result.table.num_rows == 10
    assert result["timestamp"] == sorted(result["timestamp"])


# Inputs


@pytest.fixture
def day() -> bytes:
    """An archive of 20 aircraft that says where it comes from."""
    documents = [
        document(f"aaaa{i:02x}", [point(t, lat=1 + (t * i * 7919 % 9973) / 1e4) for t in range(300)])
        for i in range(20)
    ]
    return archive_of(*documents, **{"./README.txt": b"Data of adsb.lol"})


def split(data: bytes, folder: Path) -> list[Path]:
    """Four parts. The padding after the end marker is left out, so that the last part matters."""
    content = len(data.rstrip(b"\0"))
    data = data[: content + -content % 512 + 1024]
    size = len(data) // 4 + 1
    pieces = [data[i : i + size] for i in range(0, len(data), size)]
    return [write(folder / f"day.tar.a{letter}", piece) for letter, piece in zip("abcd", pieces, strict=True)]


def in_order(table: pa.Table) -> pa.Table:
    return table.sort_by([("track_key", "ascending"), ("timestamp", "ascending")])


def test_all_forms_of_an_archive_give_the_same_rows(tmp_path, day):
    odd = tmp_path / possible('it\'s [a] "folder"')
    parts = split(day, odd / "parts")
    expected = Import(write(odd / "no-extension", day)).table
    with tarfile.open(fileobj=io.BytesIO(day)) as tar:
        for info in tar:
            write(odd / "tree" / info.name, tar.extractfile(info).read())
    assert Import(*reversed(parts)).table == expected
    assert Import(odd / "parts").table == expected
    assert Import(tmp_path / possible('it\'s [[]a] "folder"') / "parts" / "day.tar.a?").table == expected
    assert in_order(Import(odd / "tree").table) == in_order(expected)


def test_inspected_files_can_be_inspected_again(tmp_path, day):
    split(day, tmp_path / "mixed")
    write(tmp_path / "mixed" / member_name("bbbb02"), packed(document("bbbb02")))
    first = Import(tmp_path / "mixed")
    assert len(first.inspection.files) > 3
    assert in_order(Import(*first.inspection.files).table) == in_order(first.table)


def test_plain_json_with_any_name(tmp_path):
    path = write(tmp_path / "download", json.dumps(document("ABCDEF")).encode())
    assert set(Import(path)["track_key"]) == {"abcdef"}


@pytest.mark.parametrize("tar_format", [tarfile.USTAR_FORMAT, tarfile.GNU_FORMAT, tarfile.PAX_FORMAT])
def test_long_member_names(tmp_path, tar_format):
    name = f"{'folder/' * 13}{'x' * 30}/{member_name('aaaa01')[2:]}"
    assert len(name) > 100
    assert (
        Import(write(tmp_path / "a.tar", tar_bytes({name: packed(document())}, tar_format))).table.num_rows
        == 5
    )


@pytest.mark.parametrize(
    "missing, message", [(0, "part aa is missing"), (1, "part ab is missing"), (-1, "last part")]
)
def test_missing_part_is_noticed_in_inspect(tmp_path, day, missing, message):
    parts = split(day, tmp_path)
    parts[missing].unlink()
    with pytest.raises(ReaderError, match=message):
        inspect(tmp_path)


@pytest.mark.parametrize("damaged, message", [(1, "shorter than the others"), (-1, "last part")])
def test_truncated_part_is_noticed_in_inspect(tmp_path, day, damaged, message):
    parts = split(day, tmp_path)
    parts[damaged].write_bytes(parts[damaged].read_bytes()[:-5000])
    with pytest.raises(ReaderError, match=message):
        inspect(tmp_path)


def test_archive_cut_between_two_members_is_noticed(tmp_path):
    data = archive_of(document())
    with pytest.raises(ReaderError, match="no end marker"):
        inspect(write(tmp_path / "a.tar", data.rstrip(b"\0") + bytes(-len(data.rstrip(b"\0")) % 512)))


def test_files_of_other_kinds_are_left_to_other_readers(tmp_path):
    csv = write(tmp_path / "flights.csv", b"time,icao24\n1,abc\n")
    other_tar = write(tmp_path / "x.tar", tar_bytes({"table.csv": b"a,b"}))
    assert inspect(csv) is None
    assert inspect(other_tar) is None
    assert inspect(tmp_path) is None
    assert inspect(tmp_path / "nothing-here") is None


def test_mixed_inputs_are_refused(tmp_path):
    good = write(tmp_path / "a.json", packed(document()))
    csv = write(tmp_path / "flights.csv", b"time\n1\n")
    with pytest.raises(ReaderError, match="flights.csv is no readsb"):
        inspect(good, csv)
    with pytest.raises(ReaderError, match="b.json does not exist"):
        inspect(good, tmp_path / "b.json")
    assert inspect(good, write(tmp_path / "README.txt", b"hello")) is not None


def test_useless_archives_are_refused(tmp_path):
    only_heatmap = tar_bytes({"./heatmap/00.bin.ttf": b"x"})
    with pytest.raises(ReaderError, match="no trace files"):
        inspect(write(tmp_path / "heat.tar", only_heatmap))
    with pytest.raises(ReaderError, match="empty"):
        inspect(write(tmp_path / "empty.tar", b""))
    mlat = archive_of(document(points=[point(t, source="mlat") for t in range(5)]))
    with pytest.raises(ReaderError, match="mlatonly"):
        inspect(write(tmp_path / "mlat.tar", mlat))
    with pytest.raises(ReaderError, match="gunzip"):
        inspect(write(tmp_path / "day.tar.gz", gzip.compress(archive_of(document()))))


@pytest.mark.parametrize("size", [b"-0000001000\0", b"\xff" * 11 + b"\0", b"+0000001000\0"])
def test_a_negative_size_does_not_send_the_reader_back(tmp_path, size):
    header = bytearray(archive_of(document()))
    header[124:136] = size
    header[148:156] = b" " * 8
    header[148:156] = f"{sum(header[:512]):06o}\0 ".encode()
    archive = archives.TarArchive([write(tmp_path / "day.tar", bytes(header))])
    with pytest.raises(ReaderError, match="tar header.*is damaged"):
        # Not list(), which would not end if this went wrong.
        for _ in islice(archive.entries(), 10):
            pass


def test_licence_needs_evidence(tmp_path):
    unnamed = write(tmp_path / "v2023.tar", archive_of(document()))
    named = write(tmp_path / "w2023.tar", archive_of(document(), **{"./README.txt": b"known to adsb.lol"}))
    inspection = inspect(named)
    assert (inspection.source_name, inspection.licence.name) == ("adsb.lol", "ODbL-1.0")
    assert "adsb.lol" in inspection.licence.attribution
    for inputs in [(unnamed,), (unnamed, named)]:
        inspection = inspect(*inputs)
        assert (inspection.source_name, inspection.licence) == (None, None)
        assert any("licence is unknown" in note for note in inspection.notes)
        assert inspection.ready


# Damage


def with_damaged(tmp_path: Path, bad: bytes, good: int) -> Path:
    files = {member_name(f"{i:06x}"): packed(document(f"{i:06x}", [point(0)])) for i in range(good)}
    files[member_name("ffffff")] = bad
    return write(tmp_path / "day.tar", tar_bytes(files))


@pytest.mark.parametrize(
    "bad, reason",
    [
        (packed(document("ffffff"))[:-20], "ends too early"),
        (packed(document("ffffff"))[:-8] + bytes(8), "damaged gzip"),
        (b"\x1f\x8b garbage", "damaged gzip"),
        (gzip.compress(b" " * (trace.MAX_JSON_BYTES + 1), 1), "more data than any trace"),
        (bytes(trace.MAX_FILE_BYTES + 1), "too large"),
        (b'{"icao": "ffffff", "trace": [[', "not valid JSON"),
        (b"[" * 100_000, "not valid JSON"),
        (b"[]", "no list of points"),
        (packed(document("eeeeee")), "another aircraft"),
        (packed(document("ffffff", [[0, 1, 1]])), "3 values"),
        (packed(document("ffffff", [point(0, alt="high")])), "expected form"),
        (packed(document("ffffff", [point(0, lat="north")])), "expected form"),
        (packed(document("ffffff", [5])), "expected form"),
        (packed(document("ffffff", base=1e18)), "years 2000 to 2100"),
        (packed(document("ffffff", [point(float("nan"))])), "not valid JSON"),
    ],
    ids=lambda value: value.replace(" ", "-") if isinstance(value, str) else "",
)
def test_damaged_file_is_counted_and_named(tmp_path, bad, reason):
    result = Import(with_damaged(tmp_path, bad, good=100))
    assert result.table.num_rows == 100
    assert result.counts == {"damaged_file": 1}
    assert "trace_full_ffffff.json" in result.notes[0]
    assert reason in result.notes[0]


def test_too_much_damage_stops_the_import(tmp_path):
    with pytest.raises(ReaderError, match="1 of 51 trace files cannot be read.*trace_full_ffffff"):
        Import(with_damaged(tmp_path, b"broken", good=50))


# Processes


@pytest.fixture
def small_groups(monkeypatch):
    """One task per aircraft, so that few files are enough to need several processes."""
    monkeypatch.setattr(workers, "GROUP_BYTES", 1)


def test_processes_give_the_same_result(tmp_path, day, small_groups):
    path = write(tmp_path / "day.tar", day)
    alone, together = Import(path), Import(path, threads=3, area=None)
    assert together.table == alone.table
    assert together.aircraft == alone.aircraft
    assert together.counts == alone.counts
    assert together.progress[-1] == 1
    assert multiprocessing.active_children() == []


def test_error_in_a_worker_reaches_the_user_and_ends_all_processes(tmp_path, small_groups):
    files = [write(tmp_path / f"{i}.json", packed(document(f"aaaa0{i}"))) for i in range(6)]
    reader = ReadsbReader()
    options = ImportOptions()
    inspection = reader.inspect(duckdb.connect(), files, options)
    files[3].write_bytes(b"")
    context = ReadContext(duckdb.connect(), tmp_path, 2, lambda *_: None, lambda *_: None)
    with pytest.raises(ReaderError, match="became shorter"):
        reader.read(inspection, options, context).points.read_all()
    assert multiprocessing.active_children() == []


def test_abandoned_import_ends_all_processes(tmp_path, day, small_groups):
    catalog = inspect(write(tmp_path / "day.tar", day)).details["catalog"]
    results = workers.parse_all(catalog, trace.Selection(), list(workers.make_groups(catalog.tracks())), 2)
    assert next(results).files == 1
    assert multiprocessing.active_children()
    results.close()
    assert multiprocessing.active_children() == []


SCRIPT = """
import multiprocessing, sys
from pathlib import Path
import duckdb
from visualizair.sources.base import ImportOptions, ReadContext
from visualizair.sources.readsb import ReadsbReader, workers

def run(path):
    workers.GROUP_BYTES = 1
    con, reader, options = duckdb.connect(), ReadsbReader(), ImportOptions()
    con.execute("SET enable_progress_bar = false")  # DuckDB would print one after two seconds
    context = ReadContext(con, Path(), 2, lambda *_: None, lambda *_: None)
    points = reader.read(reader.inspect(con, [Path(path)], options), options, context).points
    print("rows", con.execute("SELECT count(*) FROM points").fetchall()[0][0], flush=True)
"""


def run_script(tmp_path: Path, end: str, data: Path) -> list[str]:
    script = write(tmp_path / "script.py", (textwrap.dedent(SCRIPT) + textwrap.dedent(end)).encode())
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    done = subprocess.run(
        [sys.executable, str(script), str(data)], capture_output=True, text=True, timeout=60, env=environment
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def test_script_without_main_guard_runs_once(tmp_path, day):
    lines = run_script(
        tmp_path, "print('start', flush=True)\nrun(sys.argv[1])", write(tmp_path / "day.tar", day)
    )
    assert lines == ["start", "rows 6000"]


@pytest.mark.parametrize("method", ["spawn", "forkserver"])
def test_import_inside_a_child_process(tmp_path, day, method):
    if method not in multiprocessing.get_all_start_methods():
        pytest.skip("not on this system")
    end = f"""
    if __name__ == "__main__":
        child = multiprocessing.get_context("{method}").Process(target=run, args=(sys.argv[1],))
        child.start()
        child.join()
        sys.exit(child.exitcode)
    """
    assert run_script(tmp_path, end, write(tmp_path / "day.tar", day)) == ["rows 6000"]


def test_archive_reads_across_parts(tmp_path):
    parts = [write(tmp_path / f"x.{i}", data) for i, data in enumerate([b"abcd", b"efgh", b"ij"])]
    archive = archives.TarArchive(parts)
    assert archive.read(2, 7) == b"cdefghi"
    assert archive.read(4, 4) == b"efgh"
    assert archive.read(8, 100) == b"ij"
    archive.close()
