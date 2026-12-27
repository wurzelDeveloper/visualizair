# visualizAIR architecture

Status: accepted on 2026-12-26 with three changes, now included: adapters for trajectory sources (section 3), adapters
for airspace sources (section 8) and a style file (section 9). Steps 1 and 2 of section 13 are built; where they turned out
different from the plan, this text follows what was built. The rest is still a plan.

Each number below is either **measured** (benchmark in [`spike/`](../spike/README.md), earlier tests, the built page)
or marked as an estimate. Section 12 lists what is still untested.

## 1. In short

A Python program on your machine turns recorded trajectories into Parquet files and serves them. A browser page draws
them with deck.gl. Everything runs locally, either from one Docker container or from `pip`. Plugins extend both sides:
Python for analysis, TypeScript for visuals.

Five decisions carry the design:

1. **Load the whole day once, then never ask the server again while the user explores.** The graphics card filters by
   time, altitude and flight. There are no map tiles for tracks, because the measurements show they are not needed.
2. **Our own track layer inside deck.gl.** It is roughly two to three times as fast as deck.gl's standard path layer.
3. **One track layer for 2D and 3D.** A single number scales altitude: 0 is flat, 10 is ten times exaggerated.
4. **The built-in analyses are plugins.** Density maps and airport movements use only the public plugin interface. If
   they can be built with it, so can yours.
5. **Adapters only read; the engine decides.** An adapter turns one file format into common tables with common units.
   Cleaning, flight splitting and licence handling happen once in the engine, the same way for every source.

```mermaid
flowchart LR
  subgraph Browser["Browser page (TypeScript)"]
    Page["Page: timeline, filters, lists, results (React)"]
    SDK["Viewer SDK: state, data access, layers, panels"]
    Map["deck.gl + track layer + MapLibre"]
    TSP["Your TypeScript plugins"]
    Page --> SDK
    TSP --> SDK
    SDK --> Map
  end
  subgraph Local["Local Python"]
    API["Server (FastAPI)"]
    Job["Job process: imports and plugin analyses"]
    Eng["Engine: DuckDB over Parquet"]
    PYP["Your Python plugins"]
    API --> Eng
    API --> Job
    Job --> Eng
    PYP --> Job
  end
  NB["Notebook or script"] --> Eng
  TR["Trajectory readers: OpenSky and other tables, adsb.lol, yours"] --> Eng
  AR["Aeronautical readers: openAIP, AIXM, yours"] --> Eng
  Store[("Datasets: Parquet")]
  Aero[("Aeronautical cache: GeoParquet")]
  Eng --> Store
  Eng --> Aero
  SDK -- "Arrow over HTTP, small JSON over WebSocket" --> API
```

## 2. Your requirements and where they are met

| Requirement | Answer | Section |
|---|---|---|
| Researcher with recorded data | Import once, explore offline, use the same engine from a notebook | 3, 7 |
| Country-day, level-of-detail steps allowed | Three levels: raw, 5 s, 30 s; the same levels carry a year around one airport | 3, 4 |
| Mostly OpenSky data, adsb.lol for bulk, other sources later | Trajectory adapters; simple tables need only a small text file | 3 |
| Fast 2D is essential | Real Germany day (6M points) at 46 to 55 fps in full view, 77 to 100 fps in playback, on an integrated Intel GPU | 4 |
| Some form of 3D, switchable | Same data and layer, tilted camera, altitude scale; 49 / 94 fps measured | 5 |
| Local tool, Docker and web view | One container, one port, no graphics card needed inside it | 10 |
| Backend in Python | Import, storage, analysis, server | 3, 7 |
| Visuals in TypeScript with a useful framework and endpoints | SDK with layers and panels, typed HTTP interface | 6, 7 |
| Own plugins | Python, TypeScript or both in one folder | 7 |
| Aeronautical data worldwide, choose countries and airspace kinds | openAIP by country, filter by type and class | 8 |
| Add AIXM manually | Drop in an AIXM 5.1 file | 8 |
| Other airspace sources later | Aeronautical adapters, in the same style | 8 |
| Style configuration | One style file with rules, for map, page, plugins and Python charts | 9 |
| Density maps; arrivals and departures per airport | Two bundled plugins | 7 |
| You supply the trajectories | The core never downloads traffic; fetching test days is a separate package, `visualizair-testdata` | 3, 11 |
| IFR and VFR procedures later | Place reserved in the aeronautical model | 8 |

