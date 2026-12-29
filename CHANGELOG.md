# Changelog

## 0.1.0, not yet released

The first version.

**Import**

- Tables from OpenSky, also as saved by `traffic` and `pyopensky`, whole days from adsb.lol, and your own tables with a short
  description. In the page, the command line and Python.
- Units are measured and not only believed. Impossible positions are marked, tracks split into flights, and tracks that end at the
  edge of the data are told apart from landings.

**Page**

- Fast map in 2D and 3D with playback, timeline and search. Works without the internet.
- Filters for time, weekday and hour in any time zone, altitude, area, airspace, runway and all columns.
- Saved views, pictures with legend and source, a style file.

**Analyses**

- Density maps, arrivals and departures per airport, runways of landings and take-offs.
- Plugins in Python and TypeScript: analyses, filters, layers, panels, file formats.
- The same in a notebook and on the command line.

**Airspaces**

- openAIP by country, AIXM 5.1 and GeoJSON, and the flights through an airspace.

**Export**

- What the filters leave, as Parquet, CSV, GeoJSON or for the library `traffic`, with an explanation of every column and with
  source and licence. Parquet and CSV can be imported again.

**To run it**

- As a container, or as three Python packages for Python 3.11 to 3.14 on Linux, Windows and macOS.
- `visualizair testdata` makes an invented example day and downloads real days of adsb.lol.

Known limits are in the [README](README.md#know-before-you-rely-on-it), and with details in
[section 12 of the architecture](docs/architecture.md#12-untested-and-what-happens-if-it-fails).
