"""What a computer or container has, as DuckDB reports it."""

import os

import pytest

from visualizair import limits


@pytest.fixture
def reported(monkeypatch):
    """DuckDB says so many threads, and 80 % of the memory."""

    def report(threads: int, limit: str) -> None:
        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *error):
                pass

            def execute(self, query):
                return self

            def fetchall(self):
                return [(threads, limit)]

        monkeypatch.setattr(limits.duckdb, "connect", Connection)
        limits._found.cache_clear()

    yield report
    limits._found.cache_clear()


def test_a_task_gets_what_it_wants_or_its_share(reported):
    reported(4, "1.6 GiB")  # a container with 2 GiB
    assert limits.memory(4_000_000_000, 1 / 2) == pytest.approx(1024**3, rel=0.01)
    assert limits.memory(500_000_000, 1 / 2) == 500_000_000
    reported(4, "800.0 MiB")
    assert limits.memory(4_000_000_000, 1 / 4) == pytest.approx(1000 * 1024**2 / 4, rel=0.01)


@pytest.mark.skipif(not hasattr(os, "sched_getaffinity"), reason="this system does not tell")
def test_processors_follow_the_limit_and_the_allowed_ones(reported, monkeypatch):
    monkeypatch.setattr(limits.os, "sched_getaffinity", lambda process: {4, 5, 6})
    reported(2, "8.0 GiB")
    assert limits.processors() == 2
    reported(16, "8.0 GiB")
    assert limits.processors() == 3


def test_the_real_answer_of_duckdb_is_understood():
    limits._found.cache_clear()
    assert limits.processors() >= 1
    assert limits.memory(10**18, 1) > 100_000_000
