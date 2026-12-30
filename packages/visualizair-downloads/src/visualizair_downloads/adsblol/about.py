"""What all sources of adsb.lol have in common."""

from __future__ import annotations

import datetime as dt

from visualizair import DownloadError

URL = "https://www.adsb.lol"
#: GitHub sends downloads on to its storage.
HOSTS = (
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
FIRST_DAY = dt.date(2023, 2, 16)


def check_day(day: dt.date) -> None:
    """Without the network: can there be a recording of this day?"""
    if day < FIRST_DAY:
        raise DownloadError(f"The recordings of adsb.lol begin on {FIRST_DAY}.", "date")
    if day >= dt.datetime.now(dt.UTC).date():
        raise DownloadError(
            f"{day} is not over yet. adsb.lol publishes a day early on the next morning (UTC).", "date"
        )
