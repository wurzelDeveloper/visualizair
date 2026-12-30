# Changelog

## 0.1.0, not yet released

The first version.

**Import**

- Tables from OpenSky, also as saved by `traffic` and `pyopensky`, whole days from adsb.lol, and your own tables with a
  short description, all in the page, on the command line and in Python.
- Units are measured and not only believed. Impossible positions are marked, tracks are split into flights, and tracks
  that end at the edge of the data are told apart from landings.

**Page**

- A fast map in 2D and 3D with playback, timeline and search, which works without the internet.
- Filters for time, weekday and hour in any time zone, altitude, area, airspace, runway and all columns.
- Saved views, pictures with legend and source, and a style file.
- The next start goes on with the recording, filters, times and map position of last time, also in another browser, and
  `visualizair serve` without a folder shows the folders of last time. **Start fresh** in the page and `--fresh` in the
  terminal begin anew.

**Analyses**

- Density maps, arrivals and departures per airport, and the runways of landings and take-offs.
- Plugins in Python and TypeScript for analyses, filters, layers, panels and file formats.
- The same in a notebook and on the command line.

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

- As a container, or as three Python packages for Python 3.11 to 3.14 on Linux, Windows and macOS.
- `visualizair testdata` makes an invented example day and downloads real days of adsb.lol.

The [README](README.md#know-before-you-rely-on-it) lists the known limits, and
[section 12 of the architecture](docs/architecture.md#12-untested-and-what-happens-if-it-fails) describes them in detail.
