"""Small invented recordings for the end-to-end tests.

    python make_dataset.py FOLDER

``day``: the flights that the tests look for (ACR1, LOW2, HOP3) and 40 more in the north. ``evening``: three flights.
``landings``: nine flights between three airports. ``incoming`` is imported by the page itself.
``more/days``: two flights on each of four days, a Friday to a Monday.
``more/columns``: fifteen flights with squawks and with columns that the engine does not know.
``private/unknown``: like ``evening``, but nobody has said what may be done with it.
"""

import datetime as dt
import math
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import visualizair as vz

DAY = dt.datetime(2026, 5, 1, tzinfo=dt.UTC)
STEP_S = 10


def flight(
    number: int, callsign: str, typecode: str, rules: str, *, hour: float, minutes: float, start, end, top_ft
):
    """Rows of a straight flight that climbs in the first and descends in the last fifth."""
    steps = int(minutes * 60 / STEP_S)
    miles = 60 * math.hypot(end[1] - start[1], (end[0] - start[0]) * math.cos(math.radians(start[1])))
    speed_kt = miles / (minutes / 60)
    for i in range(steps + 1):
        share = i / steps
        level = min(1.0, share * 5, (1 - share) * 5)
        yield {
            "timestamp": DAY + dt.timedelta(hours=hour, seconds=i * STEP_S),
            "icao24": f"3c{number:04x}",
            "callsign": callsign,
            "registration": f"D-T{number:03d}",
            "typecode": typecode,
            "longitude": start[0] + share * (end[0] - start[0]),
            "latitude": start[1] + share * (end[1] - start[1]),
            "altitude_ft": round(top_ft * level / 25) * 25.0,
            "groundspeed_kt": round(speed_kt * (0.9 + 0.1 * level), 1),
            "vertical_rate_fpm": 1200.0 if share < 0.2 else -1200.0 if share > 0.8 else 0.0,
            "classification": rules,
        }


def day() -> list[dict]:
    """Every tested flight has a part of the map for itself, so that a click there can only mean this flight."""
    across = list(
        flight(
            1,
            "ACR1",
            "A320",
            "IFR",
            hour=6,
            minutes=60,
            start=(8.0, 51.0),
            end=(12.0, 51.0),
            top_ft=35000,
        )
    )
    # A wrong altitude, which the engine marks as implausible.
    for row in across[180:183]:
        row["altitude_ft"] += 22000
    rows = across
    rows += flight(
        2,
        "LOW2",
        "C172",
        "VFR",
        hour=12,
        minutes=120,
        start=(10.0, 49.2),
        end=(10.0, 52.0),
        top_ft=2000,
    )
    rows += flight(
        3, "HOP3", "C172", "VFR", hour=15, minutes=40, start=(8.5, 49.5), end=(9.3, 49.9), top_ft=3000
    )
    for i in range(40):
        north = 52.3 + 0.015 * i
        rows += flight(
            100 + i,
            f"TST{100 + i}",
            "B738" if i % 2 else "E190",
            "IFR",
            hour=(i * 0.55) % 22.5,
            minutes=70,
            start=(8.0, north),
            end=(12.0, north + 0.1),
            top_ft=20000 + 500 * i,
        )
    return rows


def evening() -> list[dict]:
    rows = []
    for i in range(3):
        rows += flight(
            200 + i,
            f"EVE{i}",
            "A321",
            "IFR",
            hour=18 + i,
            minutes=30,
            start=(9.0, 50.0 + i),
            end=(11.0, 50.5 + i),
            top_ft=30000,
        )
    return rows


def landings() -> list[dict]:
    """Between Frankfurt, Munich and Hamburg."""
    eddf, eddm, eddh = (8.5706, 50.0333), (11.7861, 48.3538), (9.9882, 53.6304)
    legs = [(eddf, eddm)] * 4 + [(eddm, eddf)] * 3 + [(eddf, eddh)] * 2
    rows = []
    for i, (start, end) in enumerate(legs, 1):
        rows += flight(
            200 + i, f"FRA{i}", "A320", "IFR", hour=6 + i, minutes=50, start=start, end=end, top_ft=33000
        )
    return rows


def days() -> list[dict]:
    """On each day one flight at 05:00 UTC, which is 07:00 in Berlin, and one at 20:30, half of it after midnight there."""
    rows = []
    for i, day_name in enumerate(("FRI", "SAT", "SUN", "MON")):
        for part, hour in enumerate((5, 20.5)):
            north = 49.6 + 0.7 * i + 0.3 * part
            rows += flight(
                *(300 + 2 * i + part, f"{day_name}{part + 1}", "A320", "IFR"),
                hour=24 * i + hour,
                minutes=180,
                start=(8.0, north),
                end=(12.0, north),
                top_ft=30000,
            )
    return rows


def squawk(number: int, share: float) -> str | None:
    if number > 7:
        return "2000"
    if number == 7:
        return None
    return "7000" if share < (0.25 if number <= 3 else 0.75) else f"100{number}"


def columns() -> list[dict]:
    """The transponder shows 7000 for a quarter of COL1 to COL3 and for three quarters of COL4 to COL6. COL7 has no code, and
    the others have another one. With so many flights, times and numbers are ranges and not values to tick."""
    rows = []
    for i in range(1, 16):
        north = 49 + i * 0.2
        way = {"start": (8.0, north), "end": (11.0, north), "top_ft": 9000}
        flown = list(
            flight(400 + i, f"COL{i}" if i <= 7 else f"OTH{i}", "C172", "VFR", hour=5 + i, minutes=60, **way)
        )
        for k, row in enumerate(flown):
            share = k / len(flown)
            row |= {
                # The same for the whole flight, so it is a column of the flights.
                "operator": "Alpha Air" if i <= 4 else "Bravo Flug" if i <= 7 else "Charlie",
                "campaign": "spring",
                "inspected": DAY + dt.timedelta(days=i, hours=12),
                "noise": 60.0 + i,
                # Changing during the flight.
                "squawk": squawk(i, share),
                "sector": "South" if share < 0.5 else "North" if i % 2 else "East",
                "temperature": 20.0 + i - 10 * share,
                "steep": share < 0.1 and i <= 2,
            }
        rows += flown
    return rows


def write_receiver(path: Path, altitude: str) -> None:
    """A table to be imported by the page. Whether its altitude is in feet or in metres cannot be told from it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [f"ts,hex,callsign,lon,lat,{altitude}"]
    for n in range(3):
        for i in range(200):
            time = int(DAY.timestamp()) + n * 3600 + i * 10
            rows.append(
                f"{time},3d{n:04x},IMP{n},{9 + i * 0.01:.4f},{50 + n / 2 + i * 0.002:.4f},{3000 + i % 50 * 20}"
            )
    path.write_text("\n".join(rows) + "\n")


def main(folder: Path) -> None:
    write_receiver(folder / "incoming" / "receiver.csv", "alt")
    # A name that nobody can guess.
    write_receiver(folder / "incoming" / "odd.csv", "XH")
    recordings = {
        "datasets/day": day(),
        "datasets/evening": evening(),
        "datasets/landings": landings(),
        "more/days": days(),
        "more/columns": columns(),
        "private/unknown": evening(),
    }
    for name, rows in recordings.items():
        source = folder / "sources" / f"{Path(name).name}.parquet"
        source.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), source)
        vz.import_tracks(
            source,
            folder / name,
            overwrite=True,
            source_name="Invented flights",
            licence=None if name == "private/unknown" else "CC0-1.0",
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
