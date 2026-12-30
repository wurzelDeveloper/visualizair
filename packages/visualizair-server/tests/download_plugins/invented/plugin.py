"""Two invented sources of recordings for the tests of server and page. They never use the network.

``invented-days`` needs nothing. ``invented-live`` needs an area, two keys and consent to its terms. Both make straight
flights northwards. A key with "wrong" in it is refused.

If ``INVENTED_DOWNLOADS`` names a folder, the file ``behaviour.txt`` in it says what goes wrong (see ``_behave``), and
``asked.jsonl`` gets a line for every download. A key is never written there, only whether it arrived.
"""

import csv
import datetime as dt
import json
import os
import re
import time
from pathlib import Path
from typing import Literal

import visualizair as vz
from pydantic import BaseModel, Field, field_validator

plugin = vz.Plugin(id="invented", api=1, title="Invented sources", description="Made up for the tests.")

HALVES = ("first.csv", "second.csv")
#: Where the behaviour "sign in" sends the user. The last part belongs to one person.
SIGN_IN = "https://invented.example.org/sign-in/one-time-7f3a9c21d4"
BOX = vz.Area(west=9, south=52.5, east=11, north=54)


class Choice(BaseModel):
    date: dt.date = Field(dt.date(2026, 5, 1), title="Day (UTC)")
    start: str = Field("10:00", title="Start (UTC)", description="such as 14:30")
    flights: int = Field(4, ge=1, le=40, title="Flights")
    quality: Literal["coarse", "fine"] = Field("coarse", title="Positions")

    @field_validator("start")
    @classmethod
    def _time(cls, value: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("write the time like 14:30")
        return value


class Invented:
    url = "https://invented.example.org/about"
    hosts = ("invented.example.org",)
    Options = Choice

    def estimate(self, options, area):
        if options.date > dt.date(2026, 12, 31):
            raise vz.DownloadError("Invented flights end on 2026-12-31.", "date")
        megabytes = options.flights * (3 if options.quality == "fine" else 1)
        return vz.Estimate(
            f"About {megabytes} MB, which nobody sends.", 1000 * megabytes, f"{self.id}-{options.date}"
        )

    def fetch(self, ctx, options):
        values = [ctx.key(key.variable) for key in self.keys]
        first, second = (ctx.folder / name for name in HALVES)
        _note(self.id, ctx, options, continued=first.exists(), keys=len(values))
        if any("wrong" in value for value in values):
            raise vz.DownloadError(f"{self.title} does not accept your key. Check it and save it again.")
        ctx.progress(0, "Asking invented.example.org")
        if not first.exists():
            _write(first, options, ctx.area or BOX, 0)
        ctx.progress(0.5, "Downloading the second half")
        note = _behave(ctx, values)
        _write(second, options, ctx.area or BOX, 1)
        ctx.progress(1, "Downloaded")
        return vz.Download(
            [first, second],
            {"units": {"altitude": "m", "groundspeed": "m/s"}},
            [note] if note else ["The invented hour 03:00 is missing."],
        )


@plugin.trajectory_source
class InventedDays(Invented):
    id = "invented-days"
    title = "Invented days"
    note = "Flights that a program has made up, for the tests."
    licence = vz.Licence("CC0-1.0", "The inventor of the flights", redistributable=True)
    area = "optional"
    keys = ()


@plugin.trajectory_source
class InventedLive(Invented):
    id = "invented-live"
    title = "Invented live"
    note = "The same flights, for people with a key."
    licence = vz.Licence(
        "Invented terms: only for tests",
        "Invented et al. (2026), Flights that nobody flew",
        "https://invented.example.org/terms",
        redistributable=False,
    )
    area = "required"
    keys = (
        vz.Key("INVENTED_USER", "Name of the user", "Any name", secret=False),
        vz.Key("INVENTED_KEY", "Key", "Without the word wrong"),
    )
    keys_url = "https://invented.example.org/keys"
    terms = "The flights may be used for tests only. See https://invented.example.org/terms"

    def keys_from_file(self, text):
        found = json.loads(text)
        return {"INVENTED_USER": found["user"], "INVENTED_KEY": found["key"]}


def _folder():
    return Path(os.environ["INVENTED_DOWNLOADS"]) if os.environ.get("INVENTED_DOWNLOADS") else None


def _note(source, ctx, options, **more):
    if folder := _folder():
        area = ctx.area and ctx.area.model_dump()
        line = {"source": source, "pid": os.getpid(), "area": area, "folder": str(ctx.folder), **more}
        with (folder / "asked.jsonl").open("a") as file:
            file.write(json.dumps({**line, "options": options.model_dump(mode="json")}) + "\n")


def _behave(ctx, values):
    """Between the two halves. Returns a note, usually none."""
    folder = _folder()
    place = folder and folder / "behaviour.txt"
    text = place.read_text().strip() if place and place.exists() else ""
    if text.startswith("until "):  # a file with this name appears in the folder
        while not (folder / text.removeprefix("until ")).exists():
            ctx.progress(0.5, "Waiting for the second half")
            time.sleep(0.02)
    elif text.startswith("sign in "):  # until a file with this name appears in the folder
        ctx.sign_in(SIGN_IN, "Invented asks you to sign in.")
        while not (folder / text.removeprefix("sign in ")).exists():
            ctx.progress(0.5, "Waiting for your sign-in")
            time.sleep(0.02)
        ctx.sign_in(None)
        return f"Signed in at {SIGN_IN}"  # careless: the address must not be kept
    elif text == "wait":
        time.sleep(60)
    elif text == "stubborn":  # does not notice a cancel
        while True:
            try:
                time.sleep(1)
            except BaseException:
                pass
    elif text == "leave":
        os._exit(4)
    elif text == "break":  # the next try continues with the second half
        raise vz.DownloadError("The connection to invented.example.org broke.")
    elif text == "mistake":
        return {}["missing"]
    elif text.startswith("leak "):
        return _leak(text.removeprefix("leak "), ctx, values[-1])
    return None


def _leak(how, ctx, key):
    """Everything that a careless source can do with a key."""
    address = f"https://invented.example.org/data?key={key}"
    if how == "message":
        raise vz.DownloadError(f"{address} does not answer")
    if how == "traceback":
        try:
            raise ValueError(f"bad address {address}")
        except ValueError as error:
            raise RuntimeError("It did not work") from error
    if how == "print":
        print(f"GET {address}")
        raise RuntimeError("Look at what was printed")
    if how == "progress":
        ctx.progress(0.6, f"Asking {address}")
        time.sleep(0.5)
        return None
    if how == "note":
        return f"Downloaded from {address}"
    raise ValueError(f"_leak knows no {how!r}")


def _write(file, options, area, half):
    """Every second flight. Beside it first, so that a file that is there is complete."""
    begin = dt.datetime.combine(options.date, dt.time.fromisoformat(options.start), dt.UTC)
    step = 5 if options.quality == "fine" else 10
    height = min(area.north - area.south, 0.6)
    width = area.east - area.west
    new = file.with_suffix(".new")
    with new.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["time", "icao24", "lat", "lon", "baroaltitude", "velocity", "callsign"])
        for i in range(half, options.flights, 2):
            east = area.west + width * (i + 1) / (options.flights + 1)
            for second in range(0, 600, step):
                time_s = int(begin.timestamp()) + 300 * i + second
                north = area.south + height * (0.05 + 0.9 * second / 600)
                speed = round(0.9 * height * 111_195 / 600, 1)
                writer.writerow(
                    [time_s, f"3d{i:04x}", round(north, 6), round(east, 6), 1000 + 100 * i, speed, f"INV{i}"]
                )
    new.replace(file)
