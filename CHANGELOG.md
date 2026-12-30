# Changelog

## 0.1.0, not yet released

The first version.

**Import**

- Tables from OpenSky, also as saved by `traffic` and `pyopensky`, whole days from adsb.lol, and your own tables with a
  short description, all in the page, on the command line and in Python.
- Units are measured and not only believed. Impossible positions are marked, tracks are split into flights, and tracks
  that end at the edge of the data are told apart from landings.
- A stop on the ground of two minutes or more cuts a flight, so whoever lands and departs again with the same callsign
  is two flights (`stop_s`, 0 switches it off). Recordings that exist already get this only with a new import.

**Downloads**, optional, with the package `visualizair-downloads`

- Some hours or a whole day from adsb.lol without a key, and from OpenSky the past days of its historical database, an
  area in the last hour, or the flights at an airport, with your own access. In the page, with `visualizair download`
  and in Python. The sources of OpenSky were only tested against an imitation so far.
- OpenSky's past days around an airport, in an area, as the flights of an airport or for single aircraft, also limited
  by altitude and transponder code. The queries are small enough to spare the database, and one that OpenSky ends leads
  to smaller ones and not to an error.
- `visualizair keys` and the page keep the keys that a source needs in a private file. A sign-in happens in your
  browser.
- A download that was stopped goes on where it was, and every recording says where it is from. Files that you keep can
  be imported again without questions.

**Page**

- A fast map in 2D and 3D with playback, timeline and search, which works without the internet.
- Filters for time, weekday and hour in any time zone, altitude, area, airspace, runway and all columns, also those that
  change during a flight, such as the squawk. Columns with many values can be searched, with `*` for any text.
- Saved views, pictures with legend and source, and a style file.
- The next start goes on with the recording, filters, times and map position of last time, also in another browser, and
  `visualizair serve` without a folder shows the folders of last time. **Start fresh** in the page and `--fresh` in the
  terminal begin anew.

**Labels**

- Label sets with columns of your own, filled in the page, on the command line, in Python or from a table that you have.
  They stay with their flights after a new import.
- Several people can label, check each other without seeing the answers first, and settle differences. Copies of a set
  can be merged without losing anything, also by Git.
- Labels are filters, colours, columns of the list and attributes in analyses. An export makes a gold set for machine
  learning, which says how sure each value is and which flights were left out.

**Analyses**

- Density maps, arrivals and departures per airport, and the runways of landings and take-offs.
- Plugins in Python and TypeScript for analyses, filters, layers, panels, file formats and sources of recordings.
- The same in a notebook and on the command line.
- `labels` and `points` are names of the program now, so a plugin with one of these ids needs another. An analysis that
  reads labels says so with `labels=True`.
- `POST /api/attributes` with the names in the body replaces `POST /api/attributes/{plugin}/{attributes}`. Saved views
  with filters by labels or by a searched text open without these in an older version.

**Airspaces and procedures**

- Airspaces from openAIP by country, from AIXM 5.1 and from GeoJSON, and the flights through an airspace.
- Departures, arrivals and approaches from AIXM 5.1, with their heights in 3D, estimated turns at fly-by points and
  holding patterns.
- **Airspace only** shows airspaces and procedures without any recording.
- VFR reporting points, and your own VFR routes, points and areas from GeoJSON.

**Export**

- What the filters leave, as Parquet, CSV, GeoJSON or for the library `traffic`, with an explanation of every column and
  with source and licence. Parquet and CSV can be imported again.

**To run it**

- As a container, or as four Python packages, two of them optional, for Python 3.11 to 3.14 on Linux, Windows and macOS.
- `visualizair testdata` makes an invented example day.

The [README](README.md#know-before-you-rely-on-it) lists the known limits, and
[section 12 of the architecture](docs/architecture.md#12-untested-and-what-happens-if-it-fails) describes them in detail.