## 3. Data: import and storage

### Trajectory adapters

There are two ways to add a source, and most need no code.

| Kind of source | What you write | Examples |
|---|---|---|
| A table: CSV, Parquet or Feather, one row per position | a **profile**, a short text file that maps columns and units | OpenSky exports, files written by `traffic` or `pyopensky`, your own results |
| Anything else | a **reader**, a small Python class | adsb.lol and other readsb archives |

```toml
# profiles/opensky-traffic.toml: OpenSky data as saved by the traffic library (shortened)
title       = "OpenSky data saved by traffic"
source_name = "OpenSky Network"
ignore      = ["hour", "serials"]    # known columns that are not worth keeping

[match]                              # names are compared without regard to case; the most demanding profile wins
columns = ["timestamp", "icao24", "latitude", "longitude", "altitude", "groundspeed", "last_position"]
# also possible: any = [...] (at least one of them), forbidden = [...]

[columns]
time          = "timestamp"
position_time = "last_position"      # when the position was really received
latitude      = "latitude"           # a list of names is possible too: the first one present is used
altitude      = { column = "altitude", unit = ["ft", "m"] }
vertical_rate = { column = "vertical_rate", unit = ["ft/min", "m/s"] }
```

One unit means that the source documents it, and the import only checks it. Several units, as here, mean that files with
these names occur in all of them, so the import has to measure, or to ask you.

```python
class TrajectoryReader(Protocol):
    id: str
    title: str
    def inspect(self, con, inputs, options) -> Inspection | None: ...  # what is it, which units, what is unclear
    def read(self, inspection, options, ctx) -> TrackData: ...  # points, plus flights and aircraft if the source has them
```

A reader reports facts and decides nothing: it does not clean or split anything. It may leave out what lies outside the
chosen area and time, and has to count it. `Inspection` carries the evidence for every unit and a list of open questions,
from which the page builds its import form. A reader may return a DuckDB query, which suits large tables, or a stream of
Arrow batches, which suits archives. The engine checks the names and types of the columns it gets.

**Units are checked, not trusted.** The column `altitude` holds feet in default `traffic` files and metres in others, so
names prove nothing. Real ADS-B altitudes move in steps of 25 ft, and speeds can be compared with the positions. The
import compares the profile with this measurement for each file and asks you if they disagree. Measured on 48 randomly
chosen files from a real three-airport archive: all correct.

**What the two main sources need**

| | OpenSky | adsb.lol |
|---|---|---|
| Form | Tables from the database, `pyopensky` or `traffic` | One worldwide archive per UTC day, 3.3 to 3.8 GB, one file per aircraft |
| Main trap | The last position is repeated every second for up to 300 s | The callsign comes only with every fourth point |
| Answer | Keep one row per real position, with its own time. In one test this cut impossible jumps from 10,639 to 102 | Carry the callsign forward within one flight |
| Cutting out a country | Usually done in the query | While reading: a simulated full day took 17 s with 18 workers, from memory |
| Passing data on | Not allowed for most OpenSky data | Allowed under ODbL, with attribution |

Licence is stored per source. A dataset that mixes both could not be passed on, and the export says so.

### Import steps

In DuckDB with a memory limit, except for the search for jumps, which needs a few lines of Python. The import runs in the
process that calls it; the server will start a separate one from step 3 on (section 13). Every step reports how many rows it
changed or removed.

1. Drop invalid rows, positions older than 15 s and duplicates across all input files. Also drop repeated positions: a
   moving aircraft that is reported exactly where it was before, even if the source gives this a new time.
2. Mark positions that no aircraft can reach. They are kept, but not drawn, and belong to the flight nearest in time.
   Altitudes that no climb explains are marked separately, because the position of such a row is good.
3. Split each aircraft's track into flights, in this order: flight keys from the source; a boundary reported by the
   source; a gap of more than 10 minutes that is also slow, meaning the aircraft cannot simply have flown on out of
   reception; any gap of more than 6 hours. "Slow" is compared with the usual speed just before and after the gap, so that
   the flights of a day do not depend on which other days are imported. The callsign alone never splits a flight, because
   it can be wrong for a while.
4. Label each flight: airborne, never airborne, or ground vehicle. Ground vehicles are left out unless the user wants them.
5. Label how each flight starts and ends: on the ground, in the air, or at the **edge of the data** (area, altitude limit
   or time). A track cut at the edge must not count as a landing. The engine finds the edges by counting where tracks stop.
