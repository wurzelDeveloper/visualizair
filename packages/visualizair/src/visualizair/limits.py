"""How many processors and how much memory there are for us. In a container that is its share, not the whole computer:
a program that takes more is ended by the system without a word.
"""

from __future__ import annotations

import os
from functools import cache

import duckdb


def processors() -> int:
    allowed = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    return max(1, min(_found()[0], allowed))


def memory(wish: int, share: float) -> int:
    """Bytes for one task: what it would like to have, but at most this share of all memory."""
    return min(wish, int(_found()[1] * share))


@cache
def _found() -> tuple[int, int]:
    """DuckDB asks the system and looks for the limits of containers. By itself it takes 80 % of the memory."""
    with duckdb.connect() as con:
        threads, limit = con.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit')"
        ).fetchall()[0]
    number, unit = limit.split()
    return threads, int(float(number) * 1024 ** " KMGT".index(unit.removesuffix("iB") or " ") / 0.8)
