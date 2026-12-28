"""Reader for traces written by readsb: adsb.lol's daily globe_history archives and any tar1090 trace file.

- ``archives``: tar archives, whole or in parts
- ``catalog``: what is in the user's files
- ``trace``: one file as columns
- ``workers``: many files in several processes
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pyarrow as pa

from visualizair.model import AIRCRAFT_SCHEMA
from visualizair.sources.base import (
    ImportOptions,
    InputColumn,
    Inspection,
    Licence,
    ReadContext,
    ReaderError,
    TrackData,
)
from visualizair.sources.readsb import trace
from visualizair.sources.readsb.catalog import Catalog, Member, Source, build_catalog
from visualizair.sources.readsb.workers import load_member, make_groups, parse_all

ADSB_LOL_LICENCE = Licence(
    name="ODbL-1.0",
    attribution=(
        "Contains information from the adsb.lol globe_history database (https://github.com/adsblol), which is made "
        "available here under the Open Database License (ODbL) 1.0."
    ),
    url="https://opendatacommons.org/licenses/odbl/1-0/",
    redistributable=True,
)
_SAMPLES = 20
_MAX_DAMAGED_SHARE = 0.01
_NAMED_DAMAGED = 5
_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)

_FORMAT = "defined by the readsb trace format"
_COLUMNS = [
    InputColumn("timestamp", "timestamp + trace[][0]", "s", _FORMAT),
    InputColumn("latitude", "trace[][1]", None, _FORMAT),
    InputColumn("longitude", "trace[][2]", None, _FORMAT),
    InputColumn("altitude", "trace[][3]", "ft", f"{_FORMAT}; empty where flag 8 marks it as geometric"),
    InputColumn("geoaltitude", "trace[][10]", "ft", _FORMAT),
    InputColumn("groundspeed", "trace[][4]", "kt", _FORMAT),
    InputColumn("vertical_rate", "trace[][7]", "ft/min", f"{_FORMAT}; flag 4 marks geometric rates"),
    InputColumn("track", "trace[][5]", None, f"{_FORMAT}; on the ground it is the heading"),
    InputColumn("on_ground", 'trace[][3] = "ground"', None, _FORMAT),
    InputColumn("callsign", "trace[][8].flight", None, "given with every fourth point, filled in between"),
    InputColumn("squawk", "trace[][8].squawk", None, "given with every fourth point, filled in between"),
    InputColumn("source_break", "trace[][6]", None, "flag 2, new leg"),
    InputColumn("icao24", "icao", None, _FORMAT),
]


class ReadsbReader:
    id = "readsb"
    title = "readsb / tar1090 traces (adsb.lol archives)"

    def inspect(
        self, con: duckdb.DuckDBPyConnection, inputs: Sequence[Path], options: ImportOptions
    ) -> Inspection | None:
        catalog = build_catalog(inputs)
        if catalog is None:
            return None
        samples = [_sample(catalog, source) for source in catalog.sources if source.kind != "file"]
        catalog.close()
        tracks = catalog.tracks()
        from_adsb_lol = all(source.from_adsb_lol for source in catalog.sources)
        return Inspection(
            reader=self.id,
            variant=" + ".join(sorted({f"traces in {source.kind}" for source in catalog.sources})),
            files=catalog.files(),
            columns=list(_COLUMNS),
            extras=[f.name for f in trace.EXTRA_FIELDS],
            notes=_notes(catalog, tracks, from_adsb_lol, {day for sample in samples for day in sample.days}),
            source_name="adsb.lol" if from_adsb_lol else None,
            licence=ADSB_LOL_LICENCE if from_adsb_lol else None,
            row_estimate=_estimate_rows(catalog, samples),
            details={"catalog": catalog},
        )

    def read(self, inspection: Inspection, options: ImportOptions, ctx: ReadContext) -> TrackData:
        catalog: Catalog = inspection.details["catalog"]
        aircraft: list[dict[str, str | None]] = []
        batches = _read_batches(catalog, options, ctx, aircraft)
        return TrackData(
            points=pa.RecordBatchReader.from_batches(trace.SCHEMA, batches),
            extras=list(inspection.extras),
            aircraft=lambda: pa.Table.from_pylist(aircraft, schema=AIRCRAFT_SCHEMA),
        )


@dataclass
class _Sample:
    """What some files of one archive or folder show."""

    points: int = 0
    bytes: int = 0
    days: set[dt.date] = field(default_factory=set)
    position_sources: set[str] = field(default_factory=set)


def _sample(catalog: Catalog, source: Source) -> _Sample:
    """Read a few files spread over the source, and refuse one that is damaged or not real traffic."""
    sample = _Sample()
    problem = ""
    step = max(1, len(source.members) // _SAMPLES)
    for address, member in source.members[::step][:_SAMPLES]:
        try:
            part = trace.convert(load_member(catalog, member, address), trace.Selection(), Counter())
        except trace.BadTrace as error:
            problem = f"{member.name}: {error}"
            continue
        sample.bytes += member.size
        if part is not None and part.columns:
            sample.points += len(part.source_break)
            sample.days.add((_EPOCH + dt.timedelta(microseconds=part.first_time)).date())
            sample.position_sources.update(filter(None, part.columns["position_source"].unique().to_pylist()))
    if not sample.bytes:
        raise ReaderError(
            f"{source.path}: none of the trace files looked at can be read, for example {problem}"
        )
    if sample.position_sources and sample.position_sources <= {"mlat", "other"}:
        raise ReaderError(
            f"{source.path}: holds only positions from {' and '.join(sorted(sample.position_sources))}, as in "
            "adsb.lol's 'mlatonly' releases. That is a small part of the traffic. Use the release of the same day "
            "with 'prod' or 'staging' in its name, or pass the trace files themselves to import them anyway."
        )
    return sample


def _notes(
    catalog: Catalog, tracks: dict[str, list[Member]], from_adsb_lol: bool, days: set[dt.date]
) -> list[str]:
    files = sum(map(len, tracks.values()))
    notes = [f"Trace files: {files:,}; aircraft: {len(tracks):,}"]
    if days:
        notes[0] += f"; days seen: {', '.join(map(str, sorted(days)))}"
    if not from_adsb_lol:
        notes.append(
            "The files do not say who published them, so the licence is unknown and the data counts as not to be "
            "passed on. State source and licence if you know them."
        )
        if named := [str(source.path) for source in catalog.sources if source.from_adsb_lol]:
            notes.append(f"From adsb.lol (ODbL 1.0) according to their own text: {', '.join(named)}")
    return notes


def _estimate_rows(catalog: Catalog, samples: list[_Sample]) -> int | None:
    """Before any area or time filter."""
    seen = sum(sample.bytes for sample in samples)
    if not seen:
        return None
    total = sum(member.size for source in catalog.sources for _, member in source.members)
    return round(total * sum(sample.points for sample in samples) / seen)


def _read_batches(
    catalog: Catalog, options: ImportOptions, ctx: ReadContext, aircraft: list[dict[str, str | None]]
) -> Iterator[pa.RecordBatch]:
    """Parse everything, report the losses, and stop if too many files are damaged."""
    selection = trace.Selection(options.area, _microseconds(options.start), _microseconds(options.end))
    groups = list(make_groups(catalog.tracks()))
    members = [member for group in groups for _, files in group for member in files]
    total_files, total_bytes = len(members), max(1, sum(member.size for member in members))
    files = size = damaged = 0
    examples: list[str] = []
    # Closed explicitly: after an error, the traceback would otherwise keep the worker processes alive.
    with closing(parse_all(catalog, selection, groups, ctx.threads)) as results:
        for result in results:
            for name, n in result.counts.items():
                if n:
                    ctx.count(name, n)
            if result.damaged:
                damaged += len(result.damaged)
                examples = (examples + result.damaged)[:_NAMED_DAMAGED]
                ctx.count("damaged_file", len(result.damaged))
                if damaged > _MAX_DAMAGED_SHARE * total_files:
                    raise ReaderError(
                        f"{damaged} of {total_files} trace files cannot be read, more than {_MAX_DAMAGED_SHARE:.0%}. "
                        f"The download is probably damaged; repeat it. Examples: {'; '.join(examples)}"
                    )
            files += result.files
            size += result.bytes
            aircraft += result.aircraft
            ctx.progress(size / total_bytes, f"Reading traces: {files:,} of {total_files:,} files")
            yield from result.batches
    if damaged:
        ctx.note(
            f"{damaged} of {total_files} trace files are damaged and were left out: {'; '.join(examples)}"
        )


def _microseconds(moment: dt.datetime | None) -> int | None:
    return None if moment is None else (moment - _EPOCH) // dt.timedelta(microseconds=1)