6. Write the three levels and the flight table, and record hours in which the source has no data at all.

Extra columns are kept. If a column has one value per flight, such as a VFR/IFR classification, it becomes a property of
the flight that you can filter, colour and group by. Files without an aircraft address can use another column as key.

The limits a user may want to change are options and are written to the manifest. A dataset appears only when its import
is complete.

### Storage

| Stored table | Content | Used for |
|---|---|---|
| `L0`, file `raw` | every point | selected flight, exact analysis |
| `L1`, file `5s` | one point per 5 s | normal map view |
| `L2`, file `30s` | one point per 30 s, plus points where the track turns | fast first picture, several days, weak machines |
| `flights` | one row per flight: callsign, aircraft, times, bounding box, how it starts and ends, your own columns | lists, search, filters |
| `flight_cells` | which map cells each flight crossed, and when | "flights through this area" |
| `density` | time and distance flown per H3 cell, 15 minutes and altitude band | density maps |
| `events` | one row per arrival or departure | airport statistics |
| `coverage` | hours with and without data | showing gaps as gaps, not as quiet traffic |
| `manifest.json` | sources, licences, mapping, units, thresholds, row counts per step, versions | reproducibility |

`flight_cells`, `density` and `events` come with later steps (section 13); the engine does not write them yet.

A dataset is a folder with one subfolder per UTC day. A flight is stored under the day it starts, in one piece, even if
it crosses midnight. Values are stored in SI units with the unit in the name (`altitude_m`), and every query also offers
`altitude_ft`, `groundspeed_kt` and `vertical_rate_fpm`. You can open the Parquet files with any other tool.

**Sizes measured**

| | Real day (adsb.lol, Germany) | Synthetic day, 1 point per second |
|---|---:|---:|
| Flights | 20,546 | 17,000 |
| L0 points | 6.0M, 143 MB | 40.1M, 565 MB |
| L1 points | 4.2M, 103 MB | 8.1M, 122 MB |
| L2 points | 1.7M, 44 MB | 1.5M, 28 MB |

These sizes come from the prototype in `spike/`. The engine writes a similar synthetic day of 40.1M points in 0.42 GB.

An airport archive has a different shape: a small area over a long time. In a real year of Hamburg (OpenSky, 25 NM, below
10,000 ft), the 30 s level has 0.24 to 0.48 million points per month and 4.5 million in the year. It fits on the screen
at once.

Measured with the engine, on a desktop computer with an SSD and files that were partly in memory already; a slower disk
and Docker will take longer:

| Import | Threads, memory limit | Time | Peak memory |
|---|---|---:|---:|
| Synthetic day, 40.1M rows from Parquet | 8, 4 GB | 66 s | 4.4 GB |
| The same | 4, 4 GB | 98 s | 4.3 GB |
| The same | 4, 1 GB | 112 s | 1.3 GB |
| Hamburg year, 93.1M rows in 366 Parquet files, 157,684 flights | 8, 4 GB | 247 s | 4.5 GB |

Most of the time goes into cleaning and splitting. During the import the disk needs three to six times the size of the
finished dataset, and about ten times with the limit of 1 GB, because data that does not fit in memory is put there.
The Hamburg year takes 1.65 GB.

**Why DuckDB over Parquet:** no database server to run, SQL for analysis, files that outlive the tool, and any number of
processes can read them at once.

## 4. The 2D map

### Loading

Flights are grouped by the hour in which they start. One group at one level is a **chunk**, and is the only unit the
browser requests.

1. The page loads `flights` and all L2 chunks: a complete, coarse picture of the day.
2. It replaces them with L1 chunks. This is the normal working state.
   For long periods a chunk is a whole day, and L1 is loaded only around the current time window.
3. It loads L0 chunks for the current time window if they fit the memory budget. For sparse data such as the real day
   above, all of L0 fits.
4. Clicking a flight always loads that flight at L0.

Times are sent relative to the start of each chunk, because the graphics card's numbers are too coarse for a whole year in
seconds. Where a track has a hole in reception, the line is interrupted.

The budget is 10M points. At 24 bytes per point that is 240 MB.

For the number of aircraft in the air, the server sends the times in which each flight is airborne and received (0.55 MB for
the real day). The flight table alone would also count holes in reception and time on the ground.

### Drawing

