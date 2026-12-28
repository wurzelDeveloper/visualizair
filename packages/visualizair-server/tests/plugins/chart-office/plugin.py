"""Offers aeronautical data like openAIP, but from a folder: the tests never use the network.

What the "server" of a country does is in ``<country>.txt``; without one it gives ``<country>.geojson``.
"""

import datetime as dt
import os
import time
from pathlib import Path

import visualizair as vz
from visualizair.aero import store

plugin = vz.Plugin(id="chart-office", api=1)


@plugin.aero_source
class ChartOffice:
    id = "office"
    title = "Chart office"
    licence = vz.aero.Licence("CC0-1.0", "Chart office")
    url = "https://office.example.org"
    note = "Made up for the tests."
    hosts = ("office.example.org",)

    def countries(self):
        return ["AT", "CH", "DE", "FR", "IT"]

    def fetch(self, ctx, country):
        folder = Path(os.environ["CHART_OFFICE"])
        behaviour = folder / f"{country}.txt"
        text = behaviour.read_text() if behaviour.exists() else ""
        (folder / f"{country}.asked").write_text(str(os.getpid()))
        if text.startswith("until "):
            while not (folder / text.removeprefix("until ")).exists():
                time.sleep(0.02)
        if text == "wait":
            time.sleep(60)
        if text == "wait untidily":
            # As if the interruption of a cancel had come while the program itself was cleaning up.
            store.new_folder()
            time.sleep(60)
        while text == "stubborn":
            try:
                time.sleep(1)
            except BaseException:
                pass
        if text == "leave":
            os._exit(4)
        if text == "gone":
            raise vz.aero.AeroError("The chart office does not answer. Try again later")
        if text == "mistake":
            return {}["missing"]
        print(f"sent {country}")
        now = dt.datetime.now(dt.UTC)
        file = folder / f"{country}.geojson"
        return [vz.aero.Document(file, file.name, retrieved=now, licence=self.licence, country=country)]
