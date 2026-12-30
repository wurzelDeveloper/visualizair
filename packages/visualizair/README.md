# visualizair

This is the Python engine of visualizAIR. It imports recorded air traffic, cleans it, splits it into flights, stores
it as Parquet files and answers queries. The reasons behind the design are in
[the architecture](../../docs/architecture.md), section 3.

This page is the reference for notebooks and the command line, so if you are new, start with
[Getting started](../../docs/getting-started.md).

## Install

[Getting started](../../docs/getting-started.md#3-with-python) installs the engine together with the page, but for
notebooks alone the engine is enough. Type this in the root of the repository, with Python 3.11 to 3.14:

```sh
python3 -m venv "${HOME}/visualizair-env"
. ~/visualizair-env/bin/activate
pip install ./packages/visualizair
```

On Windows, type the following in PowerShell instead of the first two lines. Its second line allows the third one to
run, in this window only. If `py --version` shows a Python newer than 3.14, begin the first line with `py -3.14`:

```powershell
py -m venv "$HOME\visualizair-env"
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
& "$HOME\visualizair-env\Scripts\Activate.ps1"
```

With Docker, every command below works behind `docker run --rm -v vz-data:/data visualizair`, as described in
[Docker](../../docs/docker.md#commands).

## Import OpenSky files

If you need a dataset to try things with, `visualizair testdata example` of the package
[visualizair-testdata](../visualizair-testdata/README.md) makes an invented day.

You can import any table with one row per position. It can be CSV (also `.csv.gz`), Parquet or Feather, and come
straight from OpenSky or have been saved by `traffic` or `pyopensky`. Look at the files first, then import them:

```sh
visualizair inspect data/EDDH
visualizair import data/EDDH --out eddh
```

`inspect` writes nothing. It shows which column was taken for what, in which unit, and why. If something is unclear,
such as feet or metres, it asks and shows the flag that answers the question.

In a notebook, the same two steps look like this:

```python
import visualizair as vz

vz.inspect("data/EDDH")
ds = vz.import_tracks("data/EDDH", "eddh")
```

Put each area in a folder of its own (`data/EDDH`, `data/EDDB`) and pass the folder above. The import then finds the
borders of each area separately, and does not mistake a track that is cut there for a landing.

Files without an aircraft address need another column that tells the tracks apart, which you name as in
`--key callsign_id`. If that column mixes several aircraft, `inspect` warns you.

CSV files must be UTF-8, with the column names in the first line and decimal points. Lines that cannot be read are
counted and left out, but if they are more than 1 %, or if a quote is never closed, the import stops and names the
line.

## Import adsb.lol archives

Download the parts of a day (`...tar.aa`, `...tar.ab`) into one folder, and do not join or unpack them. Because a day
covers the whole world, cut out the area that you need:

```sh
visualizair import adsblol/2026-09-18 --out germany --area 5.5,47,15.5,55.5
```

`visualizair download adsblol-day` does both, the download and the import, as the next section shows.

Several processes read the archive, for which scripts and notebooks need nothing special.

## Download from a source

The engine itself knows nobody who offers recordings. Plugins bring the sources, and the package
[visualizair-downloads](../visualizair-downloads/README.md) has those for adsb.lol and the OpenSky Network. These
commands list the sources, explain the options of one, say what a download would cost, and start it:

```sh
visualizair download
visualizair download adsblol-hours --help
visualizair download adsblol-hours --set date=2026-12-29 --set hours=2 --area 5.5,47,15.5,55.5 --dry-run
visualizair download adsblol-hours --set date=2026-12-29 --set hours=2 --area 5.5,47,15.5,55.5 --out two-hours
```

In a notebook, `vz.download` does the same, takes the options as arguments, and returns the dataset:

```python
ds = vz.download("adsblol-hours", "two-hours", date="2026-12-29", hours=2, area=(5.5, 47, 15.5, 55.5))
ds.manifest["download"]  # source, options, area, time, and notes on what was missing
```

If a download breaks, the same command or call goes on with what has arrived, for up to seven days. The files wait in a
hidden folder beside the dataset, so the dataset has to get the same name again. The folder is deleted after the import,
unless you add `--keep` or `keep=True`. Then it becomes `NAME-download`, and a file `import-options.json` in it holds the
units, the source, the licence and the notes of the download. `visualizair import NAME-download --out OTHER` reads it, so
you are not asked for what the source has said already. What you state yourself, such as another `--area`, goes first.

Some sources need a key of yours. `visualizair keys set SOURCE` asks for it and saves it in `visualizair/keys/keys.json`
in your data folder, or you set the environment variable that `--help` names, which goes before the file. A key is never
an argument or an option. If a source has terms, the command asks whether you agree, and Python needs
`accept_terms=True`. [Download flights](../../docs/downloads.md) describes each source, and [Write a
plugin](../../docs/plugins.md#download-flights-from-another-source) how to add one.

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

The results are DuckDB relations, so you can add `.filter(...)` or `.aggregate(...)` and fetch the rows with
`.to_arrow_table()`, `.fetchall()` or, with pandas installed, `.df()`. All times are UTC. Your own files can be joined
by their path:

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
| `airports`, `runways` | airport of the world, or direction of one of its runways, from OurAirports |
| `airspaces`, `airspace_volumes`, `navaids`, `aero_points`, `procedures`, `procedure_legs`, `procedure_turns`, `procedure_holds` | what you have added with `visualizair aero`, see below |

Queries can also use `distance_m(lat1, lon1, lat2, lon2)`, and `hex_cell(longitude, latitude, level)` to count in
hexagons. [The guide for plugins](../../docs/plugins.md#the-data-views-and-columns) lists all views, columns and
functions.

There are six things to know before you count:

- **Count seconds, not rows**, because the rows are unevenly spaced. For time spent somewhere, use `sum(dt_s)`, which
  adds up the seconds that each row stands for. The total is the same at every level.
- **`plausible`** says whether a position is possible. Impossible ones stay in `points` with `plausible = false`,
  while the coarser levels leave them out.
- **`altitude_plausible`** is separate, because a wrong altitude does not make the position wrong. Such rows stay on
  the line, with `altitude_plausible = false` in `points` and without an altitude in the coarser levels, and
  `altitude_min_m` and `altitude_max_m` of a flight ignore them. Short errors are found, but a few on rows marked as
  on the ground are not.
- **`gap_before`** is true where the time before a row was not observed, so draw no line to such a row.
- **`start_reason`** and **`end_reason`** say how a flight starts and ends in the data. `ground` means that the
  aircraft was seen on the ground, whereas `area_edge`, `altitude_limit` and `time_edge` mean that the data ends
  there, not the flight. With `air`, reception began or ended in the air, often just above a runway.
- **`flight_id`** is valid in one dataset only, because flights are numbered by start time. To find a flight again in
  another import, use `track_key` and `start`.

Ground vehicles are left out unless you set `include_vehicles`, and the manifest says how many there were. This works
only with sources that state the category or type, such as adsb.lol.

Values are stored in SI units, but queries also offer `altitude_ft`, `geoaltitude_ft`, `groundspeed_kt` and
`vertical_rate_fpm`. If your files have a column with one value per flight, such as your own classification, you find
it in `flights`, while other extra columns are in `points`.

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

The filters of the page are there as well, as `scope=vz.Scope(...)` in Python and as flags in a shell. This command
takes only the flights that landed on runway 23 of Hamburg on a weekday morning:

```sh
visualizair run density.map eddh --days Mon-Fri --time 06:00-09:00 --zone Europe/Berlin --attributes airports.runways "movement = 'landing' AND airport = 'EDDH' AND runway = '23'"
```

`airports.runways` is an **attribute of flights**: a table with one row for each landing and take-off, which a plugin
calculates once per dataset. In Python, `vz.attributes("airports.runways", ds)` returns it, and in a shell
`visualizair attributes airports.runways eddh --out runways` writes it as CSV and Parquet. Where the runway is not
clear, the row has none, which is the case for about one in four on a day over Germany. The notes of the table say how
many there are, and you should give that number with any share per runway.

Two kinds of attributes need no plugin: `points.squawk` and the other columns that change during a flight, and
[labels](#labels). The first ones have one row per value of a flight and the share of its positions in percent:

```sh
visualizair attributes points.squawk eddh
visualizair run density.map eddh --attributes points.squawk "value = '7000' AND share > 50"
```

An analysis of your own is a Python function that asks for data in SQL and returns tables, layers and charts. It works
in a notebook, in the shell and in the page. `visualizair plugin new my-analysis` creates an example that works, and
[the guide](../../docs/plugins.md) explains it. The two analyses above are written the same way, and you can read them
in [`src/visualizair/bundled`](src/visualizair/bundled).

When you save results with `--out`, `about.json` in that folder names the source, its licence and the filters.

## Labels

Labels are what people say about flights, in columns of your own. They are kept in label sets, which are folders beside
the recordings that several people can copy, share and merge. [Label flights](../../docs/labels.md) explains them with
examples, also in Python (`vz.labels`), and how to make a gold set for machine learning.

| Command | What it does |
|---|---|
| `visualizair labels list`, `labels info SET [RECORDING]` | names all sets; shows columns, values, people and problems of one, and how it meets the flights |
| `visualizair labels me NAME` | sets the short name under which you label |
| `visualizair labels new TITLE`, `labels column SET COLUMN` | makes a set; adds a column, or changes one |
| `visualizair labels import SET FILE` | takes over labels from a table, of people or of a rule |
| `visualizair labels merge COPY SET` | takes in what is new in a copy |
| `visualizair labels export SET RECORDING --out FILE` | writes one row per flight, as CSV or Parquet |

Sets lie in `visualizair/labels` in your data folder. `--labels-from FOLDER` at each command, or the variable
`VISUALIZAIR_LABELS`, adds further places.

## Export flights and positions

An export writes what the filters leave as files for other programs. The filters are those of `run`:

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
| `--overwrite` | replace an older export. Refused if other files, or the dataset itself, lie in its folder, or if somebody has changed the labels in it |
| `--labels SET` | a gold set: only flights with a value in all columns of this [label set](../../docs/labels.md#a-gold-set-for-machine-learning), with the labels as columns. Whole flights unless you add `--no-whole-flights` |
| `--label-column COLUMN` | only this column of the set. Can be repeated |
| `--checked`, `--carried`, `--unlabelled` | only what two people or a decision agree on; also labels of a longer or shorter flight; also flights without a value |
| `--anonymous` | without the names and notes of the people |

`README.txt` in the folder explains every column with its unit, and names the source, the licence and the filters. If
the data must not be passed on, its first line says so. `about.json` says the same for programs.

`visualizair import low --out again` reads a Parquet or CSV export without a question, and the flights, sources and
licences stay the same. Take the folder for this, not a single file. What you state with `--source-name` or
`--licence` adds to what the export knows about its origin and never replaces it. There are three traps:

- Other programs take `icao24`, `track_key` and `squawk` in a CSV file for numbers and change them. Read them as text,
  as `README.txt` shows, or use Parquet.
- If you use an altitude filter and want to analyse the export again, export with `--whole-flights`. Otherwise the
  positions on the ground, which often have no altitude, are cut away, and with them the evidence for a landing.
- A folder that contains several exports becomes one dataset. It names all their sources, and the strictest licence
  decides.

Exporting real days with 6 million positions takes 3 seconds as Parquet and 6 as CSV.

## Airspaces and navaids

`fetch` downloads from openAIP, by country, and is the only one of these commands that uses the internet. `add` takes
files with AIXM 5.1 or GeoJSON, and `inspect` shows what is in one. AIXM can also have departures, arrivals and
approaches, and GeoJSON the routes and points that you have drawn yourself:

```sh
visualizair aero fetch DE AT
visualizair aero inspect airspaces.xml
visualizair aero add airspaces.xml --title "My country"
visualizair aero add routes.geojson --title "VFR routes"
visualizair aero add routes.geojson --replace files/VFR-routes/2026-12-29
visualizair aero list
```

The last `add` puts a corrected file in the place of the old set, whose name `list` shows.

The data is kept in `visualizair/aero` in your data folder, and is then in the views of every dataset that you open.
`ds.flights_through(set, uid)` finds the flights inside an airspace, in area and height at the same time. The sources,
licences and heights are explained in [What the data can and cannot tell](../../docs/airspaces.md), and so is
[how to draw your own objects](../../docs/airspaces.md#your-own-objects).

## See it

The package [visualizair-server](../visualizair-server/README.md) adds the command `visualizair serve eddh`, which
shows datasets on a map in the browser. `visualizair.style` reads the same style file as the page, so that figures get
the same colours ([how to write one](src/visualizair/style/README.md)). `visualizair.render` makes the compact Arrow
tables that the map draws.

## Options that matter

In Python these options are arguments (`gap_s=300`), and on the command line they are flags (`--gap-s 300`).
`visualizair import --help` lists all of them.

| Option | Default | Meaning |
|---|---|---|
| `area` | all | west, south, east, north in degrees |
| `start`, `end` | all | first moment to keep, first moment not to keep (UTC) |
| `units` | measured | `units={"altitude": "ft"}` or `--unit altitude=ft`, if you know better |
| `columns` | by profile | `columns={"time": "t"}` or `--column time=t` |
| `key` | aircraft address | column that tells tracks apart if there is no address |
| `max_position_age_s` | 15 | older positions are removed; OpenSky repeats the last one for minutes |
| `gap_s` | 600 | a longer gap ends a flight if the aircraft was slow across it, as `slow_factor` defines |
| `slow_factor` | 0.25 | slow means slower than this share of its usual speed before and after the gap; 1 = every gap ends the flight |
| `max_gap_s` | 21600 | a gap longer than this always ends the flight |
| `stop_s` | 120 | a stop on the ground of at least this time, between a descent and a climb, ends the flight; 0 = never. Needs altitudes. Not used where the source or an export has its own flight numbers |
| `line_gap_s` | 120 | a longer hole inside a flight is not drawn |
| `include_vehicles` | no | keep ground vehicles |
| `include_never_airborne` | yes | keep aircraft that were only seen on the ground |
| `licence`, `source_name` | by reader | stored with the data; state them if the reader cannot know. An export keeps its own |
| `memory_limit`, `threads` | 4GB, or half of what the computer or container has if that is less; automatic | reading archives needs up to about 0.3 GB per thread on top |

The folder of a dataset appears only when the import is complete. In it, `manifest.json` holds every option, unit and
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
columns = ["t", "track_no", "lat", "lon", "alt_ft"]   # the file must have these

[columns]
time      = "t"
latitude  = "lat"
longitude = "lon"
altitude  = { column = "alt_ft", unit = "ft" }                # one unit: documented, and checked
groundspeed = { column = "speed", unit = ["kt", "m/s"] }      # several: the import measures which one it is
callsign  = ["callsign", "flight"]                            # the first one present is used
```

Then name this file in the import:

```python
ds = vz.import_tracks("log.csv", "radar", profile="my-radar.toml", key="track_no")
```

The bundled profiles in [`src/visualizair/profiles`](src/visualizair/profiles) are good starting points. If you
misspell a role or unit, a message lists the possible ones, and `inspect` names the columns of your profile that no
file has.

## Write a reader for anything else

A reader turns files into rows with fixed names and SI units, which are listed in
[`model.py`](src/visualizair/model.py). It does not clean, split or remove duplicates, because the engine does that
the same way for every source. Further columns are allowed if they are listed in `extras`.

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
`pa.RecordBatchReader` from a generator, so that nothing has to fit into memory. The complete interface, with
questions to the user, licences and tables of aircraft and flights, is in
[`sources/base.py`](src/visualizair/sources/base.py). To make a reader available in the command line as well, install
it as a package with an entry point in the group `visualizair.trajectory_readers`.

## Develop

In this folder:

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests use small synthetic tracks and made-up airspaces only. Never add recorded data, because most of it may not be
passed on and it names aircraft. The same holds for real aeronautical files, which some tests read if
`VISUALIZAIR_AERO_SAMPLES` names a folder that has them. Otherwise these tests are skipped.