Each track segment is one small rectangle, drawn from raw buffers with no per-point JavaScript. What the user changes
costs very little:

| Action | What happens | Server request |
|---|---|---|
| Pan, zoom | camera changes | none |
| Move the time window, play | one number changes; chunks outside the window are skipped | none |
| Change the altitude band | one number changes | none |
| Search, filter or colour flights | one small texture with a colour per flight is rewritten | none |
| Colour by altitude, time or speed | the graphics card looks the colour up in a scale of 256 colours | none |
| Hover, click | the graphics card reports the flight under the cursor | one flight on click |
| Flights through an area | the server returns flight numbers, which go into the same texture | one small list, again after a change of time window or altitude band |

**Opacity follows the number of flights** that are drawn at the moment: 0.15 for a whole country day, up to 0.8 for a few
flights (section 9). Only one number of the layer changes, so playback does not get slower.

**Markers.** In playback an arrow shows each aircraft that is received at that moment, with its direction. The browser
calculates their positions for every picture and sends one small buffer; there are at most a few thousand.

The map background is MapLibre. Tracks are drawn below its labels, so place names stay readable. The default background
is built from Natural Earth (public domain, about 9 MB), so the tool works offline. A different MapLibre style or a
PMTiles file is a setting.

### Measured speed

Median frames per second at 1920x1080 with background map, full day / 30-minute playback:

| Data | Intel integrated | NVIDIA RTX 4070 Laptop |
|---|---:|---:|
| Real day, L0, 6.0M points | 46 to 55 / 77 to 100 | 138 / 273 |
| Real day in 3D | 49 / 94 | not measured |
| 1 Hz day at L1, 8.1M points | 45 / 119 | not measured |
| 1 Hz day at L2, 1.5M points | 58 / 92 | not measured |
| 1 Hz day at L0, 40.1M points | 9.5 / 57 | not measured |

What follows from this:

- **L1 is the right default.** Eight million points stay fluid. All 40 million do not in the full view on integrated
  graphics, although playback does.
- **L2 is mainly a loading aid.** It is only a little faster than L1, because filling pixels then costs more than points.
- **Hourly chunks are worth it.** They about double playback speed on the real day (94 to 100 fps against 50 to 54). Without
  a background map they cost about 25 % on a full 2M-point day; with one, no loss was visible.
- **Colouring by altitude** showed no measurable loss on the real day (5 alternating runs without a background map; a few
  percent cannot be excluded).
- **Changing the flight filter on every frame** still runs at 47 to 50 fps, so filtering while typing is realistic.

**The finished page**, with all panels open and one flight selected, reaches on the Intel graphics (real day, 6.0M points,
1920x1080, median of three runs):

| Full day | Pan and zoom | Playback | 3D: still / pan / playback | New filter every frame |
|---:|---:|---:|---:|---:|
| 45 | 48 | 65 | 46 / 47 / 64 | 37 |

The first tracks appear after 0.9 s, the whole day after 2.5 s. While the map moves and the computer is slow, the page
draws with fewer pixels, at the least half of them in each direction.

These figures are from before the last repairs of step 2. Afterwards the computer was never free for a clean measurement:
next to a browser that kept the graphics chip half busy, the page reached 31, 32 and 58 fps. The version from before the
repairs was just as slow in two alternating runs, so the repairs cost nothing that could be measured.

## 5. The 3D view

A 2D/3D switch tilts the camera and raises the altitude scale from 0 to a chosen exaggeration. No data is reloaded, and
filters, playback and picking stay the same. The prototype did this at the same speed as 2D, and picking returned the
right flight.

Airspaces become volumes between their lower and upper limits. deck.gl cannot sort transparent volumes perfectly, so
the fallback is outlines plus a filled volume for the selected airspace.

Not in the first release: terrain, a globe view, and pressure correction of altitudes. Limits given relative to the
ground are approximated and marked as such.

## 6. Interfaces

### HTTP

Bulk data is Arrow, everything else JSON. FastAPI publishes a description of the interface, from which the TypeScript
types are generated. Any other program can use the same endpoints.

