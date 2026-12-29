"""Parse trace files in several processes, with a bounded amount of data in memory and a clean stop."""

from __future__ import annotations

import os
import signal
import sys
import threading
import types
from collections import Counter, deque
from collections.abc import Iterator
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import dataclass, field
from multiprocessing import get_context, parent_process

import pyarrow as pa

from visualizair.sources.base import ReaderError
from visualizair.sources.readsb import trace
from visualizair.sources.readsb.catalog import Catalog, Member

# Compressed bytes per task: about 150,000 points, half a second of work.
GROUP_BYTES = 4 * 1024 * 1024

Track = tuple[str, list[Member]]  # an address and its files


@dataclass
class GroupResult:
    """What one group of tracks gives."""

    batches: list[pa.RecordBatch] = field(default_factory=list)
    aircraft: list[dict[str, str | None]] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    damaged: list[str] = field(default_factory=list)  # "name: reason"
    files: int = 0
    bytes: int = 0


def make_groups(tracks: dict[str, list[Member]]) -> Iterator[list[Track]]:
    """Whole tracks, about GROUP_BYTES together."""
    group: list[Track] = []
    size = 0
    for track in tracks.items():
        group.append(track)
        size += sum(member.size for member in track[1])
        if size >= GROUP_BYTES:
            yield group
            group, size = [], 0
    if group:
        yield group


def parse_group(catalog: Catalog, selection: trace.Selection, group: list[Track]) -> GroupResult:
    result = GroupResult()
    tables = []
    for address, members in group:
        table = _parse_track(catalog, selection, address, members, result)
        if table is not None:
            tables.append(table)
    if tables:
        result.batches = pa.concat_tables(tables).combine_chunks().to_batches()
    return result


def _parse_track(
    catalog: Catalog, selection: trace.Selection, address: str, members: list[Member], result: GroupResult
) -> pa.Table | None:
    parts = []
    facts: dict[str, str | None] = {}
    categories: Counter[str] = Counter()
    for member in members:
        result.files += 1
        result.bytes += member.size
        counts: Counter[str] = Counter()
        try:
            document = load_member(catalog, member, address)
            part = trace.convert(document, selection, counts)
        except trace.BadTrace as error:
            result.damaged.append(f"{member.name}: {error}")
            continue
        result.counts += counts
        if part is not None:
            parts.append(part)
            categories += part.categories
            facts.update(_aircraft_facts(document))
    table = trace.join(address, parts)
    if table is not None:
        category = max(categories, key=categories.__getitem__, default=None)
        result.aircraft.append({"track_key": address, **facts, "emitter_category": category})
    return table


def load_member(catalog: Catalog, member: Member, address: str) -> dict:
    if member.size > trace.MAX_FILE_BYTES:  # do not even read it
        raise trace.BadTrace("too large for a trace file")
    raw = catalog.read(member)
    if len(raw) < member.size:
        raise ReaderError(
            f"{member.name} became shorter while it was read. Do not change the files during an import."
        )
    document = trace.load(raw)
    if document["icao"].lower() != address:
        raise trace.BadTrace("belongs to another aircraft than its name says")
    return document


def _aircraft_facts(document: dict) -> dict[str, str]:
    """From the aircraft database of the archive's operator, not transmitted by the aircraft."""
    names = {"registration": "r", "typecode": "t"}
    return {column: value for column, key in names.items() if (value := trace.text(document.get(key)))}


def parse_all(
    catalog: Catalog, selection: trace.Selection, groups: list[list[Track]], processes: int
) -> Iterator[GroupResult]:
    """Results in the order of ``groups``. Closing the iterator, or an error, ends the worker processes."""
    processes = min(processes, len(groups))
    if sys.platform == "win32":
        processes = min(processes, 61)  # more are not possible there
    if processes <= 1:
        try:
            for group in groups:
                yield parse_group(catalog, selection, group)
        finally:
            catalog.close()
        return

    # "spawn" also when another method is the default: a fork copies the locks of DuckDB's threads and can hang.
    pool = ProcessPoolExecutor(processes, get_context("spawn"), _start_worker, (catalog, selection))
    running: deque[Future[GroupResult]] = deque()
    waiting = iter(groups)
    try:
        while True:
            while len(running) < 2 * processes and (group := next(waiting, None)) is not None:
                with _hidden_main_module():
                    running.append(pool.submit(_work, group))
            if not running:
                return
            yield running.popleft().result()
    except BrokenProcessPool:
        raise ReaderError(
            "A process that reads trace files was ended from outside, probably because memory ran out. "
            "Try again with fewer threads (option threads)."
        ) from None
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


@contextmanager
def _hidden_main_module() -> Iterator[None]:
    """Keep new processes from running the user's script a second time.

    Python starts a process by importing the main script again, which repeats the import in every script without
    ``if __name__ == "__main__"``. The workers need nothing from that script.
    """
    main = sys.modules["__main__"]
    sys.modules["__main__"] = types.ModuleType("__main__")
    try:
        yield
    finally:
        sys.modules["__main__"] = main


_catalog: Catalog
_selection: trace.Selection


def _start_worker(catalog: Catalog, selection: trace.Selection) -> None:
    global _catalog, _selection
    _catalog, _selection = catalog, selection
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C reaches all processes; the parent decides
    threading.Thread(target=_exit_with_parent, daemon=True).start()


def _exit_with_parent() -> None:
    """Without this, workers would wait forever after their parent was killed."""
    parent = parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


def _work(group: list[Track]) -> GroupResult:
    return parse_group(_catalog, _selection, group)
