"""Write the chunks of a dataset as plain buffers, so that the benchmark needs no server.

    uv run --project packages/visualizair --no-sync --with numpy \\
        python web/tracks/bench/convert.py DATASET LEVEL TARGET [--by hour|day]

Every chunk becomes one file with the buffers of ``TrackChunk`` one after the other: position, altitude, time, rates, meta.
"""

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import visualizair

MISSING_ALTITUDE = -99999
MISSING_RATE = -32768
FIRST, LAST = 2, 1


def buffers(table, flight_ids: np.ndarray, epoch: float) -> dict:
    def numbers(name: str) -> np.ndarray:
        return table[name].cast("double").to_numpy(zero_copy_only=False)

    def rate(name: str, factor: int) -> np.ndarray:
        scaled = np.round(numbers(name) * factor)
        return np.where(np.isnan(scaled), MISSING_RATE, np.clip(scaled, -32767, 32767)).astype("<i2")

    flight = table["flight_id"].to_numpy()
    first = np.ones(len(flight), bool)
    first[1:] = flight[1:] != flight[:-1]
    first |= table["gap_before"].to_numpy(zero_copy_only=False).astype(bool)
    last = np.append(first[1:], True)
    time = table["timestamp"].cast(pa.timestamp("us", "UTC")).cast("int64").to_numpy() / 1e6 - epoch
    altitude = numbers("altitude_m")
    index = np.searchsorted(flight_ids, flight).astype("<u4")
    return {
        "position": np.stack([numbers("longitude"), numbers("latitude")], 1).astype("<f4"),
        "altitude": np.where(np.isnan(altitude), MISSING_ALTITUDE, altitude).astype("<f4"),
        "time": time.astype("<f4"),
        "rates": np.stack([rate("groundspeed_ms", 10), rate("vertical_rate_ms", 100)], 1),
        "meta": index << 2 | first.astype("<u4") * FIRST | last.astype("<u4") * LAST,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("dataset", type=Path)
    parser.add_argument("level", choices=["30s", "5s", "raw"])
    parser.add_argument("target", type=Path)
    parser.add_argument("--by", choices=["hour", "day"], default="hour")
    options = parser.parse_args()
    options.target.mkdir(parents=True, exist_ok=True)

    dataset = visualizair.open(options.dataset)
    flight_ids = np.sort(dataset.flights.project("flight_id").fetchnumpy()["flight_id"])
    days = [row[0] for row in dataset.sql("SELECT DISTINCT start::DATE FROM flights ORDER BY 1").fetchall()]
    chunks = []
    for day in days:
        epoch = dt.datetime.combine(day, dt.time(), dt.UTC).timestamp()
        for hour in range(24) if options.by == "hour" else [None]:
            table = dataset.chunk(day, options.level, hour)
            if not table.num_rows:
                continue
            data = buffers(table, flight_ids, epoch)
            name = f"{day}_{'all' if hour is None else f'{hour:02}'}"
            (options.target / f"{name}.bin").write_bytes(
                b"".join(values.tobytes() for values in data.values())
            )
            chunks.append(
                {
                    "key": name,
                    "level": options.level,
                    "length": table.num_rows,
                    "epoch": epoch,
                    "timeMin": float(data["time"].min()),
                    "timeMax": float(data["time"].max()),
                }
            )
    index = {"flights": len(flight_ids), "chunks": chunks}
    (options.target / "index.json").write_text(json.dumps(index))
    print(f"{sum(chunk['length'] for chunk in chunks):,} points in {len(chunks)} chunks")


if __name__ == "__main__":
    main()
