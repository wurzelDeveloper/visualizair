<img src="assets/icon.svg" width="64" height="64" alt="">

# visualizAIR

visualizAIR lets you see and analyse recorded air traffic, from a whole country for a day to one airport for a year. It
runs on your own computer and shows the map in your browser, and nothing is uploaded.

![The page with the example day: northern Germany, 1,742 tracks coloured by altitude, filters on the left and the timeline below](docs/images/page.webp)

- **The map is fast**, because the graphics card draws and filters. A real day over Germany with 6 million positions
  stays smooth on a laptop.
- You can look at the traffic in **2D and 3D**, play it back, and filter it by time, weekday, altitude, area, runway and
  every column of your data.
- **Analyses** give you density maps, arrivals and departures, and the runway of each landing, and you can write your
  own in Python and SQL.
- You can **label flights** in columns of your own, such as VFR or IFR, let others check the labels, and export [data
  sets for machine learning](docs/labels.md).
- **Airspaces** are read from openAIP, AIXM 5.1 or GeoJSON, and you can see which flights went through them, or
  look at the airspaces alone, without any recording.
- **Departures, arrivals and approaches** are read from AIXM 5.1 and drawn in 2D and 3D. VFR routes and reporting points
  that you have drawn from a chart come in as GeoJSON.
- If you have no recordings, you can **download flights** from adsb.lol without any key, or from OpenSky with your own
  access, such as [some days around an airport](docs/downloads.md#days-around-an-airport). Nothing is downloaded unless
  you start it.
- The next start **goes on where you stopped**, with the recording, the filters and the place on the map of last time.
- For everything else, you can **export** what the filters leave to Python, R, QGIS or Excel, or go on in a notebook.

## Start

You need [Docker](https://docs.docker.com/get-docker/), [Git](https://git-scm.com/downloads) and a current browser:
Chrome or Edge 116, Firefox 125, Safari 17.4, or newer. Open a terminal, which on Windows is *PowerShell*, and enter
these commands:

```sh
git clone https://github.com/wurzelDeveloper/visualizair.git
cd visualizair
docker build -f docker/Dockerfile -t visualizair .
docker run --rm -v vz-data:/data visualizair testdata example
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data visualizair
```

`docker build` takes a few minutes, but only once. The next command makes a small invented day, and the last one prints
an address that begins with `http://127.0.0.1:8765/?token=`. Open it in your browser, and you see the picture above.

If you do not have Git,
[download the ZIP file](https://github.com/wurzelDeveloper/visualizair/archive/refs/heads/main.zip), unpack it, and go on
from `docker build` in its folder.

**[Getting started](docs/getting-started.md)** explains each step and what to do if one fails. It also shows how to work
without Docker, and how to look at your own files.

## What it reads

| Source | Form |
|---|---|
| [OpenSky Network](https://opensky-network.org) | tables of state vectors, from the database or saved by `traffic` or `pyopensky`, as CSV, Parquet or Feather; or [downloaded for you](docs/downloads.md) with your own access |
| [adsb.lol](https://www.adsb.lol) | the archives of whole days, as they are; or some hours or a day [downloaded for you](docs/downloads.md), without a key |
| Your own tables | one row per position, with a short text file that says what the columns mean if it is not clear |
| Anything else | with a small [reader in Python](packages/visualizair/README.md#write-a-reader-for-anything-else) |

visualizAIR only reads recordings, so live traffic is not supported.

## Know before you rely on it

This is version 0.1.0, and it has limits that you should know:

- **It is made on Linux, and used by hand only there.** Automatic tests cover the program on Windows and macOS after
  every change, and the page on Windows. On macOS the page was last tested on 29 December 2026, in WebKit, the engine
  of Safari. Nobody has tried Safari itself or Docker Desktop yet, so please
  [tell us](https://github.com/wurzelDeveloper/visualizair/issues) if something does not work there.
- **A whole year at once moves slowly**, at about 20 pictures per second, so look at a month or some weekdays, or
  [at the density map first](docs/getting-started.md#what-to-know-with-a-lot-of-data).
- **Movements are observed, not official.** An arrival that ends in a hole of the reception is only inferred, and is
  counted separately. Some landings and take-offs have no clear runway, on a real day over Germany about one in four.
- **Altitudes are pressure altitudes**, as aircraft send them, and they are compared with airspace limits without a
  correction.
- **Labelling is new.** It was tried with invented labels, on Linux and in Chromium, but not yet by a team ([what else
  is open](docs/labels.md#limits)).
- **Downloads from OpenSky are new.** They were only tested against an imitation of the service, not against OpenSky
  itself.
- visualizAIR is **not for navigation**.

[The guide](docs/guide.md#how-far-to-trust-the-numbers) says more about how far to trust the numbers.

## Licences

The program is under [Apache-2.0](LICENSE), but **the data is not**: every source has its own terms. visualizAIR stores
them with each recording and writes them into pictures and exports.

| Data | Terms |
|---|---|
| OpenSky Network | [terms of use](https://opensky-network.org/about/terms-of-use): non-profit research and education. Do not pass the data on |
| adsb.lol | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/): you may pass it on if you name the source and keep the licence |
| openAIP | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/): name the source, no commercial use. It is not part of the program; you download it |
| The example day | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/): do what you like with it. None of its flights took place |
| Background map, airports, runways | [Natural Earth](https://www.naturalearthdata.com) and [OurAirports](https://ourairports.com), public domain, part of the program |

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | from nothing to the example day, then your own files |
| [Guide to the page](docs/guide.md) | filters, playback, 3D, analyses, pictures, export |
| [Label flights](docs/labels.md) | your own columns, checking each other, gold sets for machine learning, a labelling project step by step |
| [How labels are stored](docs/label-files.md) | every file and field of a label set and a gold set, reading them without the program, backups, messages |
| [Download flights](docs/downloads.md) | from adsb.lol and OpenSky: which source for what, keys, terms |
| [Docker](docs/docker.md) | folders, ports, safety, Podman, Compose |
| [Airspaces and procedures](docs/airspaces.md) | where they come from, what their heights mean, and how to draw your own |
| [Write a plugin](docs/plugins.md) | your own analyses, filters, layers, file formats and sources of flights |
| [The engine](packages/visualizair/README.md) | in notebooks and on the command line: import, SQL, options |
| [The server](packages/visualizair-server/README.md) | options, safety, HTTP interface |
| [Style file](packages/visualizair/src/visualizair/style/README.md) | colours of tracks, airspaces and page |
| [Architecture](docs/architecture.md) | how it is built and why, with measurements |
| [Contributing](CONTRIBUTING.md), [changes](CHANGELOG.md) | how to work on it, and what is new |

Created in [T3 Code](https://t3.codes).
