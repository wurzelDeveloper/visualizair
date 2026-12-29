"""Reads files ending in .slow, whose text says what goes wrong."""

import datetime as dt
import os
import time

import pyarrow as pa
import visualizair as vz
from visualizair import patient
from visualizair.sources.base import InputColumn, Inspection, TrackData

plugin = vz.Plugin(id="slow-reader", api=1)


def in_use(path, target):
    raise PermissionError(13, "in use", str(path))


@plugin.trajectory_reader
class SlowReader:
    id = "slow"
    title = "Slow reader"

    def inspect(self, con, inputs, options):
        if any(path.suffix != ".slow" for path in inputs):
            return None
        text = inputs[0].read_text()
        if text == "wait for inspection":
            time.sleep(60)
        columns = [InputColumn("time", "t"), InputColumn("latitude", "y"), InputColumn("longitude", "x")]
        return Inspection("slow", "test", list(inputs), columns, source_name=str(os.getpid()))

    def read(self, inspection, options, ctx):
        text = inspection.files[0].read_text()
        ctx.progress(0.5, f"Slow {os.getpid()}")
        if text == "wait":
            time.sleep(60)
        while text == "stubborn":
            try:
                time.sleep(1)
            except BaseException:
                pass
        if text == "leave":
            os._exit(4)
        if text == "in use":  # as on Windows, if another program has a file of the old dataset open
            patient.rename = in_use
        if text == "left open":  # as on Windows, if this reader has a file open in the work folder
            patient.remove_folder = lambda folder: False
            raise ValueError("a mistake")
        if text == "mistake":
            return {}["missing"]
        rows = [
            {"timestamp": dt.datetime(2026, 5, 1, tzinfo=dt.UTC) + dt.timedelta(seconds=5 * i)}
            | {"latitude": 53 + i / 200, "longitude": 10.0, "track_key": "a", "icao24": "3c0001"}
            for i in range(100)
        ]
        return TrackData(pa.Table.from_pylist(rows))
