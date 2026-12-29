import datetime as dt
from pathlib import Path

import pytest

import visualizair as vz
from visualizair.limits import processors
from visualizair.sources import ImportOptions, ReaderError


def test_threads_are_limited_to_the_processors_of_this_computer(tmp_path):
    # Never start an import here: without the limit it would start this many threads.
    limit = processors()
    assert ImportOptions(threads=limit).threads == limit
    with pytest.raises(ValueError, match="at most"):
        ImportOptions(threads=limit + 1)


def test_the_message_about_threads_reaches_the_user(tmp_path):
    file = tmp_path / "x.csv"
    file.write_text("time,icao24,lat,lon\n")
    with pytest.raises(ReaderError, match="processors"):
        vz.inspect(file, threads=100_000)


NUMBERS = [name for name, field in ImportOptions.model_fields.items() if field.annotation is float]


@pytest.mark.parametrize("name", NUMBERS)
def test_no_option_can_be_infinite(name):
    with pytest.raises(ValueError, match="finite"):
        ImportOptions(**{name: float("inf")})


@pytest.mark.parametrize("text", ["20250710", "2025-07-10", " 2025-07-10T00:00Z ", dt.date(2025, 7, 10)])
def test_dates_are_dates(text):
    assert ImportOptions(start=text).start == dt.datetime(2025, 7, 10, tzinfo=dt.UTC)


@pytest.mark.parametrize("number", [20250710, 1752105600.0, "1752105600", "yesterday"])
def test_a_number_is_no_time(number):
    with pytest.raises(ValueError, match="2025-07-10T06:00"):
        ImportOptions(end=number)


def test_a_profile_may_be_a_path():
    assert ImportOptions(profile=Path("my.toml")).profile == "my.toml"
