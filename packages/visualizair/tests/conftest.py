"""A small reader for tests and synthetic tracks to feed it. No real data."""

from __future__ import annotations

import datetime as dt
import json
import re
import shlex
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import visualizair as vz
from visualizair import disk
from visualizair.model import AIRCRAFT_SCHEMA, POINT_SCHEMA, SOURCE_FLIGHT_SCHEMA
from visualizair.plugins import sample_dataset
from visualizair.sources.base import InputColumn, Inspection, Licence, Question, TrackData, register

T0 = dt.datetime(2026, 5, 1, 10, tzinfo=dt.UTC)
#: Degrees of latitude per metre.
DEGREE = 1 / 111_195


@pytest.fixture(autouse=True)
def nothing_of_the_user(tmp_path_factory, monkeypatch):
    """The style, plugins and stored results of whoever runs the tests must not change them."""
    home = tmp_path_factory.getbasetemp() / "home"
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(home / name.lower()))


@pytest.fixture(scope="session")
def sample_path(tmp_path_factory):
    """The invented recording of the plugin guide."""
    return sample_dataset(tmp_path_factory.mktemp("sample") / "made").path


@register
class SyntheticReader:
    """Reads ``*.synthetic`` files: Parquet in the point model, with side tables in the Parquet metadata."""

    id = "synthetic"
    title = "Synthetic test tracks"

    def inspect(self, con, inputs, options):
        inside = [disk.files_in(path) if path.is_dir() else [path] for path in inputs]
        files = [path for paths in inside for path in paths if path.suffix == ".synthetic"]
        if not files:
            return None
        names = {name for file in files for name in pq.read_schema(file).names}
        questions = []
        if (
            any(b"ask" in (pq.read_schema(file).metadata or {}) for file in files)
            and "altitude" not in options.units
        ):
            questions.append(
                Question("units", "altitude", "The unit of the altitude is unclear.", ("ft", "m"))
            )
        return Inspection(
            reader=self.id,
            variant="test",
            files=files,
            columns=[InputColumn("altitude", "altitude_m", "m", "written by the test")],
            extras=sorted(names - set(POINT_SCHEMA.names)),
            questions=questions,
            source_name="Test",
            licence=Licence("CC0", "nobody"),
            row_estimate=sum(pq.read_metadata(file).num_rows for file in files),
        )

    def read(self, inspection, options, ctx):
        tables = [pq.read_table(file) for file in inspection.files]
        points = pa.concat_tables(tables, promote_options="default")
        metadata = [table.schema.metadata or {} for table in tables]
        ctx.count("reader_said_hello", 1)
        ctx.progress(1.0, "read")
        # Half of the readers stream, the other half give a query; the engine has to take both.
        streams = any(b"stream" in entry for entry in metadata)
        return TrackData(
            points=points.to_reader() if streams else ctx.con.from_arrow(points),
            extras=inspection.extras,
            aircraft=lambda: _side_table(metadata, b"aircraft", AIRCRAFT_SCHEMA),
            flights=lambda: _side_table(metadata, b"flights", SOURCE_FLIGHT_SCHEMA),
        )


def _side_table(metadata: list[dict], key: bytes, schema: pa.Schema) -> pa.Table | None:
    rows = [row for entry in metadata if key in entry for row in json.loads(entry[key])]
    for row in rows:
        for name in ("start", "end"):
            if name in row:
                row[name] = dt.datetime.fromisoformat(row[name])
    return pa.Table.from_pylist(rows, schema=schema) if rows else None


def possible(name: str) -> str:
    """The name without the signs that Windows does not allow in one."""
    return re.sub(r'[<>:"|?*]', "", name) if sys.platform == "win32" else name


def words(command: str) -> list[str]:
    """A command from a message as the terminal of this system takes it apart."""
    if sys.platform != "win32":
        return shlex.split(command)
    return [word.strip('"') for word in shlex.split(command, posix=False)]


def write_points(path: Path, rows: list[dict], *, aircraft=None, flights=None, **flags) -> Path:
    """Write rows of the point model, plus extra columns, as input for the synthetic reader."""
    names = {name: None for row in rows for name in row}
    known = {f.name: f.type for f in POINT_SCHEMA}
    table = pa.table({n: pa.array([row.get(n) for row in rows], known.get(n)) for n in names})
    metadata = {name: "1" for name, value in flags.items() if value}
    if aircraft:
        metadata["aircraft"] = json.dumps(aircraft)
    if flights:
        metadata["flights"] = json.dumps(flights, default=str)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table.replace_schema_metadata(metadata), path)
    return path


def track(
    key: str = "aa0001",
    start: dt.datetime | float = 0,
    seconds: int = 600,
    *,
    lat: float = 53.0,
    lon: float = 10.0,
    speed: float = 100.0,
    course: str = "north",
    step: float = 1,
    altitude: float = 1000.0,
    **columns,
) -> list[dict]:
    """A straight flight north or south with one row per ``step`` seconds. ``start`` may be seconds after ``T0``."""
    begin = start if isinstance(start, dt.datetime) else T0 + dt.timedelta(seconds=start)
    sign = 1 if course == "north" else -1
    return [
        {
            "track_key": key,
            "timestamp": begin + dt.timedelta(seconds=i * step),
            "latitude": lat + sign * speed * i * step * DEGREE,
            "longitude": lon,
            "icao24": key,
            "altitude_m": altitude,
            "groundspeed_ms": speed,
            "track": 0.0 if sign > 0 else 180.0,
            "on_ground": False,
            **columns,
        }
        for i in range(round(seconds / step) + 1)
    ]


@pytest.fixture
def load(tmp_path):
    """Import rows and open the result: ``load(rows, option=...)``."""

    def run(rows: list[dict], *, side: dict | None = None, **options) -> vz.Dataset:
        file = write_points(tmp_path / "input" / "day.synthetic", rows, **(side or {}))
        return vz.import_tracks(file, tmp_path / "dataset", **options)

    return run


def table(relation) -> list[dict]:
    return relation.to_arrow_table().to_pylist()


@pytest.fixture
def records(monkeypatch, tmp_path):
    """Stores made-up records as a set, through a reader that yields them: ``records(...)``."""

    from visualizair import aero
    from visualizair.aero import registry
    from visualizair.aero.model import Match, NoOptions

    def make(*found, documents=1, title="Made up", **fields):
        files = []
        for number in range(documents):
            files.append(tmp_path / f"file{number}.made-up")
            files[-1].write_text(str(number))

        class Reader:
            id, title, Options = "made-up", "Made up", NoOptions

            def detect(self, probe):
                mine = [document for document in probe.documents if document.name.endswith(".made-up")]
                return (
                    Match(0.9, "Made up", fields=aero.SetFields(title=title), documents=mine)
                    if mine
                    else None
                )

            def read(self, documents, options):
                for record in found:
                    if isinstance(record.document, int):
                        record.document = documents[record.document]
                    yield record

        monkeypatch.setattr(registry, "readers", lambda: {"made-up": Reader()})
        return aero.add(files, fields=fields)

    return make
