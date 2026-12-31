# visualizAIR architecture

Status: this design was accepted on 2026-12-26 with three changes, which are now included: adapters for trajectory
sources (section 3), adapters for airspace sources (section 8) and a style file (section 9). All five steps of section
13 are built, and where they turned out different from the plan, this text follows what was built. If you want to use
the program, read [Getting started](getting-started.md) instead.

Each number below is either **measured** (benchmark in [`spike/`](../spike/README.md), earlier tests, the built page)
or marked as an estimate, and section 12 lists what is still untested.

## 1. In short

A Python program on your machine turns recorded trajectories into Parquet files and serves them to a browser page,
which draws them with deck.gl. Everything runs locally, either from one Docker container or from `pip`. Plugins extend
both sides, in Python for analysis and in TypeScript for visuals.

Five decisions carry the design:

1. **Load the whole day once, then never ask the server again while the user explores.** The graphics card filters by
   time, altitude and flight. There are no map tiles for tracks, because the measurements show that they are not
   needed.
2. **Draw the tracks with our own layer inside deck.gl,** because it is roughly two to three times as fast as
   deck.gl's standard path layer.
3. **Use one track layer for 2D and 3D.** A single number scales the altitude, where 0 is flat and 10 is ten times
   exaggerated.
4. **Treat the built-in analyses as plugins.** Density maps and airport movements use only the public plugin
   interface, so if they can be built with it, yours can too.
5. **Let adapters only read, and let the engine decide.** An adapter turns one file format into common tables with
   common units, while cleaning, flight splitting and licence handling happen once in the engine, the same way for
   every source.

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
    Job["Worker processes: imports and plugin analyses"]
    Eng["Engine: DuckDB over Parquet"]
    PYP["Your Python plugins"]
    API --> Eng
    API --> Job
    Job --> Eng
    PYP --> Job
  end
  NB["Notebook or script"] --> Eng
  TR["Trajectory readers: OpenSky and other tables, adsb.lol, yours"] --> Eng
  SRC["Sources of recordings, from plugins: adsb.lol, OpenSky, yours"] -- "files, when you ask for them" --> TR
  AR["Aeronautical readers: openAIP, AIXM, GeoJSON, yours"] --> Eng
  Store[("Datasets: Parquet")]
  Aero[("Aeronautical sets: Parquet")]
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
| Recurring times, such as weekday mornings | Weekdays and hours in any time zone, for map, counts and analyses | 4 |
| New kinds of filters without changing the program | A plugin adds attributes of flights, for example the runway | 7 |
| A filter for every column | The columns of the flight table, also by text, and what changes during a flight, such as the squawk | 7 |
| Label flights yourself, with columns of your own, check the labels of others, and make gold sets for machine learning | Label sets: folders of lines that are only ever added, so that copies can be merged | 3 |
| Aeronautical data worldwide, choose countries and airspace kinds | openAIP by country, filter by kind, class and altitude band | 8 |
| Add AIXM manually | Choose an AIXM 5.1 file in the page | 8 |
| Other airspace sources later | Aeronautical adapters, in the same style | 8 |
| Style configuration | One style file with rules, for map, page, plugins and Python charts | 9 |
| Use the result elsewhere | Export of what the filters leave, with licence and explanation, that can be imported again | 3 |
| Density maps; arrivals and departures per airport | Two bundled plugins | 7 |
| You supply the trajectories | The core knows no source of traffic and has no address of one | 3, 11 |
| Optional downloads from adsb.lol and OpenSky, with your own key or access | Sources are plugins in a package of their own, `visualizair-downloads`; nothing is downloaded unless you start it | 3 |
| IFR and VFR procedures, in 2D and 3D | SIDs, STARs and approaches from AIXM; VFR reporting points from openAIP and AIXM | 8 |
| VFR routes, which are in none of the files we know, and other objects of your own | Lines, points and areas drawn in QGIS, read from GeoJSON | 8 |

## 3. Data: import and storage

### Trajectory adapters

There are two ways to add a source, and most sources need no code.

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

Where a profile names one unit, the source documents it and the import only checks it. Where it names several, as
here, files with these names occur in all of them, so the import has to measure, or to ask you.

```python
class TrajectoryReader(Protocol):
    id: str
    title: str
    def inspect(self, con, inputs, options) -> Inspection | None: ...  # what is it, which units, what is unclear
    def read(self, inspection, options, ctx) -> TrackData: ...  # points, plus flights and aircraft if the source has them
```

A reader reports facts and decides nothing, so it does not clean or split anything. It may leave out what lies outside
the chosen area and time, but it has to count what it left out. `Inspection` carries the evidence for every unit and a
list of open questions, from which the page builds its import form. A reader may return a DuckDB query, which suits
large tables, or a stream of Arrow batches, which suits archives, and the engine checks the names and types of the
columns it gets.

**Units are checked, not trusted.** The column `altitude` holds feet in default `traffic` files and metres in others,
so names prove nothing. What helps is that real ADS-B altitudes move in steps of 25 ft, and that speeds can be
compared with the positions. The import compares the profile with this measurement for each file and asks you if they
disagree. When this was measured on 48 randomly chosen files from a real three-airport archive, all were correct.

The two main sources differ in what they need from an adapter:

| | OpenSky | adsb.lol |
|---|---|---|
| Form | Tables from the database, `pyopensky` or `traffic` | One worldwide archive per UTC day, 3.3 to 4.2 GB, one file per aircraft |
| Main trap | The last position is repeated every second for up to 300 s | The callsign comes only with every fourth point |
| Answer | Keep one row per real position, with its own time. In one test this cut impossible jumps from 10,639 to 102 | Carry the callsign forward within one flight |
| Cutting out a country | Usually done in the query | While reading: a simulated full day took 17 s with 18 workers, from memory |
| Passing data on | Not allowed for most OpenSky data | Allowed under ODbL, with attribution |

The licence is stored per source. A dataset that mixes both sources could not be passed on, and the export says so.

### Downloads

The core knows no source of traffic and has no address of one. Sources are plugins in packages of their own, and
`visualizair-downloads` holds those for adsb.lol and OpenSky. A test checks that none is bundled with the engine. This
keeps the program useful to people who may not or do not want to download anything, and it keeps the terms of each
source beside the code that uses it.

```python
class TrajectorySource(Protocol):
    id: str; title: str; note: str; url: str
    licence: Licence
    hosts: tuple[str, ...]                           # shown to the user
    area: Literal["required", "optional", "none"]
    Options: type[BaseModel]                         # the form, as for an analysis
    keys: tuple[Key, ...]; keys_url: str; terms: str  # these three may be left out
    def estimate(self, options, area) -> Estimate: ...  # what it costs, without the network
    def fetch(self, ctx, options) -> Download: ...      # files, options for the import, notes for the user
```

A source only brings files. The engine checks options, terms, keys and free space, gives the source a folder to work in,
and hands the files to the normal import, so a downloaded recording is like any other. In addition, its manifest says
under `download` which source it is from, with which choices, when, and what was missing. If the user keeps the files, a
file `import-options.json` beside them holds the same facts and the options of the import, so that they can be imported
again without questions.

- **The working folder is hidden and lies beside the recording**, and its name contains a digest of source, options and
  area. The same choices therefore continue after a break, and other ones never get mixed up with them. It is deleted
  after a success, or once nobody has continued it for seven days.
- **Fetching and importing are two tasks.** The server runs them in separate processes, so that a download that waits
  for the network does not keep others from importing files.
- **Keys stay out of everything else.** They come from the environment or from a private file, `keys/keys.json` in the
  data folder, and never travel in a request, a job or an option. The process that downloads finds them itself and ends
  afterwards. Messages, progress and tracebacks go through a filter that replaces every known key with `***`, also in
  its URL and Base64 forms. In the terminal and in notebooks it does not reach what other programs print that a source
  has started. That is a safety net and no sandbox, because plugins have the rights of the user.
- **The page can save a key** only if the server listens on this computer alone and does not run in a container.
  Otherwise it shows the command to type.
- **A sign-in happens in the browser.** The source gives the engine an `https` address at one of its own hosts, the page
  shows it as a button, and the source asks its server until the user is done. No password passes through visualizAIR.

The sources were chosen by what they allow and what they can answer:

| Source | Why | Main trap |
|---|---|---|
| OpenSky's historical database (Trino) | the only one with a position per second for years back, for people with access | OpenSky ends queries after about five minutes and suspends accounts that copy large parts, so the size of the queries follows from what they take (below). A download may have about 6,500 square degrees times hours |
| OpenSky's live interface | works with every normal account | 4,000 credits a day. Tracks are simplified, so each one is imported as one finished flight that is neither split nor joined |
| adsb.lol, half hours | real traffic in half a minute, without an account | The archive of a day has no table of contents. The program finds the half hours in it with 35 to 78 requests for parts of the file, as measured on ten days. Times are up to one step of 10 or 30 s too early. The GPS altitude is missing, so heights near the ground are not corrected for the air pressure, and too many movements are counted at airports: 429 observed arrivals instead of 380 in one hour over Germany |
| adsb.lol, whole days | exact times | 1 to 5 GB, whatever the area |