| Endpoint | Returns |
|---|---|
| `GET /api/datasets`, `GET /api/datasets/{ds}` | datasets, one manifest |
| `GET /api/datasets/{ds}/flights.arrow` | flight table |
| `GET /api/datasets/{ds}/tracks/{day}/{level}/{hour}.arrow` | one chunk |
| `GET /api/datasets/{ds}/flights/{id}.arrow` | one flight, all columns |
| `GET /api/datasets/{ds}/airborne.arrow` | when each flight is in the air and received |
| `POST /api/datasets/{ds}/flights/search` | flight numbers for an area, within a time window and altitude band |
| `GET /api/plugins` | plugins, their parameters and web modules |
| `POST /api/analyses/{plugin}/{analysis}` | starts an analysis, returns a job or a stored result |
| `GET /api/jobs/{id}`, `DELETE /api/jobs/{id}` | progress, cancel |
| `GET /api/results/{id}`, `GET /api/results/{id}/{table}.arrow` | result, one table |
| `GET /api/aero/sources`, `POST /api/aero/fetch`, `POST /api/aero/import` | sources, download, own file |
| `GET /api/aero/issues` | what could not be read, and why |
| `GET /api/aero/{kind}.arrow?countries=DE,AT` | airspaces, airports, navaids, points |
| `POST /api/imports/inspect`, `POST /api/imports` | what the files are and what is unclear; import them |
| `GET /api/sessions`, `GET`, `PUT`, `DELETE /api/sessions/{ds}/{name}` | saved views, by dataset |
| `GET /api/style` | the current style, or the mistakes in it |
| `WS /api/events` | job progress, plugin and style reload, messages from a notebook |

There is no endpoint that accepts SQL. SQL is for Python, on your side of the server.

### Shared state

The viewer holds one state object: time window, cursor, altitude band, flight filter, selection, camera, visible layers.
Panels, layers and plugins read it, subscribe to it and change it. Clicking an airport in one panel therefore updates
the map, the lists and every plugin.

Saving that object as JSON gives a **saved view**, a file on the server's side that belongs to one dataset. The page also
keeps the object in the browser tab, so a reload changes nothing. Neither trusts what it reads: a value that does not fit
the recording is left out.

## 7. Plugins

A plugin is a folder, or an installed package. Every part is optional.

```text
plugins/slow-traffic/
  plugin.py          # analyses, trajectory readers, aeronautical readers and sources
  web/index.js       # layers and panels, built from TypeScript or written as plain JavaScript
  profiles/*.toml    # table layouts for the import
  style.toml         # default colours and sizes of this plugin
```

`visualizair plugin new <name>` creates a working example, and saving a file reloads the plugin in the page. TypeScript
authors need Node for the build step. Python authors and users never do.

### Python: analyses

```python
import visualizair as vz
from pydantic import BaseModel, Field

plugin = vz.Plugin(id="slow-traffic", api=1, title="Slow traffic")

class Params(BaseModel):
    below_kt: float = Field(180, title="Ground speed below [kt]")
    above_ft: float = Field(3000, title="Altitude above [ft]")

@plugin.analysis(id="cells", title="Where is traffic slow?")
def cells(ctx: vz.Context, p: Params) -> vz.Result:
    t = ctx.table("cells", """
        SELECT h3_latlng_to_cell(latitude, longitude, 6) AS cell,
               h3_cell_to_lng(cell) AS lon, h3_cell_to_lat(cell) AS lat,
               sum(dt_s) / 60.0 AS minutes, count(DISTINCT flight_id) AS flights
        FROM scoped_points_5s
        WHERE groundspeed_kt < $kt AND altitude_ft > $ft
        GROUP BY ALL""", kt=p.below_kt, ft=p.above_ft)
    return vz.Result(tables=[t], layers=[vz.layers.H3(t, cell="cell", fill="minutes")])
```

From this the tool produces a parameter form, a job with progress and cancel, a stored result, an Arrow endpoint, a map
layer with legend and tooltip, and an export. `scoped_points_5s` is L1 with the filters currently set in the page;
`points_5s` is all of it. Instead of SQL you can return pandas, Polars or Arrow tables. Charts are Vega-Lite or
matplotlib.

The same function runs without the page: `vz.run(cells, dataset, below_kt=200)` in a notebook, or
`visualizair run slow-traffic.cells` in a shell. A notebook can also send its result to the open page.

### TypeScript: layers and panels

