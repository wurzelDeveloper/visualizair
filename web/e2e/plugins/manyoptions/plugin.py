"""A source with as many options as a large database has, only some of which most people need. It brings nothing."""

import datetime as dt
import sys
import time
from typing import Literal

import visualizair as vz
from pydantic import BaseModel, Field, field_validator

plugin = vz.Plugin(id="manyoptions", api=1, title="Many options")
RARE = {"advanced": True}


class Options(BaseModel):
    date: dt.date = Field(dt.date(2026, 5, 1), title="Day (UTC)")
    start: str = Field("09:00", title="From (UTC)", description="Time of day such as 14:30")
    days: int = Field(0, ge=0, le=31, title="Days", description="In addition to the hours")
    hours: float = Field(1, ge=0, le=24, multiple_of=0.5, title="Hours")
    airport: str = Field(
        "", title="Airport (ICAO code)", description="Such as EDDH. Empty: no airport", max_length=4
    )
    traffic: Literal["around", "flights"] = Field(
        "around",
        title="Traffic",
        description="Around: all within the radius. Flights: only those to or from the airport",
    )
    radius: int = Field(25, ge=5, le=100, title="Radius [NM]")
    min_altitude: int = Field(0, ge=0, le=60_000, title="Lowest altitude [ft]", json_schema_extra=RARE)
    max_altitude: int = Field(
        0, ge=0, le=60_000, title="Highest altitude [ft]", description="0: no limit", json_schema_extra=RARE
    )
    squawk: str = Field(
        "",
        title="Transponder codes",
        description="Up to 20, such as 7000",
        max_length=100,
        json_schema_extra=RARE,
    )
    aircraft: str = Field(
        "",
        title="Aircraft",
        description="Up to 50 ICAO 24-bit addresses",
        max_length=500,
        json_schema_extra=RARE,
    )
    every: Literal[1, 2, 5, 10, 30] = Field(1, title="One position every ... seconds", json_schema_extra=RARE)

    @field_validator("squawk")
    @classmethod
    def _codes(cls, value: str) -> str:
        if any(set(code) - set("01234567") or len(code) != 4 for code in value.replace(",", " ").split()):
            raise ValueError("needs codes of four digits from 0 to 7, such as 7000")
        return value


@plugin.trajectory_source
class ManyOptions:
    id = "many-options"
    title = "A closed database"
    note = "Past days, for people who have applied."
    licence = vz.Licence("CC0-1.0", redistributable=True)
    url = "https://closed.example.org"
    hosts = ("closed.example.org",)
    keys_url = "https://closed.example.org/apply"
    area = "optional"
    Options = Options

    def estimate(self, options, area):
        if not options.airport and not options.aircraft and area is None:
            raise vz.DownloadError("Choose an airport, a list of aircraft or an area.", "area")
        return vz.Estimate("About 1 query.", name=f"closed-{options.date}")

    def fetch(self, ctx, options):
        """Until somebody cancels it. Then it could not clean up."""
        try:
            while True:
                ctx.progress(0.1, "The query runs")
                time.sleep(0.05)
        except BaseException:
            print("The query may still run. Look at https://closed.example.org/ui", file=sys.stderr)
            raise