**The queries to OpenSky's database** are made in this way, because a query that is ended has loaded the database in
vain, and because its table is divided by hours only, so that a shorter time within an hour may read as much as the
whole hour:

- One query at a time, always limited to the partitions of its hours and never across midnight (UTC). It is ended with
  `DELETE` when the user cancels, after an error, and after four minutes. If that fails, no other query is sent.
- The first one asks for a day if the area has up to 4 square degrees, as around an airport, for ten minutes of Germany,
  and for five minutes of Europe. `EXPLAIN` reads nothing and can make it smaller.
- The time that each query takes decides about the next one. The aim is 60 s, up to 150 s are accepted for more than an
  hour, and the length at most doubles as a rule. If the bytes read do not go down with the length, whole hours are
  asked for.
- After a query that was ended, the next one asks for less: six hours instead of a day, then an hour, then half of it.
  One that was ended early for no visible reason is taken for chance once. After four in a row the download stops, and
  what is finished becomes a recording with a note on what is missing.
- Each finished piece is a file of its own, so a download that broke goes on behind it, whatever the size of the next
  piece is.

All of this was only tried with an invented server whose speed was made up. What the real one needs is not known.

Flightradar24 is left out, because its [storage rules](https://fr24api.flightradar24.com/docs/storage-rules) demand that
data is deleted 30 days after it was received, and a recording is made to be kept.

### Import steps

The import works in DuckDB with a memory limit, except for the search for jumps, which needs a few lines of Python. It
runs in the process that calls it, while an import from the page gets a process of its own (section 7). Every step
reports how many rows it changed or removed.

1. Drop invalid rows, positions older than 15 s and duplicates across all input files. Also drop repeated positions,
   where a moving aircraft is reported exactly where it was before, even if the source gives this a new time.
2. Mark positions that no aircraft can reach. They are kept and belong to the flight nearest in time, but they are not
   drawn. Altitudes that no climb explains are marked separately, because the position of such a row is good.
3. Split each aircraft's track into flights. Flight keys from the source come first, then a boundary reported by the
   source, then a gap of more than 10 minutes that is also slow, and finally any gap of more than 6 hours. A gap is slow
   if it cannot be explained by the aircraft flying on out of reception. This is judged against the usual speed just
   before and after the gap, so that the flights of a day do not depend on which other days are imported. The callsign
   alone never splits a flight, because it can be wrong for a while. Without flight keys, a stop on the ground of 2
   minutes or more then splits the flight as well, as described below.
4. Label each flight as airborne, never airborne or ground vehicle. Ground vehicles are left out unless the user wants
   them.
5. Label how each flight starts and ends: on the ground, in the air, or at the **edge of the data** (area, altitude
   limit or time). A track cut at the edge must not count as a landing, so the engine finds the edges by counting where
   tracks stop.
6. Write the three levels and the flight table, and record hours in which the source has no data at all.

Extra columns are kept, and a column with one value per flight, such as a VFR/IFR classification, becomes a property
of the flight that you can filter, colour and group by. Files without an aircraft address can use another column as
key.

The limits a user may want to change are options, and the import writes them to the manifest. A dataset appears only
when its import is complete.

**Stops on the ground** (`stop_s`, 120 s, 0 switches them off). Whoever lands and departs again with the same callsign
makes two flights, even if the receiver never lost the aircraft. The import cuts where the track comes down and climbs
again by 100 m, or by 50 m if the source reports that the aircraft is on the ground, and where it stood still in
between, or was not received near the ground, for at least two minutes. With that report, taxiing back to the runway
counts as well. The cut lies in the middle of the longest standstill or in the hole, so taxiing in belongs to the
arrival and taxiing out to the departure. No airport is needed for this, and a touch-and-go, a low pass, a go-around and
a shorter stop stay one flight. Without altitudes before and after, or in any other doubt, nothing is cut.

| Recording, imported without and with the rule | Flights before | after | Time of the import |
|---|---:|---:|---:|
| A month around one airport, OpenSky | 15,228 | 15,396 | 60 s, 64 s |
| The real day over Germany, adsb.lol | 19,895 | 20,297 | 42 s, 44 s |

An earlier version of the rule, with 401 cuts in the day, was compared with the airports. At 111 of the 168 cuts in the
month and 281 of the 401 in the day, the track before ends with a landing and the one after begins with a take-off at
the same airport, while 19 and 56 stay unclear. Two errors are known. A helicopter without the report that hovers for
minutes at exactly one height, after coming down and before climbing by 100 m, is cut. A stop at an airfield in the
mountains is missed if there is no report and a valley more than 100 m lower within 5 km. The year around Hamburg was
not imported with this rule yet.

### Storage

| Stored table | Content | Used for |
|---|---|---|
| `L0`, file `raw` | every point | selected flight, exact analysis |
| `L1`, file `5s` | one point per 5 s | normal map view |
| `L2`, file `30s` | one point per 30 s, plus points where the track turns | fast first picture, several days, weak machines |
| `flights` | one row per flight: callsign, aircraft, times, bounding box, how it starts and ends, your own columns | lists, search, filters |
| `coverage` | hours with and without data | showing gaps as gaps, not as quiet traffic |
| `manifest.json` | sources, licences, mapping, units, thresholds, row counts per step, versions. For an export that was imported again also its original sources (`origins`) and the area it was cut to | reproducibility |

Three more tables were planned and are not needed: map cells per flight, density and airport events. All three are
calculated from the 5 s level when somebody asks, and the server keeps the results. On the real day, flights through
an area take 0.1 s, a density map with cells of 6 km takes 0.9 s and the movements of all airports take 1.5 s. A
stored table would be a second truth, and another cell size, altitude band or filter would need the points anyway.

A dataset is a folder with one subfolder per UTC day. A flight is stored in one piece under the day on which it
starts, even if it crosses midnight. Values are stored in SI units with the unit in the name (`altitude_m`), while
every query also offers `altitude_ft`, `groundspeed_kt` and `vertical_rate_fpm`. You can open the Parquet files with
any other tool.

These sizes were measured for a real and a synthetic day:

| | Real day (adsb.lol, Germany) | Synthetic day, 1 point per second |
|---|---:|---:|
| Flights | 20,546 | 17,000 |
| L0 points | 6.0M, 143 MB | 40.1M, 565 MB |
| L1 points | 4.2M, 103 MB | 8.1M, 122 MB |
| L2 points | 1.7M, 44 MB | 1.5M, 28 MB |

They come from the prototype in `spike/`, while the engine writes a similar synthetic day of 40.1M points in 0.42 GB.

An airport archive has a different shape, because it covers a small area over a long time. In a real year of Hamburg
(OpenSky, 25 NM, below 10,000 ft), the 30 s level has 0.24 to 0.48 million points per month and 4.5 million in the
year, so the whole year fits on the screen at once.

The import itself was measured with the engine, on a desktop computer with an SSD and files that were partly in memory
already, so a slower disk and Docker will take longer:

| Import | Threads, memory limit | Time | Peak memory |
|---|---|---:|---:|
| Synthetic day, 40.1M rows from Parquet | 8, 4 GB | 66 s | 4.4 GB |
| The same | 4, 4 GB | 98 s | 4.3 GB |
| The same | 4, 1 GB | 112 s | 1.3 GB |
| Hamburg year, 93.1M rows in 366 Parquet files, 157,684 flights | 8, 4 GB | 247 s | 4.5 GB |

Most of the time goes into cleaning and splitting. During the import the disk needs three to six times the size of the
finished dataset, and about ten times with the limit of 1 GB, because data that does not fit in memory is put there.
The Hamburg year takes 1.65 GB.

The engine uses DuckDB over Parquet files, because this needs no database server and lets analyses use SQL, the files
outlive the tool, and any number of processes can read them at once.

### Export

What the filters leave goes into a folder with `flights`, `points`, `README.txt` and `about.json`, from the page, the
command line or `vz.export`. The formats are Parquet, CSV, GeoJSON and one file for the library `traffic`. An export
follows these rules:

- The same filters give the same numbers. Export and analyses share the code for filters, so a file has exactly the
  positions that an analysis counts. SQL on the stored files that was written separately gave the same rows in 24
  combinations of filters.
- Impossible points are left out unless somebody asks for them, and the number is stated, so that nobody draws them
  without knowing. `gap_before` is set anew where a filter has cut a hole.
- **The licence travels with the data.** If one source does not allow passing on, or its licence is not known, the
  first line of the file, the terminal and the page say so.
- An export can be imported again. A profile for tables reads the files without a question, and flights are neither
  split nor cleaned a second time. A real day and a month came back with every column identical. Each original source
  keeps its own licence, and what the user states is only added, so a way through files does not lose a prohibition.
- Nothing foreign is deleted, because `overwrite` replaces an export only if nothing else lies in its folder.

What a filter cut away is gone, even when the export is imported again. With an altitude band, positions on the ground
without altitude are missing, and some landings are not found in the new dataset. *Whole flights* avoids that.

These values were measured on the real day with 6.0M positions and 19,895 flights:

| | Command line, 6 threads | Memory | In the page, 2 threads, until the download | Size |
|---|---:|---:|---:|---:|
| Parquet | 3.3 s | 586 MB | 3.7 s | 160 MB |
| CSV | 5.6 s | 460 MB | 18 s | 848 MB, as zip 162 MB |
| GeoJSON | 5.6 s | 720 MB | 11 s | 181 MB, as zip 58 MB |
| traffic | 3.1 s | 659 MB | 3.5 s | 150 MB |

The page gives an export two threads, because with eight, playback seemed to lose about a fifth of its frames.

### Labels

What people say about flights lies beside the recordings, because it has to outlast them: a new import numbers the
flights anew, and the same flight can be in several recordings. [Label flights](labels.md) is the guide for users, and
[How labels are stored](label-files.md) is the reference of the format, with every kind of line and every field.

```text
labels/north-germany/
  labels.json              # id, title, version of the format
  people/ab.3f09c1.jsonl   # lines of ab from one computer, only ever added
  .gitattributes           # Git keeps the lines of both sides
```

- **A set is the union of all lines** in all files under `people`, by the id of each line. Columns, values, labels,
  decisions and what was taken back are all lines, and their order is the time and then the id. A copy is therefore
  merged by adding the lines that are missing, in any order and as often as one likes, and a copy of a file that a cloud
  drive has made needs no rule of its own. A database file could not be merged like this, and a service would have to
  run somewhere.
- **One file per person and computer.** The six digits in its name belong to the data folder, so that no two programs
  write into the same file. On one computer, a lock keeps several programs apart. A label counts as saved only when it
  is on the disk.
- **A label names no flight number**, but aircraft, callsign, start and end. It fits a flight if they have 90 % of their
  time in common, or if both ends are at most 30 s apart and at least half is common. Flights without an address are
  found by callsign or track. Otherwise a choice or a yes or no is carried, marked as such, if it covers at least half
  of the flight and other values less than a tenth, and all else is unclear.
- **How sure a value is** is calculated and never stored: the newest label of each person counts, and at least two who
  say the same agree. A decision names the labels that it is about, so a later one that says something else opens the
  question again. A rule or a model is never a person.
- **Nothing is dropped in silence.** Damaged lines, files that cannot be read, and lines that were there before are
  named, while the rest is still used. A set in a newer format is refused.

Labels are attributes of flights with the name `labels.SET.COLUMN` (section 7), so filters, colours, analyses and
exports need nothing of their own. An export with labels adds `not_features`, `split_by`, the reasons for flights that
were left out, and a label set with the lines about its flights.

These values were measured with an invented set of 100,000 labels for 160,000 flights: 1.5 to 1.9 s to read it, about
1 s for the first table of a column, 22 to 33 ms for one more label, and 663 MB of memory in the server instead of 196. In
the page with 51,000 labels, 33 to 35 ms pass between the click and **Saved**.

## 4. The 2D map

### Loading

Flights are grouped by the hour in which they start. One group at one level is a **chunk**, which is the only unit the
browser requests. Loading goes from coarse to fine:

1. The page loads `flights` and all L2 chunks, which give a complete, coarse picture of the day.
2. It replaces them with L1 chunks, and this is the normal working state. For long periods a chunk is a whole day, and
   L1 is loaded only around the current time window.
3. It loads L0 chunks for the current time window if they fit the memory budget. For sparse data such as the real day
   above, all of L0 fits.
4. Clicking a flight always loads that flight at L0.

The budget is 10M points, which is 240 MB at 24 bytes per point. Times are sent relative to the start of each chunk,
because the graphics card's numbers are too coarse for a whole year in seconds. Where a track has a hole in reception,
the line is interrupted.

For the number of aircraft in the air, the server sends the times in which each flight is airborne and received (0.55 MB
for the real day). The flight table alone would also count holes in reception and time on the ground.

### Drawing

Each track segment is one small rectangle, drawn from raw buffers with no per-point JavaScript, and what the user
changes costs very little:

| Action | What happens | Server request |
|---|---|---|
| Pan, zoom | camera changes | none |
| Move the time window, play | one number changes; chunks outside the window are skipped | none |
| Change the altitude band | one number changes | none |
| Choose weekdays and hours | the same as a time window, once for each span; chunks outside of all spans are skipped | none |
| Search, filter or colour flights | one small texture with a colour per flight is rewritten | none |
| Filter by an attribute, such as the runway | the same texture | one table the first time |
| Choose kinds or classes of airspaces | outlines of those that are shown, and small textures with their look, are rewritten | none |
| Choose kinds, airports or runways of procedures | the buffers of those that are shown are rewritten | none |
| Colour by altitude, time or speed | the graphics card looks the colour up in a scale of 256 colours | none |
| Hover, click | the graphics card reports the flight under the cursor | one flight on click |
| Flights through an area or an airspace | the server returns flight numbers, which go into the same texture | one small list, again after a change of times or altitude band |

The opacity follows the number of flights that are drawn at the moment, from 0.15 for a whole country day up to 0.8
for a few flights (section 9). Only one number of the layer changes, so playback does not get slower.

In playback, an arrow marks each aircraft that is received at that moment and shows its direction. The browser
calculates the positions of these markers for every picture and sends one small buffer, since there are at most a few
thousand.

The map background is MapLibre, and the tracks are drawn below its labels so that place names stay readable. The
default background is built from Natural Earth (public domain, about 9 MB), so the tool works offline. A different
MapLibre style or a PMTiles file is a setting.

### Measured speed

The table shows median frames per second at 1920x1080 with background map, full day / 30-minute playback:

| Data | Intel integrated | NVIDIA RTX 4070 Laptop |
|---|---:|---:|
| Real day, L0, 6.0M points | 46 to 55 / 77 to 100 | 138 / 273 |
| Real day in 3D | 49 / 94 | not measured |
| 1 Hz day at L1, 8.1M points | 45 / 119 | not measured |
| 1 Hz day at L2, 1.5M points | 58 / 92 | not measured |
| 1 Hz day at L0, 40.1M points | 9.5 / 57 | not measured |

Several things follow from these numbers:

- **L1 is the right default,** because eight million points stay fluid. All 40 million do not in the full view on
  integrated graphics, although playback does.
- **L2 is mainly a loading aid.** It is only a little faster than L1, because filling pixels then costs more than
  points.
- **Hourly chunks are worth it,** because they about double playback speed on the real day (94 to 100 fps against 50
  to 54). Without a background map they cost about 25 % on a full 2M-point day, while with one, no loss was visible.
- Colouring by altitude showed no measurable loss on the real day, although a few percent cannot be excluded (5
  alternating runs without a background map).
- Changing the flight filter on every frame still runs at 47 to 50 fps, so filtering while typing is realistic.

The finished page, with all panels open and one flight selected, reaches these frame rates on the Intel graphics (real
day, 6.0M points, 1920x1080, median of three runs):

| Full day | Pan and zoom | Playback | 3D: still / pan / playback | New filter every frame |
|---:|---:|---:|---:|---:|
| 45 | 48 | 65 | 46 / 47 / 64 | 37 |

The first tracks appear after 0.9 s and the whole day after 2.5 s. While the map moves and the computer is slow, the
page draws with fewer pixels, at the least half of them in each direction.

The page with plugins and results (step 3) was measured on 2026-12-27 against the version before, with the median
taken from nine alternating runs:

| | Before | Now |
|---|---:|---:|
| Full day, standing still (three runs) | 47.5 fps | 47.2 fps |
| Pan and zoom (three runs) | 49.2 fps | 49.7 fps |
| Playback | 69 fps | 73 fps |
| Moving the time window | 60 fps | 60 fps |
| Key in the search field to the picture | 24 ms | 26 ms |
| First tracks / whole day | 1.00 / 2.64 s | 1.03 / 2.63 s |

Runs of the same version differ by more than these numbers do, for example from 63 to 77 fps in playback. Only the
first tracks may have become a little slower, by 30 to 50 ms. Four more runs of each version after the last changes
gave the same picture.

A density map hides the tracks, and is therefore faster than they are:

| Density map, tracks hidden | Cells | Still | Pan and zoom | Pan in 3D |
|---|---:|---:|---:|---:|
| 6.3 km | 20,617 | 121 fps | 100 fps | 99 fps |
| 1.6 km | 321,307 | 95 fps | 93 fps | 91 fps |
| 0.8 km | 1,227,130 | 74 fps | 74 fps | 73 fps |

### Recurring times

"Monday to Friday, 06:00 to 09:00 in Berlin" is a rule about the clock on the wall. It is turned into spans of
absolute time once, with summer time taken into account, in the page and in the engine, and both have to pass the same
list of cases. The map draws each chunk once per span that touches it. All weekday mornings of a year are 261 spans,
but because only part of the pixels of the year is drawn, the map gets faster, not slower.

If a filter asks for something that has a moment, such as a landing, both the time window and the recurring times also
say when it was. "Weekday mornings" with "landed on runway 23" therefore keeps the flights that landed there on a
weekday morning (section 7). The page finds the moments in the chosen times once for each position of the window,
which takes 2.5 ms for 160,000 flights, so the map stays smooth while somebody drags it.

The page with step 4 was measured on 2026-12-28 against the version before. Both pages were open in one browser and
took turns, ten times each, on the Intel graphics. The desktop uses the same chip, so the ratio of neighbouring runs
says more than the frame rates:

| Real day, 6.0M points, 1920x1080 | Before / without | Now / with | Ratio, median (range) |
|---|---:|---:|---:|
| Nothing new switched on: standing still | 61.6 fps | 61.5 fps | 1.00 (0.99 to 1.01) |
| Nothing new switched on: pan and zoom | 62.8 fps | 62.7 fps | 1.00 (0.98 to 1.01) |
| Nothing new switched on: new filter every frame | 41.9 fps | 40.5 fps | 0.98 (0.83 to 1.13) |
| 284 German airspaces, 2D: standing still / pan and zoom | 62 / 63 fps | 59 / 61 fps | 0.96 / 0.96 |
| 284 German airspaces, 3D: standing still / pan and zoom | 62 / 63 fps | 56 / 57 fps | 0.91 / 0.91 |
| 3,418 airspaces of six countries, 2D: standing still / pan and zoom | 64 / 65 fps | 58 / 58 fps | 0.90 / 0.89 |

With nothing new switched on, the calls to the graphics card are the same as before, one by one. Playback and dragging
the time window scatter too much for a statement (0.7 to 1.4), but show no loss. In 3D, six countries cost about a
fifth, although those runs were disturbed. In an earlier comparison, 06:00 to 09:00 alone was 2.3 to 3.3 times as fast
as the whole day. When the desktop is busy, all these frame rates can fall by half and more, with airspaces and
without.

## 5. The 3D view

A 2D/3D switch tilts the camera and raises the altitude scale from 0 to a chosen exaggeration. No data is reloaded,
and filters, playback and picking stay the same. The prototype did this at the same speed as 2D, and picking returned
the right flight.

Airspaces are drawn as outlines at their lower and upper limits, with upright edges at real corners. Only those that
are shown are in the buffers, and corners closer than half a pixel are left out, which is decided anew for every
second zoom level. With the German data at zoom level 6, this takes more than half off the time that airspaces cost in
2D, and it changes 0.1 % of the pixels. The speed is in section 4. Only the selected airspace has filled walls,
because many transparent volumes behind each other cannot be sorted perfectly, and nobody could read them anyway.

Procedures are lines at their heights, with the same altitude scale as the tracks. Only the selected one has thin
upright lines from its points to the ground. Where no height is known, the line lies on the ground.

The engine sends the lines of procedures as pieces that are ready for drawing: what is published, the corners that an
estimated turn cuts off, and the turns. The page only has to choose which of them to show and to draw the corners with
dots, and does no geometry of its own.

Results of analyses lie flat on the ground in 3D, with the tracks above them.

Terrain, a globe view and pressure correction of altitudes are not in the first release. Limits given relative to the
ground are approximated and marked as such.

## 6. Interfaces

### HTTP

Bulk data is sent as Arrow, and everything else as JSON. FastAPI publishes a description of the interface, from which
the TypeScript types are generated, and any other program can use the same endpoints.

| Endpoint | Returns |
|---|---|
| `GET /api/datasets`, `GET /api/datasets/{ds}` | datasets, one manifest |
| `GET /api/datasets/{ds}/flights.arrow` | flight table |
| `GET /api/datasets/{ds}/tracks/{day}/{level}/{hour}.arrow` | one chunk |
| `GET /api/datasets/{ds}/flights/{id}.arrow` | one flight, all columns |
| `GET /api/datasets/{ds}/airborne.arrow` | when each flight is in the air and received |
| `POST /api/datasets/{ds}/flights/search` | flight numbers for an area or an airspace, within time window, recurring times and altitude band |
| `GET /api/plugins` | plugins, their parameters and web modules, and what is wrong with them |
| `GET /api/plugins/{plugin}/web/{version}/...` | files of the web part of a plugin |
| `POST /api/analyses/{plugin}/{analysis}` | starts an analysis, returns a job or a stored result |
| `POST /api/attributes` | calculates attributes of flights, returns a job or a stored result. The body names the dataset and the attributes: `airports.runways`, `points.squawk` or `labels.SET.COLUMN` |
| `GET /api/labels`, `POST /api/labels` | label sets with columns, people and problems; make one |
| `PUT /api/labels/me` | the short name that is proposed at the next start |
| `POST /api/labels/{set}/columns`, `PUT /api/labels/{set}/columns/{column}` | add a column, change one |
| `GET /api/datasets/{ds}/labels/{set}/{column}.arrow` | one row per flight with a label in this column |
| `POST /api/datasets/{ds}/labels/{set}` | give, take back or decide a label, for up to 1,000 flights. The answer comes when it is on the disk |
| `GET /api/datasets/{ds}/flights/{id}/labels/{set}` | everything that was said about one flight |
| `GET /api/datasets/{ds}/labels/{set}/summary` | how many flights have which agreement, and labels without a flight |
| `GET /api/jobs`, `GET`, `DELETE /api/jobs/{id}` | what is being calculated or imported; progress, cancel |
| `GET /api/results/{id}` | result: facts, layers, charts, notes, columns of the tables |
| `GET /api/results/{id}/tables/{table}.arrow`, `.csv`, `.parquet` | one table, for the page or to keep |
| `GET /api/results/{id}/charts/{n}.png` | a picture made with matplotlib |
| `POST /api/datasets/{ds}/exports/preview`, `POST /api/datasets/{ds}/exports` | how much an export would have, and its licence; start one, returns a job |
| `GET /api/exports/{id}.zip` | a finished export |
| `POST /api/results/{id}/show` | a notebook asks the open pages to show its result |
| `GET /api/aero` | sources with their countries, and the sets on this computer |
| `POST /api/aero/fetch`, `POST /api/aero/inspect`, `POST /api/aero/import` | download countries; look at own files; add them, also in the place of an older set |
| `DELETE /api/aero/sets/{set}`, `GET /api/aero/sets/{set}/issues` | remove a set; what could not be read, and why |
| `GET /api/aero/sets/{set}/{table}.arrow` | airspaces, navaids, points, procedures, their legs, or the pieces of line to draw, of one set |
| `GET /api/aero/airports.arrow`, `runways.arrow` | airports and runways of the world |
| `GET /api/files` | folders and files that can be imported |
| `POST /api/imports/inspect`, `POST /api/imports` | what the files are and what is unclear; import them |
| `GET /api/sources` | sources of recordings with their options, and whether the keys they need are set |
| `POST /api/sources/{source}/estimate`, `POST /api/sources/{source}/download` | what a download would cost; start it, returns a job |
| `PUT /api/keys` | save or delete a key. It is write-only, and works only on this computer |
| `GET /api/sessions`, `GET`, `PUT`, `DELETE /api/sessions/{ds}/{name}` | saved views, by dataset |
| `GET /api/last`, `GET /api/last/state`, `PUT /api/last` | what was open last, and how each recording was left; keep it for the next start |
| `GET /api/style` | the current style, or the mistakes in it |
| `GET /api/config`, `GET /api/basemap.json` | settings of the server; background map |
| `WS /api/events` | job progress, plugin and style reload, new labels, messages from a notebook |

There is no endpoint that accepts SQL, because SQL is for Python, on your side of the server.

A label is sent with the `version` of the recording and the `setId` of the label set. If either has been replaced in the
meantime, the answer is 409 and nothing is written, because the flight numbers or the columns could mean something else.

### Shared state

The viewer holds one state object with the time window, recurring times, cursor, altitude band, flight filter with
attributes and area, aeronautical sets and what of them is shown, selection, camera, and the analyses with their
parameters and layers. Panels, layers and plugins read it, subscribe to it and change it, so clicking an airport in
one panel updates the map, the lists and every plugin.

Saving that object as JSON gives a **saved view**, a file on the server's side that belongs to one dataset. The page
also keeps the object in the browser tab, so a reload changes nothing. Both are checked when they are read, and a value
that does not fit the recording is left out. A view stores which analyses were shown but not their results, which are
calculated again. If a set of airspaces is gone, the newest one of the same source and country takes its place.

For the **next start**, the server keeps the object as well, in the folder `last` beside the saved views. It is the
server and not the browser that does this, because the port, and with it the storage that a browser grants, can change
from one start to the next, and in a container only the volume lasts. The object is split in two. What stays when you
open another recording, which is 2D or 3D, the look, the aeronautical sets, and speed and trail of the playback, is in
`start.json`, together with the recording that was open and the folders that were served. The rest is in one file per
recording, named by a hash of the real path so that a link leads to the same file, and one for the airspaces alone. Only
the user can read them on Linux and macOS. Both parts have the format of a saved view and are checked in the same way,
and a file that is damaged or comes from another version counts as none, because a start must never fail over it.

The page compares what is shown with what the server has, or with how the recording was opened, and sends only the part
that somebody has changed. The other part is null in the request, and the server keeps what it has of it. Whoever only
looks, with `--fresh` or after a request for the kept state has failed, therefore overwrites nothing. The map also moves
without anybody doing it, for example when it fits a recording into the window, so its position counts as a change only
after a click, a key or the wheel. A time window that covers the whole recording is not written down, because the
recording may have more days the next time.

The page writes at most every two seconds after a change, not during playback, and once more when it closes. Browsers
take no more than 64 KB at that moment, and because a long list of chosen flights is larger, a view with one is written
0.3 seconds after a change. Neither the start of the page nor a change to another recording waits for a write, and for
an answer they wait two seconds at most. Files are replaced as a whole but not locked, which means that with two pages
the last one to write wins. A list of chosen flights that would make the request larger than 1 MB is left out, and the
page says so at the next start.

Each start of the server has a random number, `run` in `GET /api/last`, which the browser tab keeps with its view. After
another start, which may show another folder with a recording of the same name, the view of the tab does not count, and
the server says how that recording was left. A page that stays open while the server is replaced asks for the number
when the files of its recording have changed. What it sends in the meantime names the version of the files that it
shows, and a server with other files under that name does not keep it.

Without a recording, `viewer.place` is `airspace` instead of `recording`. The viewer then draws only aeronautical data
and holds no flights, so this costs a recording nothing.

## 7. Plugins

A plugin is a folder or an installed package, and every part of it is optional. [The guide](plugins.md) shows how to
write one, and this section says how plugins work and why.

```text
slow-traffic/
  plugin.py          # analyses, attributes of flights, readers and sources for recordings and aeronautical data
  web/index.js       # layers and panels, plain JavaScript or built from TypeScript
  profiles/*.toml    # table layouts for the import
  style.toml         # default colours and sizes of this plugin
```

`visualizair plugin new <name>` creates a working example in the user's plugin folder, and `visualizair plugin check`
tries a plugin on a small made-up recording. The server looks for changes once a second, so a saved file is in the page
at once. Mistakes appear there with file and line, and everything else goes on. Only TypeScript authors need Node, for
the build step; Python authors and users never do.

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
    found = ctx.table("cells", """
        SELECT hex_cell(longitude, latitude, 12) AS cell,
               sum(dt_s) / 60 AS minutes, count(DISTINCT flight_id) AS flights
        FROM scoped_points_5s
        WHERE groundspeed_kt < $kt AND altitude_ft > $ft
        GROUP BY cell""", kt=p.below_kt, ft=p.above_ft)
    return vz.Result(tables=[found], layers=[vz.layers.Hexagons(found, fill="minutes")])
```

From this the tool produces a parameter form, a job with progress and cancel, a stored result, an Arrow endpoint, a map
layer with legend and tooltip, and an export. Layers can be hexagons, points, lines, polygons, the tracks of chosen
flights, or your own. Instead of using SQL you can return pandas, Polars or Arrow tables, and charts are written in
Vega-Lite or matplotlib.

`scoped_points_5s` is the 5 s level with the filters currently set in the page, whereas `points_5s` is all of it. These
views have whole rows, while the map also cuts the line between two rows, so a flight that crosses the end of the time
window between two rows is on the map but not in the views. For an hour below 10,000 ft that was 1 flight of 1,390, but
with an altitude band of only 100 ft it would be a quarter of them. The density map therefore cuts its lines like the
map does: from 12,000 to 13,000 ft it finds 117.9 h, as the map shows, where whole rows gave 98.6 h.

The same function runs without the page, with `vz.run(cells, dataset, below_kt=200)` in a notebook or
`visualizair run slow-traffic.cells` in a shell. If the page is open, `result.show()` in a notebook sends its result
there.

### Python: attributes of flights

The filters for columns of the flight table are fixed by the recording. What changes during a flight is there without a
plugin as well, as `points.` and the name of a column, and so are labels, as `labels.SET.COLUMN` (section 3). Everything
else that somebody wants to filter by is a question for a plugin, such as which runway a flight used, how long it was in
a holding, or which sector it entered first. Such a function returns a table with `flight_id` and one row per event, and
the page makes a section of filters from its columns.

```python
@plugin.flight_attributes(id="holdings", title="Holdings")
def holdings(ctx: vz.Context) -> vz.Table: ...
```

- Conditions on several columns have to be true of the *same* row, because a landing at EDDH and a take-off from runway
  23 somewhere else are not a landing on runway 23.
- **A landing is a moment**, so a plugin marks the column with the time of its events, and then only those within the
  time window and the recurring hours count. Without this rule "landings on 25L between 6 and 9" would also find flights
  that were in the air then and landed at noon, which at Frankfurt on the real day gives 57 instead of 43. The page,
  `vz.Scope` and the shell follow the same rule, and "without any" means no row that counts.
- The table is calculated once, for the whole recording, when somebody opens the section. After that, filters are a
  matter of milliseconds in the browser.
- `vz.Scope(attributes=...)`, `visualizair run --attributes` and `ctx.attributes(...)` use the same table.
- `points.squawk` has one row per value of a flight with its share of the positions in percent. The same goes for all
  texts, for yes or no, and for whole numbers with at most 500 different values. Other numbers give the lowest, highest,
  first and last. For 76.7 million positions the first time took 2.6 s, and after that 0.04 s.
- An analysis that reads labels says so with `labels=True`. The labels then belong to the key of its stored result, so
  that a new label makes the result old, and all other results stay.
- If a plugin breaks, its filter stays in place, marked, and hides nothing, while the section and the tab for analyses
  say what is wrong.

### Hexagons

H3 was the plan, but the grid is now our own. It consists of rows of equal hexagons on the Web Mercator map, 2^level of
them around the equator, and is calculated with plain SQL.

| | H3 | Own hexagons |
|---|---|---|
| In DuckDB | an extension that has to be downloaded when it is first used; the Python package is too slow for millions of points | macros, nothing to install |
| 4.2M points into cells of similar size, with the sum of time | 0.79 s for 139,000 cells (extension) | 0.24 s for 173,000 cells |
| Lines | samples along the line | each line is split exactly at the borders of the cells |
| Drawing | shapes from a library, for every cell | one shape for all, which the graphics card puts in its places |
| Size of a cell | nearly the same worldwide | shrinks towards the poles: in the north of Denmark its area is a third smaller than in Munich |

The last line of the table is the price of this. A density is therefore always given per km², with the true area of each
cell on the sphere, and the real width of a cell is stated with every result. Because the size doubles from level to
level, "about 5 km" means the nearest level, which is 6.3 km in Germany. For comparisons between countries with counts
instead of densities, choose H3 in a notebook.

### TypeScript: layers and panels

```ts
import {definePlugin} from '@visualizair/sdk';
import {ScatterplotLayer} from '@deck.gl/layers';

export default definePlugin({
  api: 1,
  id: 'slow-traffic',
  layers: {
    // Drawn for vz.layers.Custom("bubbles", table).
    bubbles: ({id, beforeId, opacity, table}) => new ScatterplotLayer({
      id, beforeId, opacity, radiusUnits: 'pixels',
      data: table.binary({getPosition: ['longitude', 'latitude'], getRadius: 'minutes'}),
    }),
  },
  panels: {
    summary: {
      title: 'Slow traffic',
      mount(el, host) {
        const draw = async () => {
          const result = await host.run('slow-traffic.cells', {below_kt: 180});
          el.textContent = `${(await result.table('cells')).numRows} cells`;
        };
        draw();
        return host.data.onChange(draw);    // what is returned is called when the panel closes
      },
    },
  },
});
```

Layers and panels both receive a `host`, which offers the following:

| Part | Purpose |
|---|---|
| `host.run(...)`, `host.show(...)` | run a Python analysis and get its tables; show it as if the user had started it |
| `host.data` | flight table, what is on the map, details of one flight, message after a change |
| `host.state` | read, change and subscribe to the shared state |
| `host.select(...)`, `host.filterFlights(...)` | mark flights; show only these |
| `host.tracks.style(...)` | colour or hide flights by a value per flight, with no geometry sent |
| `host.style` | colours and scales of the current style, settings of the plugin |
| `host.map` | add layers, move the camera, take a picture |
| `host.notify(...)`, `host.signal` | a short message; the end of the panel |

**Panels receive a plain page element**, so you can use React, Svelte, D3 or nothing, and the tool's own use of React
stays hidden. **Layers can be any deck.gl layer, including your own shaders.** Plugins share the page's copy of deck.gl
and luma.gl through a browser import map, and a second copy of it is refused.

**Mistakes are shown, not swallowed.** Failed modules, layers and panels appear above the results, with file and line.
The same goes for shaders that do not compile and layers that draw nothing, which deck.gl alone would pass over in
silence.

### Rules

- Python plugins run in worker processes, never in the server, with up to two for analyses and one for each import. The
  workers have lower priority and at most 6 threads each, and loading tracks was not slower while an analysis ran.
- Cancel interrupts DuckDB and Python. What does not stop within 2 seconds is ended with its process, and the next
  analysis gets a new one. The workers end with the server, even if it is killed.
- Plugins have the same rights as you, and there is no sandbox, so install only plugins you trust.
- `api: 1` marks the interface version. Because deck.gl is part of the TypeScript interface, a new deck.gl major version
  means a new interface version. That is why the page starts with deck.gl 10.0.0, released on 2026-12-25, and not with
  9.4: both were equally fast in our measurement, and plugins written for 9 would soon have needed changes.
- A plugin that ends the process while it is loaded, or never finishes loading, is left out and named, while the others
  go on.
- Results are stored under plugin code, parameters, dataset, filters and the plugin's settings, up to 2 GB. From click
  to picture, a density map of the real day takes 1.4 s the first time (2.4 s with cells of 1.6 km) and 0.14 s the
  second time, while arrivals and departures take 1.9 s and 0.2 s. For a year around Hamburg the calculation alone takes
  3.6 s and 5.6 s.
- The first time, the runways of all landings and take-offs take 1.9 s from the click to the values on the real day and
  9.4 s for the year around Hamburg. The second time it is 0.1 s in both. The goals were 1 s and 5 s.
- New or removed aeronautical data changes the key of all stored results, because a plugin may have used it, so
  everything is calculated once more after a download.
- What a result was calculated from stays with it, on its card and in the caption of a saved picture. If the filters
  have changed since, both say so.

### Adding a source

```python
@plugin.trajectory_reader
class MyRadarLog: ...          # inspect() and read(), see section 3

@plugin.trajectory_source
class MyLab: ...               # estimate() and fetch(), see section 3

@plugin.aero_source
class MyAis: ...               # countries() and fetch(), see section 8

@plugin.aero_reader
class MyFormat: ...            # detect() and read()
```

A test kit ships with the engine: `visualizair.testing.check_reader` runs a reader on your sample file and checks units,
required columns, order and whether every lost row was reported. The bundled readers have to pass the same checks.

### The two bundled analyses

Both lie in the engine, in `packages/visualizair/src/visualizair/bundled/`, so a notebook has them too. A test checks
that they use only what the guide for plugins describes.

The **density map** (`density.map`) shows time spent or distance flown per km², or the number of flights, by cell size
and altitude band, always for the filters of the page. An independent calculation from the Parquet files agrees in the
totals of the real day (10,713.9 h, 6,491,893 km) and in time, distance and area of twenty single cells, to less than a
millionth.

**Arrivals and departures per airport** (`airports.movements`) gives totals and counts over time, with airports sized on
the map, where a click shows the flights. *Observed* movements were seen near the ground at the airport. *Inferred* ones
only follow from where the track ends, how it sinks and in which direction, so they are listed separately. Tracks cut at
the edge of the data are not counted, and neither are touch-and-goes and low passes. First and last contact are not
labelled as take-off and landing times, and heliports only count for helicopters that stop there.

Heights are corrected for the air pressure, per hour and square of 2 degrees, with those aircraft that send both
altitudes. For flights left out of the correction, errors above 50 m fell from 12 to 2 % (real day) and from 5 to 3 % (a
month around Hamburg).

To find out how good the inferred movements are, tracks whose end is known were cut off at random below 1,500 m. Of
those called inferred, 99 of 100 were right at large airports, 87 to 89 at medium and 80 to 85 at small ones. Taking the
nearest airport, as is often done, would be right in only 41 of 100 approaches to a large airport from 600 m. The
thresholds come from the same day, so other data may do a little worse.

**Runways** (`airports.runways`) are attributes of flights from the same plugin. They give airport, runway and time of
each landing and take-off, with the kind of evidence. A runway is only named if it is clear; otherwise the row says that
it is not, and nothing is guessed from the wind. On the real day 9,325 of 12,797 movements have one. Of those at
airports whose runways are known it is 94 % at large, 62 % at medium and 42 % at small ones, and the result states these
shares for the data at hand. At Hamburg it is 99 % over the year.

As a test, 2,900 landings whose runway is clear from points on it had their tracks cut 3 km before the threshold. After
that, 2,745 are still right, 6 are wrong, and 149 have no runway or are no landing any more. This compares the method
with itself on better data, and there was no comparison with the records of an airport. Take-offs that are first
received in the air often have no runway.

Two rules came from looking at single tracks. Being on a runway more slowly than 30 m/s is no proof if the approach was
in line with another one, for aircraft also taxi along runways. And where strips lie side by side, a point belongs to
the one whose middle is nearest. On the real day this took a wrong runway from 4 movements, corrected 4 and found 4
more, while at Hamburg nothing changed.

### Importing from the page

The page lists folders and files, shows what `inspect` found, asks what is unclear, and opens the new dataset when it is
ready. It is the same import as on the command line. New datasets go into the first folder given to `visualizair serve`
that is not a dataset itself. Only files in the user's own folder and beside the datasets can be chosen, without hidden
ones, and `--import-from` sets other places.

## 8. Aeronautical data

[The page for users](airspaces.md) explains sources, licences and heights, while this section says how it is built.

| Source | Content | How it arrives |
|---|---|---|
| OurAirports | airports and 34,954 directions of runways, worldwide | bundled (public domain) |
| openAIP, the default | airspaces, navaids, reporting points per country | you tick countries, the tool downloads and keeps them |
| Your AIXM 5.1 file | airspaces, navaids, points and procedures, often with upper airspace and sectors | you add the file in the page or with `visualizair aero add` |
| Your GeoJSON file | what you have drawn: areas, routes and reporting points | the same way; you say which property is the name and the limit |

### Adapters

Two questions are kept apart: *where* the data comes from, and *how* the file is read.

```python
class AeroSource(Protocol):                 # where: the only part that uses the network (shortened)
    id: str
    licence: Licence
    hosts: tuple[str, ...]                  # servers that files may come from
    def countries(self) -> Sequence[str]: ...
    def fetch(self, ctx, country) -> list[Document]: ...

class AeroReader(Protocol):                 # how: turns files into records
    id: str
    Options: type[BaseModel]                # the page makes a form from it
    def detect(self, probe) -> Match | None: ...
    def read(self, documents, options) -> Iterable[Record]: ...
```

A new country with AIXM files therefore needs only a source, and a new format only a reader. Both can come from a
plugin, and the engine checks every record again, whoever has read it.

### The common model

- **An airspace has one or more volumes**, each with its own shape, limits and class. Spain, for example, stacks several
  classes in one airspace.
- **Kind and class are separate.** Kinds (`ctr`, `tma`, `restricted`, `sector`, ...) belong to groups such as
  "controlled", so a filter works across sources. The German AIXM file has no type "TMA" at all, although openAIP lists
  158 there. The original code is always kept.
- **Areas of control centres are sectors.** The German file calls them CTA and UTA, without a class. They cover the
  whole country and say who is responsible, not what is needed to fly there, so a CTA without a class is a `sector` if
  the file gives classes elsewhere.
- **Limits keep value, unit and reference** as published, plus a comparable height in metres with a note on how reliable
  it is. Nothing is corrected for air pressure or terrain.
- **A class with an open end** gets the limit of its airspace, with a note that says so, and levels without a class stay
  as a volume without one. In Spain six airspaces depend on this, among them the control zone of Barcelona.
- **Licence, date and publisher belong to each file**, and every record points to its file. An unknown licence counts as
  restricted, not as free. Terms of use that stand in an AIXM file are kept and shown.
- **Nothing disappears silently**, because whatever cannot be used goes into a list of issues that the page shows as a
  report. One odd value never stops the whole import.
- **Parts of a larger airspace** are hidden only if the source names the larger one, and if that one has the same kind
  and class, really covers them and is itself on the map.
- **Hours of activity** are kept and shown, but not applied.
- **A procedure has parts, and a part has legs**, in the order in which they are flown: the way from one runway, the
  common part, the final approach. Departures, arrivals, approaches, VFR routes and any other line are the same record
  with another kind, so a route drawn by hand is shown, listed and queried like a published one. The adapters did not
  change for them.

You choose sets, then kind and class, and the altitude band also applies. If a country has several sources, they are not
merged, and you choose which ones are shown.

A **set** is one source, one country and one date, stored as a folder of Parquet files and a summary. Sets do not belong
to a recording. A new download is a new set beside the old one, so a saved view and a result can name what they were
made with, and two different files with one title and date are two sets. A set that is damaged is named, can be removed,
and does not keep the others from being used.

### Procedures

The German AIXM file decided most of what the reader does. Its legs name the point at which they end as their start, and
their lines stop at a point and begin again after the turn. The reader makes the line longer if the next one begins
straight ahead, or puts in the one arc that touches both lines. It added 813 turns in this way, 697 of them with a side
that the file publishes. Everywhere else the gap stays, and the procedure says so. How many metres of a leg were
calculated in this or another way is stored with it, in all a tenth of the length. Of 1,918 procedures, 1,140 are drawn
completely and 16 in part, while for 762 the file does not give the way.

A second program with code of its own compared all 1,918 procedures and 12,265 legs with the raw file, among other
things their order, heights, speeds, turns and points, and found no difference except names and points that the reader
cleans on purpose, and one leg without a line. For legs that go straight from point to point, 6,046 of 6,063 published
lengths agree with our lines within 20 m. Nobody has compared the lines with the published charts, and there was no real
file of another country.

Heights between the published ones are assumed for drawing, and `aero/profile.py` says how. They are stored beside the
published ones and never in their place. A published height that no aircraft could reach from its neighbours is kept and
reported, but not drawn, which concerns two legs of the German file.

Turns at fly-by points are not published, so `aero/turns.py` estimates them for all readers, with 3° per second at
250 kt or the published lower limit, and [the page about airspaces](airspaces.md#turns-that-are-estimated) lists its
assumptions. They are in a table of their own, `procedure_turns`, because a published path must stay what the file says.
A leg only stores how many metres at its ends nobody flies any more. That is the least that all ways over it cut off,
since several parts can meet at a point, and one of them may lead straight on.

An arc that does not fit is left out instead of made tighter. In the German file, 9,476 legs end at a fly-by point. At
3,327 of these points, 3,337 turns are estimated, at 2,538 the way goes on straight or the file has the turn itself, and
at 17 a turn does not fit: 13 times because the next or the last line is an arc that begins or ends at the point, and 4
times because a line is too short. The others are first points, holdings and ends of a procedure. No two turns overlap
there. A check with separate code found all 3,337 on the right side and with the right radius, touching both lines to
within 0.4°, and no gap in the solid way.

The leg that leads to a point decides whether it is flown by. The final approach often begins with the last point of the
approach once more, and at 217 points the file says fly-over in this row, although the leg into the point says fly-by.
On a recorded day over Germany, flights passed 22 such points 167 times with a turn of at least 20°, and in 90 % of the
cases they were inside by more than half of what the estimated turn cuts off, much as at points without the
contradiction.

The estimate was compared with one month of flights at Hamburg, which passed the turns of the procedures there 8,416
times. In 90 % of the cases the flight was nearer to the estimated turn than to the published corner. In 82 % of the
turns of at least 15°, it cut the corner more than the estimate, because the departures turned at about 2.3° per second
instead of 3°, with a bank of about 23°.

Files describe a holding pattern without its size, so `aero/holds.py` draws the racetrack for all readers, with the same
rate of turn and [the assumptions that the page about airspaces lists](airspaces.md#holding-patterns). It has a table of
its own as well, `procedure_holds`, and the published inbound track stays in `procedure_legs`. A turn into the leg after
the hold is estimated as if the hold was not there, which concerns 33 turns of the German file, all at Frankfurt. The
file has 1,029 legs that hold, and every one of them could be drawn. A check with separate code and another projection
found that all of them begin and end at the point, turn to the published side, are level, and keep to the exact outline
within 1 cm.

The inbound tracks of that file turned out to be 1 minute long at the published limit, converted from an indicated speed
to a speed through the air at the lowest height that is published for the leg, with 15° more than in the standard
atmosphere. Of the 883 legs with a limit of their own, 96 % agree with this within 1 %. We do not convert speeds like
that for the turns, because the turns at fly-by points do not do it either.

The turns of a holding pattern have a rule of their own, because ICAO Doc 8168 limits the bank in a holding to 25°. Above
170 kt, 3° per second would need more than that, so at 230 kt the racetrack is 6.1 km wide and not 4.5 km. Flights with
more than 200 kt over the ground at Hamburg were 6 to 8 km wide, as the page about airspaces says. The turns at fly-by
points keep to 3° per second at every speed.

The file also has 156 holding patterns that no procedure uses, 36 of them on routes. They are not read yet, which the
report of an import says, and neither are the 26 in the British file.

The three German files with procedures, waypoints and navaids are added in 14 s, 3 s of them for the turns, with 0.3 GB
of memory. On the map, the legs that several procedures share are drawn once, from one set of buffers per set. With the
real day over Germany, all flights and 585 procedures, panning and zooming in 2D at zoom level 8 ran at 60 frames per
second, against 62 without procedures. The estimated turns have raised the number of edges to draw for these procedures
from 15,034 to 37,449, but that is little beside the 6 million edges of the flights, and no loss could be measured.
Six runs with the estimated turns alternated with six runs of the page before them. The average was 60 frames per second
against 61 at zoom level 8, and 64 against 61 at zoom level 10, while single runs differed by up to 10.

An own file can take the place of an older version of itself. The new set is complete before it changes places with the
old one, so an import that fails or is cancelled leaves exactly one of the two.

### Flights through an airspace

The engine cuts each line between two points of the 5 s level at the limits of time and height, and compares it with the
outline, exactly and with holes. Heights are compared as they are. One volume takes 0.2 to 0.4 s on the real day, a
control centre with 15 volumes 2.5 s.

The result was checked with an independent calculation, using another library and outlines that were read from the AIXM
file a second time by other code. It gives the same flights for eight of nine airspaces in Germany and one flight more
or less for the ninth, whose edge is a few metres elsewhere. With every received point instead of one per 5 s the
difference is up to 7 flights of 6,238.

### The first sources

**openAIP focuses on lower airspace.** Its German file has 769 airspaces, no control sectors and 45 airspaces that reach
FL 245, whereas the official German AIXM has 1,682, with 434 sectors and parts of sectors, and 498 that reach FL 245.
For en-route work, adding AIXM therefore matters. Where both have something, they agree: 636 of the 769 have a
counterpart of the same shape, none of them with a different class, and limits differ mostly for class E.

**openAIP is for non-commercial use** (CC BY-NC), so it is downloaded to your machine and never shipped. The download
address works without a key but is undocumented, and the official interface with your own key is the fallback. Because
there is no list of the countries that have data, the program has its own, made on 28 December 2026 by asking for the
head of each of the 250 files, of which 132 exist. The command line also takes any other code, in case one is added.

**AIXM is read by our own code**, not by GDAL as first planned, because GDAL returned shapes for only 1,513 of 1,682
German airspaces. Our reader returns all 1,682, five of them with a part that is missing from the file. A second,
separate reading of the raw file found the same limits and classes for all others, and edges at most 10 m apart. That
difference comes from arcs, which are drawn as short lines at most 10 m from the true curve.

openAIP Germany and Austria arrive in 3.7 s together, and the German AIXM file is inspected in 3.3 s and added in 4.8 s.
In the page, a click on the stored set shows it after 0.2 s. Sources offer the current cycle only, so the page warns if
your recording is from a different period. It also warns if the file states no date.

## 9. Style

For the map, the style cannot be CSS, because deck.gl draws on the graphics card and uses CSS only for its buttons and
tooltips. We also tried real CSS syntax with rules such as `airspace[class=D]`. It worked and was fast, but browsers
ignore CSS mistakes without a message, and Python charts could not reliably read the same file.

So there is one file, `style.toml`, with rules that work much like CSS, and the page's own CSS variables are generated
from it. Your file contains only what you want to change:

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

[airspaces.groups]
special_use = "orange"                # prohibited, restricted and danger areas

[light.palette]                       # only in light mode
orange = "#c2410c"
```

| Part | What it controls |
|---|---|
| `palette`, `page` | named colours, text and background of the page |
| `scales` | colour scales for altitude, time, speed and density, with unit and a colour for missing values. Viridis and its relatives are there by name |
| `tracks` | default look, selection, and rules by column |
| `airspaces` | a colour for each group of kinds, width of lines, opacity of areas, size of names |
| `procedures` | a colour for each kind, width and opacity of lines, size of names |
| `basemap` | background map |
| `plugins.<id>` | settings of a plugin, whose own `style.toml` declares their names, types and defaults |

**Which value wins** is decided in two rounds. First come the plain values, from weakest to strongest: built-in, plugin,
your file, saved session. Then come the rules, in the same order, so changing a colour in the page does not remove your
rules. `show = false` always hides.

In use, the style behaves as follows:

- Saving the file updates the map without reloading data, which took about 0.1 s in the prototype.
- A mistake is reported with line, reason and a suggestion, including misspelt columns and groups, and the last working
  style stays active.
- Tracks can differ in colour, opacity and visibility, but width is the same for all tracks.
- The opacity of tracks is `"auto"` unless a number is given, in the file or with the slider in the page. The opacity of
  a rule is always a number and does not depend on how many flights are drawn. Python follows the same formula.
- The default colours are chosen to remain distinguishable with red-green colour blindness, and width, dashes and fill
  repeat the information.
- Python charts use the same colours and scales, for example with `vz.style.load().cmap("altitude")`.
- Layers of a result name their colours and scales instead of carrying them, so a change of the style or from dark to
  light needs no new calculation.
- Style files from others are treated as untrusted text and can never run code in the page.

## 10. Running it

[Getting started](getting-started.md) and [the page about Docker](docker.md) have the commands. You run either one
container without extra services or the Python packages. Both are built from this repository, and there is no finished
package or image to download yet. Drawing happens in your browser, so the container needs no access to the graphics
card. On macOS and Windows, large imports are likely to be faster without Docker, because shared folders are slow there.

**The container** holds the finished page and the packages, but no compiler and no Node. It is 487 MB in size, of which
Arrow and DuckDB are 165. It runs as an ordinary user, with a read-only file system and without any of the rights of
Linux capabilities, and stops within a second. Everything that is kept is in `/data`.

Import, server and analyses ask how much memory and how many processors the container or computer has, and take a share
of it. With a fixed limit of 4 GB, the import of the real day was killed in a container with 1 GB. Now it takes 93 s
there, 65 s with 2 GB and 98 s with 512 MB.

**The packages** have their version in one place each, and a script compares them. The wheel of the server cannot be
built without the page.

The server listens only on your own machine, requires a token created at each start, and checks where requests come
from, because otherwise any website open in the same browser could read your data. The page and the bundled background
map need no internet connection. Only downloads of flights or openAIP data, and a background map of your choice, need
one. If that map cannot be reached, the bundled one takes its place. `--offline` forbids downloads.

## 11. Technology and repository

| Part | Choice |
|---|---|
| Engine | Python 3.11 to 3.14, DuckDB 2.0, PyArrow, Pydantic |
| Server | FastAPI, uvicorn |
| Aeronautical import | lxml, pyproj, shapely; loaded only when they are needed |
| Map | deck.gl 10.0 with luma.gl 10.0, own track layer, MapLibre GL JS 6.23 |
| Page | TypeScript 7, React 19, Vite 8, Arrow JS 21; Vega-Lite for the charts of plugins, loaded with the first chart |
| Tests | pytest, Vitest, Playwright, and the benchmark as a speed check |
| Licence | Apache-2.0. The built page brings a list of the licences of everything in it |

```text
packages/
  visualizair/            Python: adapters, import, levels, queries, plugin interface, style, command line
    .../labels/           label sets: lines, merging, which label counts, import, gold sets
    .../aero/             airspaces and procedures: model, store, download, readers for openAIP, AIXM and GeoJSON
    .../bundled/          density map, arrivals, departures and runways: plugins that use only the public interface
    .../templates/        what `visualizair plugin new` copies
  visualizair-server/     Python: HTTP, workers, saved views, the built page
  visualizair-testdata/   Python, optional: a made-up example day
  visualizair-downloads/  Python, optional: a plugin with sources of recordings, adsb.lol and OpenSky
web/
  tracks/                 the deck.gl track layer, usable on its own
  sdk/                    @visualizair/sdk: state, data access, plugin types
  app/                    the page
  bench/  e2e/            speed of the finished page; tests that use it like a person
docs/                     this text, and the documents for users
docker/                   the image, and a script that uses it like a person
scripts/                  build all packages, check versions and content
.github/workflows/        tests of every pull request and of main; the draft of a release for a tag
```

**The example day** takes the place of the samples of OpenSky that were planned, because they are no longer public. It
is a recording with known truth, 1,742 flights over northern Germany with real airports and runways, holes in the
reception and a few errors. Since it goes through the normal import, it also tests the engine. Of 1,095 landings and
take-offs of airlines, cargo and business jets, 1,083 get the right runway, 11 none, 1 is not found, and none is wrong.
It is easier than reality, so this says that the method has no gross mistakes, not how good it is on real data.

No air traffic control keeps the flights of this day apart, so it is no material for studies of separation. No address,
registration or callsign in it can belong to a real aircraft.

Two rules are checked automatically: `visualizair` never imports the server, so notebooks stay light, and `sdk` never
imports `app`, so plugins do not depend on the page.

## 12. Untested, and what happens if it fails

| Open point | If it goes badly |
|---|---|
| Safari itself, and touch screens. After every change GitHub runs the Python tests on Linux, Windows and macOS, and the page in Chromium on Linux and Windows and in Firefox on Linux. The page also passed in WebKit, the engine of Safari, on macOS on 2026-12-29, but that test is switched off for now because GitHub often has no free Mac for it. These computers have no real graphics card, and nobody has used the program by hand on Windows or macOS. All speed figures are from Chromium on one Linux laptop, in short runs. Firefox reached about the same speed in a few runs | Recommend a browser; use L2 while moving |
| Speed on high-resolution screens, which have up to four times the pixels | The map already draws with fewer pixels while it moves; do the same in playback |
| The real online maps of other providers. Tests use a small style of their own | The bundled map |
| Inferred arrivals and departures in other regions, and at airfields with poor reception. Between small airfields a few kilometres apart, 5 to 8 % of them seem to be at the wrong one | They stay a list of their own; the thresholds stand together at the top of the plugin |
| Charts of plugins that calculate their own columns (`pivot`, `fold`): wrong names there give an empty chart | The page says that there is nothing to draw |
| Whether flights are split correctly. No source gives a true answer to compare with, also not for the cut at a stop on the ground | Thresholds are options; the split rule is stored with the data |
| Labels in the hands of a person on Windows and macOS, where only the automatic tests have run, in Safari, with a touch screen or a screen reader, on real cloud and network drives, after a full disk or a loss of power, and in a team. Merging with Git was tried once, on Linux | Each person works on a copy of the set, and the copies are merged |
| Units in files that were smoothed or resampled, where the 25 ft steps are gone | The import asks |
| Docker Desktop, and folders of the computer in it. The commands ran with Podman on Linux; with Docker itself, GitHub builds the image and starts it, on x86 and arm64 | Recommend `pip` for large imports |
| Exports in Excel, R and QGIS. DuckDB, Arrow and shapely read them in tests, `traffic` was tried by hand | Repair the format; the tables are plain Parquet and CSV |
| Speed with airspaces when the desktop uses the graphics chip too: 22 to 39 fps in such runs, 56 to 61 in quiet ones. In 3D with several countries there is no reliable number | Fewer kinds; draw with fewer pixels |
| Playback speed against the version before step 4: too uneven to compare | Measure again on a quiet computer |
| Runways, compared with the records of an airport | The table names its evidence; use large airports and give the number without runway |
| Limits above sea level against pressure altitude, off by up to 300 m | Say so on the card, as now; or correct them with the pressure that is already calculated for airports |
| The three sources of OpenSky at the real service: sign-in, prices, limits, and how long queries of which size take. They were built from the documentation and only met an imitation of it | Repair the source; exports from the database, `traffic` and `pyopensky` can be imported as before |
| adsb.lol changes the undocumented order or content of its archives | The program says that it finds no half hours; take the whole day |
| openAIP changes its undocumented download address | The official interface with a key of the user |
| Depth order of tracks coloured by altitude in 3D | Switch on depth testing in 3D and measure it |
| A year at once stays below the goal: 22 fps for the whole year of Hamburg at L2, 134 in playback. Pixels are the limit, not points | Look at a density map first |
| AIXM from publishers other than Germany, Spain and the UK, AIXM 5.2, real shapes across the 180th meridian | The import report lists what was not understood |
| Procedures from publishers other than Germany, and the drawn lines against the published charts | The card says what is missing; draw the procedure from the chart |
| Hours of activity of restricted areas are shown, not applied | Filter in a notebook with `airspaces.times` |

## 13. Order of work

Each step ends with something you can use.

| Step | Result | Done when |
|---|---|---|
| 1. Engine | Trajectory adapters for OpenSky and adsb.lol, import, three levels, queries from a notebook | your own archive imports correctly, with checked flight counts |
| 2. Fast 2D map | Server, page, track layer, style file, timeline, filters, flight details, saved views, 2D/3D switch for tracks | **done**: the real day stays at 40 fps or more on the Intel GPU with the page around it; measured 47 to 73 (section 4) |
| 3. Plugins | Python and TypeScript interface, template, density and airport plugins; importing from the page, because it runs in the same kind of process | **done**: both bundled analyses use only the public interface, and a test keeps it so |
| 4. Aeronautical data and filters | Adapters, openAIP by country, AIXM and GeoJSON import, airspace filters, 3D; recurring times, attributes of flights from plugins, runways | **done**: Germany and Austria from openAIP and the German AIXM file display correctly, checked against the raw files; weekday mornings with landings on one runway take four clicks once the runways are calculated, one more for another time zone, and agree with SQL; the 2D map is as fast as before |
| 5. Release | Docker image, export, documentation, test-data package | **done**. The source is on GitHub, without a release so far: an empty container with only Python and Node, and one that only has the image, reached the loaded example day with the commands of the documentation. With Python, the commands also worked on computers of GitHub with Windows and macOS (section 12) |

Procedures (section 8), downloads of recordings and labels (section 3) came after these steps. Labels for parts of a
flight, a list of flights to label next, and proposals by a model are not built. Comparing days, live data (new chunks
appended as they arrive) and maps inside notebooks come later.