```ts
import {definePlugin} from '@visualizair/sdk';
import {ScatterplotLayer} from '@deck.gl/layers';

export default definePlugin({
  api: 1,
  id: 'slow-traffic',
  layers: {
    // Drawn whenever a result names it, or when the user adds it.
    bubbles: ({id, table, host}) => new ScatterplotLayer({
      id, data: table.binary({getPosition: ['lon', 'lat'], getRadius: 'minutes'}),
      radiusUnits: 'pixels', pickable: true,
      onClick: i => host.select({kind: 'cell', id: table.get('cell', i.index)}),
    }),
  },
  panels: {
    summary: {
      title: 'Slow traffic',
      mount(el, host) {
        const draw = async () => {
          const r = await host.run('slow-traffic.cells', {below_kt: 180});
          el.textContent = `${r.table('cells').numRows} cells`;
        };
        const stop = host.state.subscribe(['timeWindow', 'altitude'], draw);
        draw();
        return stop;      // called when the panel closes
      },
    },
  },
});
```

What `host` offers:

| Part | Purpose |
|---|---|
| `host.state` | read, change and subscribe to the shared state |
| `host.data` | flight table, tracks already in memory, one flight, aeronautical features |
| `host.run(...)` | run a Python analysis and get its Arrow tables |
| `host.tracks.style(...)` | colour or hide flights by a value per flight, with no geometry sent |
| `host.style` | colours and scales of the current style |
| `host.select(...)` | set the shared selection |
| `host.map` | add layers, move the camera, take a picture |

- **Panels receive a plain page element**, so you can use React, Svelte, D3 or nothing. The tool's own use of React
  stays hidden.
- **Layers can be any deck.gl layer, including your own shaders.** Plugins share the page's copy of deck.gl and luma.gl
  through a browser import map. I tested this mechanism: a separately loaded plugin drew with its own shader, was
  pickable, and its panel sent an event back ([`spike/bench/plugin-proof`](../spike/bench/plugin-proof/)).
- **Errors appear in the plugin's panel.** While testing, a missing method drew nothing and gave no message, so the SDK's
  base layer has to check for this in development mode.

### Rules

- Python plugins run in the job process. A crash or a long calculation there does not stop the map.
- Plugins have the same rights as you. Install only plugins you trust; there is no sandbox.
- `api: 1` marks the interface version. deck.gl is part of the TypeScript interface, so a new deck.gl major version
  means a new interface version. That is why the page starts with deck.gl 10.0.0, released on 2026-12-25, and not with 9.4:
  both were equally fast in our measurement, and plugins written for 9 would soon have needed changes.
- Results are stored under plugin code, parameters, dataset and filters, so repeating an analysis is instant.

### Adding a source

```python
@plugin.trajectory_reader
class MyRadarLog: ...          # inspect() and read(), see section 3

@plugin.aero
class MyAis: ...               # see section 8
```

A test kit ships with the engine. It runs a reader on your sample file and checks units, required columns, order and
whether every lost row was reported. The bundled readers have to pass the same checks.

### The two bundled analyses

- **Density map.** Time spent or distance flown per km², by cell size, time and altitude band. Read from the `density`
  table when the filters allow (about 20 ms on synthetic data), otherwise calculated from the points (about 2 s).
- **Arrivals and departures per airport.** Totals and counts over time, with airports sized on the map. *Observed*
  movements (seen near the ground at the airport) are listed separately from *inferred* ones (the nearest airport to
  where the track ends), and tracks cut at the edge of the data are not counted. Published accuracy for nearest-airport matching is 83 to 93 %. First and last contact are not
  labelled as take-off and landing times.

## 8. Aeronautical data

| Source | Content | How it arrives |
|---|---|---|
| OurAirports | airports, runways, navaids worldwide | bundled (public domain) |
| openAIP, the default | airspaces, airports, navaids, reporting points per country | you tick countries, the tool downloads and keeps them |
| Your AIXM 5.1 file | whatever it contains, including upper airspace and sectors | you add the file in the page or with `visualizair aero add` |
| Your GeoJSON file | any areas, for example study regions | the same way; you say which property is the name and the limit |

### Adapters

Two questions are kept apart: *where* does the data come from, and *how* is the file read?

```python
class AeroSource(Protocol):                 # where: the only part that uses the network
    id: str
    def countries(self, ctx) -> list[Coverage]: ...
    def fetch(self, ctx, countries, content) -> list[Document]: ...

class AeroReader(Protocol):                 # how: turns files into records
    id: str
    def detect(self, probe) -> Match | None: ...
    def read(self, documents, options, ctx) -> Iterable[Record]: ...
```

