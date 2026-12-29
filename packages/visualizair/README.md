# visualizair

The Python engine of visualizAIR. It imports recorded air traffic, cleans it, splits it into flights, stores it as
Parquet files, and answers queries. The reasons behind the design are in
[the architecture](../../docs/architecture.md), section 3.

This is the reference for notebooks and the command line. If you are new, start with
[Getting started](../../docs/getting-started.md).

## Install

[Getting started](../../docs/getting-started.md#3-with-python) installs the engine together with the page. For notebooks alone the
engine is enough. In the root of the repository, with Python 3.11 to 3.14:

```sh
python3 -m venv "${HOME}/visualizair-env"
. ~/visualizair-env/bin/activate
pip install ./packages/visualizair
```

On Windows, type this in PowerShell instead of the first two lines. The second line allows the third one, in this window only.
If `py --version` shows a Python newer than 3.14, write `py -3.14`:

```powershell
py -m venv "$HOME\visualizair-env"
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
& "$HOME\visualizair-env\Scripts\Activate.ps1"
```

With Docker, every command below works behind `docker run --rm -v vz-data:/data visualizair`, see
[Docker](../../docs/docker.md#commands).

## Import OpenSky files

For a dataset to try things with, `visualizair testdata example` of the package
[visualizair-testdata](../visualizair-testdata/README.md) makes an invented day.

Any table with one row per position works: CSV (also `.csv.gz`), Parquet or Feather, straight from OpenSky or saved by
`traffic` or `pyopensky`. First look, then import:

```sh
visualizair inspect data/EDDH
visualizair import data/EDDH --out eddh
```

`inspect` writes nothing. It shows which column was taken for what, in which unit, and why. If something is unclear,
such as feet or metres, it asks, and shows the flag that answers the question.

The same from a notebook:

```python
import visualizair as vz

vz.inspect("data/EDDH")
ds = vz.import_tracks("data/EDDH", "eddh")
```

Put each area in a folder of its own (`data/EDDH`, `data/EDDB`) and pass the folder above. The import then finds the
borders of each area separately, and does not mistake a track that is cut there for a landing.

Files without an aircraft address need another column that tells the tracks apart: `--key callsign_id`. `inspect` warns
if the column mixes several aircraft.

CSV files must be UTF-8, with the column names in the first line and decimal points. Lines that cannot be read are
counted and left out; if they are more than 1 %, or if a quote is never closed, the import stops and names the line.

## Import adsb.lol archives

Download the parts of a day (`...tar.aa`, `...tar.ab`) into one folder. Do not join or unpack them. A day covers the
whole world, so cut out what you need:

```sh
visualizair import adsblol/2026-09-18 --out germany --area 5.5,47,15.5,55.5
```

`visualizair testdata adsblol 2026-09-18 --area 5.5,47,15.5,55.5 --out germany` does both, download and import.

Several processes read the archive. Scripts and notebooks need nothing special for this.

## Ask questions

```python
ds = vz.open("eddh")

ds.flights.filter("altitude_max_m < 1500").limit(5)

ds.sql("""
    SELECT start::DATE AS day, count(*) AS flights, count(DISTINCT icao24) AS aircraft
    FROM flights GROUP BY day ORDER BY day
""").to_arrow_table()

ds.points("5s", start="2025-07-10 06:00", end="2025-07-10 07:00", area=(9.9, 53.5, 10.1, 53.7))
```

Results are DuckDB relations: add `.filter(...)` or `.aggregate(...)`, and fetch with `.to_arrow_table()`,
`.fetchall()` or, with pandas installed, `.df()`. All times are UTC. Your own files can be joined by their path:

```python
ds.sql("SELECT callsign, rules FROM flights JOIN 'my-classification.csv' USING (flight_id)")
```

| View in `ds.sql` | One row per |
|---|---|
| `flights` | flight: callsign, aircraft, times, box, how it starts and ends |
| `points` | position, every one that was received |
| `points_5s` | about 5 seconds; good for maps |
| `points_30s` | about 30 seconds, plus the points where the track turns by more than 10 degrees |
| `coverage` | hour and input folder, with 0 for hours without data |
| `airports`, `runways` | airport, or direction of a runway, of the world, from OurAirports |
| `airspaces`, `airspace_volumes`, `navaids`, `aero_points` | what you have added with `visualizair aero`, see below |

Queries can also use `distance_m(lat1, lon1, lat2, lon2)`, and `hex_cell(longitude, latitude, level)` to count in
hexagons. [The guide for plugins](../../docs/plugins.md#the-data-views-and-columns) lists all views, columns and
functions.

Six things to know before counting:

- **Seconds, not rows.** Rows are unevenly spaced. For time spent somewhere, use `sum(dt_s)`: the seconds a row stands
  for. The total is the same at every level.
- **`plausible`.** Impossible positions stay in `points` with `plausible = false`. The coarser levels leave them out.
- **`altitude_plausible`.** A wrong altitude does not make the position wrong. Such rows stay on the line, with
  `altitude_plausible = false` in `points` and without an altitude in the coarser levels. `altitude_min_m` and
  `altitude_max_m` of a flight ignore them. Short errors are found, a few on rows marked as on the ground are not.
- **`gap_before`.** Draw no line to a row where this is true. The time in between was not observed.
- **`start_reason`, `end_reason`.** `ground` means seen on the ground. `area_edge`, `altitude_limit` and `time_edge`
  mean the data ends there, not the flight. `air` means that reception began or ended in the air, often just above a
  runway.
- **`flight_id`** is valid in one dataset only, because flights are numbered by start time. To find a flight again in
  another import, use `track_key` and `start`.

Ground vehicles are left out unless you set `include_vehicles`. The manifest says how many there were. Only sources that
state the category or type, such as adsb.lol, allow this.

SI units are stored; queries also offer `altitude_ft`, `geoaltitude_ft`, `groundspeed_kt` and `vertical_rate_fpm`. A
column with one value per flight, such as your own classification, is in `flights`. Other extra columns are in
`points`.

## Run an analysis

```python
result = vz.run("density.map", ds, width_km=5)  # time flown per km², in hexagons
result  # in a notebook: facts, tables, pictures
result.show()  # on the map of an open page, see below

vz.run("airports.movements", ds, scope=vz.Scope(start="2025-07-10", end="2025-07-11"))
```

In a shell, `visualizair plugin list` names all analyses with their parameters, and `visualizair run` starts one:

```sh
visualizair run airports.movements eddh --set per=day --out movements
```

The filters of the page are there as well: `scope=vz.Scope(...)` in Python, flags in a shell. Only flights that landed on
runway 23 of Hamburg on a weekday morning:

```sh
visualizair run density.map eddh --days Mon-Fri --time 06:00-09:00 --zone Europe/Berlin --attributes airports.runways "movement = 'landing' AND airport = 'EDDH' AND runway = '23'"
```

`airports.runways` is an **attribute of flights**: a table with one row for each landing and take-off, that a plugin
calculates once per dataset. `vz.attributes("airports.runways", ds)` returns it, and in a shell `visualizair
attributes airports.runways eddh --out runways` writes it as CSV and Parquet. Where the runway is not clear,
the row has none: about one in four on a day over Germany. Its notes say how many; give that number with any share per
runway.

An analysis of your own is a Python function that asks for data in SQL and returns tables, layers and charts. It works
in a notebook, in the shell and in the page. `visualizair plugin new my-analysis` creates an example that works, and
[the guide](../../docs/plugins.md) explains it. The two analyses above are written the same way; they are in
[`src/visualizair/bundled`](src/visualizair/bundled).

`about.json` in the folder of `--out` names the source, its licence and the filters.

## Export flights and positions

What the filters leave, as files for other programs. The filters are those of `run`:

```sh
visualizair export eddh --out low --altitude-max-ft 3000 --days Mon-Fri --time 06:00-09:00 --zone Europe/Berlin --whole-flights
visualizair export eddh --out for-qgis --format geojson --level 30s
```

```python
vz.export(ds, "low", scope=vz.Scope(altitude_max_m=1000), whole_flights=True)
```

| Option | Meaning |
|---|---|
| `--format` | `parquet` (default) or `csv`: tables `flights` and `points`, which can be imported again. `geojson`: one line per flight. `traffic`: one Parquet file for `Traffic.from_file` of the library `traffic` |
| `--level` | `raw` (default), `5s` or `30s` |
| `--flights-only` | without positions |
| `--whole-flights` | all positions of each flight that passes, not only those inside the limits of time and altitude |
| `--implausible` | keep impossible positions and altitudes, with their marks. Only with `raw` |
| `--overwrite` | replace an older export. Refused if other files, or the dataset itself, lie in its folder |

`README.txt` in the folder explains every column with its unit, and says source, licence and filters. If the data must not be
passed on, this is its first line. `about.json` says the same for programs.

`visualizair import low --out again` reads a Parquet or CSV export without a question, with the same flights, sources and
licences. Take the folder, not a single file. What you state with `--source-name` or `--licence` adds to what the export knows
about its origin and never replaces it. Three traps:

- Other programs take `icao24`, `track_key` and `squawk` in a CSV file for numbers and change them. Read them as text, as
  `README.txt` shows, or use Parquet.
- With an altitude filter, export with `--whole-flights` if you want to analyse the export again. Positions on the ground
  often have no altitude, so they are cut away, and with them the evidence for a landing.
- A folder that contains several exports becomes one dataset. It names all their sources, and the strictest licence decides.

Real days with 6 million positions take 3 seconds as Parquet and 6 as CSV.

## Airspaces and navaids

`fetch` downloads from openAIP, by country. It is the only command that uses the internet. `add` takes files with AIXM 5.1 or GeoJSON, and `inspect`
shows what is in one:

```sh
visualizair aero fetch DE AT
visualizair aero inspect airspaces.xml
visualizair aero add airspaces.xml --title "My country"
visualizair aero list
```

They are kept in `visualizair/aero` in your data folder and are then in the views of every dataset that you open.
`ds.flights_through(set, uid)` finds the flights inside an airspace, in area and height at the same time. [What the
data can and cannot tell](../../docs/airspaces.md) explains sources, licences and heights.

## See it

The package [visualizair-server](../visualizair-server/README.md) adds the command `visualizair serve eddh`, which shows
datasets on a map in the browser. `visualizair.style` reads the same style file as the page, so that figures get the
same colours ([how to write one](src/visualizair/style/README.md)). `visualizair.render` makes the compact Arrow tables
that the map draws.

## Options that matter

In Python they are arguments (`gap_s=300`), on the command line flags (`--gap-s 300`).
`visualizair import --help` lists all of them.

| Option | Default | Meaning |
|---|---|---|
| `area` | all | west, south, east, north in degrees |
| `start`, `end` | all | first moment to keep, first moment not to keep (UTC) |
| `units` | measured | `units={"altitude": "ft"}` or `--unit altitude=ft`, if you know better |
| `columns` | by profile | `columns={"time": "t"}` or `--column time=t` |
| `key` | aircraft address | column that tells tracks apart if there is no address |
| `max_position_age_s` | 15 | older positions are removed; OpenSky repeats the last one for minutes |
| `gap_s` | 600 | a longer gap ends a flight if the aircraft was slow across it ... |
| `slow_factor` | 0.25 | ... slower than this share of its usual speed before and after; 1 = every gap ends the flight |
| `max_gap_s` | 21600 | a gap longer than this always ends the flight |
| `line_gap_s` | 120 | a longer hole inside a flight is not drawn |
| `include_vehicles` | no | keep ground vehicles |
| `include_never_airborne` | yes | keep aircraft that were only seen on the ground |
| `licence`, `source_name` | by reader | stored with the data; state them if the reader cannot know. An export keeps its own |
| `memory_limit`, `threads` | 4GB, or half of what the computer or container has if that is less; automatic | reading archives needs up to about 0.3 GB per thread on top |

The folder of a dataset appears only when the import is complete. `manifest.json` in it holds every option, unit and
licence, and how many rows each step removed. During the import, the disk needs free space of about three to six times
the size of the finished dataset, and more with a small `memory_limit`.

## Write a profile for your own tables

If `inspect` does not understand a table, describe it in a small text file:

```toml
# my-radar.toml
title       = "Radar log of our lab"
source_name = "Lab radar"
ignore      = ["row_number"]           # columns not worth keeping

[match]
columns = ["t", "track_no", "lat", "lon", "fl"]   # the file must have these

[columns]
time      = "t"
latitude  = "lat"
longitude = "lon"
altitude  = { column = "alt_ft", unit = "ft" }                # one unit: documented, and checked
groundspeed = { column = "speed", unit = ["kt", "m/s"] }      # several: the import measures which one it is
callsign  = ["callsign", "flight"]                            # the first one present is used
```

```python
ds = vz.import_tracks("log.csv", "radar", profile="my-radar.toml", key="track_no")
```

The bundled profiles in [`src/visualizair/profiles`](src/visualizair/profiles) are good starting points. A misspelt role
or unit gives a message that lists the possible ones, and `inspect` names the columns of your profile that no file has.

## Write a reader for anything else

A reader turns files into rows with fixed names and SI units, listed in [`model.py`](src/visualizair/model.py). It
does not clean, split or remove duplicates. The engine does that, the same way for every source. Further columns are
allowed if they are listed in `extras`.

```python
import csv
import datetime as dt

import pyarrow as pa

import visualizair as vz
from visualizair.model import FT, POINT_SCHEMA
from visualizair.sources import Inspection, TrackData, register


@register
class LoggerReader:
    """Lines such as: 1789730000;3c0001;53.63;9.99;1200"""

    id = "my-logger"
    title = "Files of my logger"

    def inspect(self, con, inputs, options):
        files = [path for path in inputs if path.suffix == ".log"]
        if not files:
            return None  # not for this reader
        return Inspection(reader=self.id, variant="log v1", files=files)

    def read(self, inspection, options, ctx):
        rows = []
        for path in inspection.files:
            for line in csv.reader(path.open(), delimiter=";"):
                if len(line) != 5:
                    ctx.count("unreadable_line", 1)  # report what is lost
                    continue
                time, address, latitude, longitude, altitude_ft = line
                rows.append(
                    {
                        "track_key": address,
                        "icao24": address,
                        "timestamp": dt.datetime.fromtimestamp(float(time), dt.UTC),
                        "latitude": float(latitude),
                        "longitude": float(longitude),
                        "altitude_m": float(altitude_ft) * FT,
                    }
                )
        return TrackData(points=pa.Table.from_pylist(rows, schema=POINT_SCHEMA))


ds = vz.import_tracks("flight.log", "logged")
```

`points` may also be a relation made with `ctx.con`, which suits large tables. For large archives, build a
`pa.RecordBatchReader` from a generator, so that nothing has to fit into memory. The complete interface, with questions
to the user, licences and tables of aircraft and flights, is in
[`sources/base.py`](src/visualizair/sources/base.py). To make a reader available in the command line as well, install it
as a package with an entry point in the group `visualizair.trajectory_readers`.

## Develop

In this folder:

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests use small synthetic tracks and made-up airspaces only. Never add recorded data: most of it may not be passed on,
and it names aircraft. The same holds for real aeronautical files. Some tests read them if `VISUALIZAIR_AERO_SAMPLES`
names a folder that has them, and are skipped otherwise.