A new country with AIXM files needs only a source. A new format needs only a reader. A prototype of this split read
openAIP, AIXM from Germany, Spain and the UK, OFMX, FAA files and plain GeoJSON. Its review found errors in details,
which shaped the rules below.

### The common model

- **An airspace has one or more volumes.** Each volume has its own shape, limits and class. Spain, for example, stacks
  several classes in one airspace.
- **Kind and class are separate.** Kinds (`ctr`, `tma`, `restricted`, `sector`, ...) belong to groups such as
  "controlled", so a filter works across sources. The German AIXM file has no type "TMA" at all, although openAIP lists
  158 there. The original code is always kept.
- **Limits keep value, unit and reference** as published, plus a comparable height in feet with a note on how reliable
  it is.
- **Licence, date and publisher belong to each file**, and every record points to its file. An unknown licence counts as
  restricted, not as free.
- **Nothing disappears silently.** The engine checks each record. Whatever cannot be used goes into an `issue` table that
  the page shows as an import report. One odd value never stops the whole import.
- **Parts of a larger airspace** are hidden only if the visible airspace really covers them.
- **Procedures and routes later.** Tables for both are reserved. They bring new layers, but no change to the adapters.

You choose countries, then kind and class; the altitude band also applies. If a country has several sources, you choose
which one is shown. They are not merged.

### The first two sources

- **openAIP focuses on lower airspace.** Its German file has no control sectors and 31 airspaces that reach FL245. The
  official German AIXM has 113 sectors and 498 such airspaces. For en-route work, adding AIXM matters.
- **openAIP is for non-commercial use** (CC BY-NC), so it is downloaded to your machine and never shipped. The download
  address works without a key but is undocumented; the official interface with your own key is the fallback.
- **AIXM is read by our own code**, not by GDAL as first planned. GDAL returned shapes for 1,513 of 1,682 German
  airspaces. The prototype returned all 1,682, five of them with a part that is missing from the file. This reader is
  the largest single piece of the adapters; GDAL stays as a cross-check in the tests.
- **Dates.** Sources offer the current cycle only. The page warns if your recording is from a different period, or if the
  file states no date.

## 9. Style

**Can it be CSS?** Not for the map. deck.gl draws on the graphics card and uses CSS only for its buttons and tooltips.
I also tried real CSS syntax with rules such as `airspace[class=D]`. It worked and was fast, but browsers ignore CSS
mistakes without a message, and Python charts could not reliably read the same file.

So there is one file, `style.toml`, with rules that work much like CSS. The page's own CSS variables are generated from
it. Your file contains only what you want to change:

```toml
version = 1

[tracks]
width = 1.5

[tracks.color]                        # one colour per value of a column
by     = "classification"
other  = "grey"
values.VFR = "orange"
values.IFR = "blue"

[[tracks.rules]]
when  = { callsign = "DLH*" }
color = "#ffd400"

[[airspaces.rules]]
when = { kind = "ctr", class = "D" }
line_width = 3

[light.palette]                       # only in light mode
orange = "#c2410c"
```

| Part | What it controls |
|---|---|
| `palette`, `page` | named colours, text and background of the page |
| `scales` | colour scales for altitude, time, speed and density, with unit and a colour for missing values |
| `tracks`, `airspaces`, `airports`, `labels` | default look, selection, and rules by column, kind or class |
| `density`, `basemap` | density maps; background map |
| `plugins.<id>` | settings of a plugin, which declares their names and types |

**Which value wins.** First the plain values, from weakest to strongest: built-in, plugin, your file, saved session. Then
the rules, in the same order. Changing a colour in the page therefore does not remove your rules. `show = false` always
hides.

**Behaviour**

- Saving the file updates the map without reloading data. The prototype took about 0.1 s.
- A mistake is reported with line, reason and a suggestion, including misspelt kinds, classes and columns. The last
  working style stays active.
- Tracks can differ in colour, opacity and visibility. Width is the same for all tracks.
- The opacity of tracks is `"auto"` unless a number is given, in the file or with the slider in the page. The opacity of a
  rule is always a number and does not depend on how many flights are drawn. Python follows the same formula.
- The default colours are chosen to remain distinguishable with red-green colour blindness, and width, dashes and fill
  repeat the information.
- Python charts use the same colours and scales: `vz.style.load().cmap("altitude")`.
- Style files from others are treated as untrusted text and can never run code in the page.

## 10. Running it

```bash
docker run --rm -p 127.0.0.1:8765:8765 -v vz-data:/data -v ~/recordings:/import:ro -v ./plugins:/plugins visualizair
# or, without Docker
pip install visualizair-server && visualizair serve
```

One container, no extra services. Drawing happens in your browser, so the container needs no access to the graphics
card. On macOS and Windows, large imports are likely to be faster without Docker, because shared folders are slow there.

The server listens only on your own machine, requires a token created at each start, and checks where requests come
from. Otherwise any website open in the same browser could read your data. The page and background map need no internet
connection; only downloading openAIP data and a background map of your choice do. If that map cannot be reached, the
bundled one takes its place.

## 11. Technology and repository

| Part | Choice |
|---|---|
| Engine | Python 3.11+, DuckDB 2.0, PyArrow, Pydantic |
| Server | FastAPI, uvicorn |
| Aeronautical import | lxml, pyproj, shapely |
| Map | deck.gl 10.0 with luma.gl 10.0, own track layer, MapLibre GL JS 6.23 |
| Page | TypeScript 7, React 19, Vite 8, Arrow JS 21; Vega-Lite for the charts of plugins |
| Tests | pytest, Vitest, Playwright, and the benchmark as a speed check |
| Licence | Apache-2.0, as you suggested; can still change. The built page brings a list of the licences of everything in it |

```text
packages/
  visualizair/            Python: adapters, import, levels, queries, plugin interface, style, command line
  visualizair-server/     Python: HTTP, jobs, sessions, the built page
  visualizair-testdata/   Python, optional: adsb.lol, OpenSky, synthetic days
web/
  tracks/                 the deck.gl track layer, usable on its own
  sdk/                    @visualizair/sdk: state, data access, plugin types
  app/                    the page
plugins/                  density, airport-movements: bundled, using only the public interface
templates/                starting points for plugins
docker/  docs/  bench/  tests/
```

Two rules are checked automatically: `visualizair` never imports the server, so notebooks stay light, and `sdk` never
imports `app`, so plugins do not depend on the page.

## 12. Untested, and what happens if it fails

| Open point | If it goes badly |
|---|---|
| Safari, macOS, Windows, touch screens. All speed figures are from Chromium on one Linux laptop, in short runs. Firefox reached about the same speed in a few runs, but the automatic tests do not use it | Recommend a browser; use L2 while moving |
| Speed on high-resolution screens, which have up to four times the pixels | The map already draws with fewer pixels while it moves; do the same in playback |
| The real online maps of other providers. Tests use a small style of their own | The bundled map |
| Whether flights are split correctly. No source gives a true answer to compare with | Thresholds are options; the split rule is stored with the data |
| Units in files that were smoothed or resampled, where the 25 ft steps are gone | The import asks |
| Airspace outlines over dense tracks of a similar colour | A thin dark edge around the outline |
| Import inside Docker and from a real disk | Recommend `pip` for large imports |
| Transparent airspace volumes in 3D | Outlines, with only the selected airspace filled |
| Depth order of tracks coloured by altitude in 3D | Switch on depth testing in 3D and measure it |
| A year at once stays below the goal: 22 fps for the whole year of Hamburg at L2, 134 in playback. Pixels are the limit, not points | Start with the density map |
| AIXM from publishers other than Germany, Spain and the UK | The import report lists what was not understood |

## 13. Order of work

Each step ends with something you can use.

| Step | Result | Done when |
|---|---|---|
| 1. Engine | Trajectory adapters for OpenSky and adsb.lol, import, three levels, queries from a notebook | your own archive imports correctly, with checked flight counts |
| 2. Fast 2D map | Server, page, track layer, style file, timeline, filters, flight details, saved views, 2D/3D switch for tracks | **done**: the real day stays at 40 fps or more on the Intel GPU with the page around it; measured 45 to 65, to be confirmed once more on an idle computer (section 4) |
| 3. Plugins | Python and TypeScript interface, template, density and airport plugins; importing from the page, because it runs in the same job process | both bundled analyses use only the public interface |
| 4. Aeronautical data | Adapters, openAIP by country, AIXM import, airspace filters, 3D volumes | one country from openAIP and the German AIXM file both display correctly |
| 5. Release | Docker image, export, documentation, test-data package | a fresh machine reaches a loaded example day by following the documentation |

Later: procedures, comparing days, live data (new chunks appended as they arrive), maps inside notebooks.
