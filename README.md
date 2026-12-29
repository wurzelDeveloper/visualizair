<img src="assets/icon.svg" width="64" height="64" alt="">

# visualizAIR

See and analyse recorded air traffic: a whole country for a day, or one airport for a year. It runs on your own computer
and shows the map in your browser. Nothing is uploaded.

![The page with the example day: northern Germany, 1,742 tracks coloured by altitude, filters on the left and the timeline below](docs/images/page.webp)

- **Fast.** The graphics card draws and filters. A real day over Germany with 6 million positions stays smooth on a laptop.
- **2D and 3D**, playback, and filters for time, weekday, altitude, area, runway and every column of your data.
- **Analyses.** Density maps, arrivals and departures, the runway of each landing. Write your own in Python and SQL.
- **Airspaces** from openAIP, AIXM 5.1 or GeoJSON, with the flights that went through them.
- **Files for everything else.** Export what the filters leave to Python, R, QGIS or Excel, or go on in a notebook.

## Start

You need [Docker](https://docs.docker.com/get-docker/), [Git](https://git-scm.com/downloads) and a current browser: Chrome or Edge 116, Firefox 125,
Safari 17.4, or newer. Open a terminal, on Windows *PowerShell*:

```sh
git clone https://github.com/wurzelDeveloper/visualizair.git
cd visualizair
docker build -f docker/Dockerfile -t visualizair .
docker run --rm -v vz-data:/data visualizair testdata example
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data visualizair
```

`docker build` takes a few minutes, once. The next command makes a small invented day. The last one prints an address that
begins with `http://127.0.0.1:8765/?token=`. Open it in your browser, and you see the picture above.

Without Git, [download the ZIP file](https://github.com/wurzelDeveloper/visualizair/archive/refs/heads/main.zip), unpack it, and go on
from `docker build` in its folder.

**[Getting started](docs/getting-started.md)** explains each step and what to do if one fails. It also shows the way without
Docker, and how to look at your own files.

## What it reads

| Source | Form |
|---|---|
| [OpenSky Network](https://opensky-network.org) | tables of state vectors, from the database or saved by `traffic` or `pyopensky`: CSV, Parquet, Feather |
| [adsb.lol](https://www.adsb.lol) | the archives of whole days, as they are. A command downloads one for you |
| Your own tables | one row per position. A short text file says what the columns mean, if it is not clear |
| Anything else | with a small [reader in Python](packages/visualizair/README.md#write-a-reader-for-anything-else) |

It only reads recordings. Live traffic is not supported.

## Know before you rely on it

This is version 0.1.0.

- **Made and tested on Linux**, with Docker and Podman, in Chromium and less often in Firefox. On Windows without Docker, most of the
  automatic tests pass, but about 40 of 2,500 still fail. Nobody has tried macOS, Safari and Docker Desktop yet.
- **A whole year at once moves slowly**, about 20 pictures per second. Look at a month or some weekdays, or
  [at the density map first](docs/getting-started.md#what-to-know-with-a-lot-of-data).
- **Movements are observed, not official.** An arrival that ends in a hole of the reception is only inferred, and
  counted separately. Some landings and take-offs have no clear runway: on a real day over Germany about one in four.
- **Altitudes are pressure altitudes**, as aircraft send them. They are compared with airspace limits without a correction.
- **Not for navigation.**

[The guide](docs/guide.md#how-far-to-trust-the-numbers) says more about how far to trust the numbers.

## Licences

The program is under [Apache-2.0](LICENSE). **The data is not**, and every source has its own terms. visualizAIR stores them with each
recording and writes them into pictures and exports.

| Data | Terms |
|---|---|
| OpenSky Network | [terms of use](https://opensky-network.org/about/terms-of-use): non-profit research and education. Do not pass the data on |
| adsb.lol | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/): you may pass it on if you name the source and keep the licence |
| openAIP | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/): name the source, no commercial use. Not part of the program; you download it |
| The example day | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/): do what you like. None of its flights took place |
| Background map, airports, runways | [Natural Earth](https://www.naturalearthdata.com) and [OurAirports](https://ourairports.com), public domain, part of the program |

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | from nothing to the example day, then your own files |
| [Guide to the page](docs/guide.md) | filters, playback, 3D, analyses, pictures, export |
| [Docker](docs/docker.md) | folders, ports, safety, Podman, Compose |
| [Airspaces](docs/airspaces.md) | where they come from and what their heights mean |
| [Write a plugin](docs/plugins.md) | your own analyses, filters, layers and file formats |
| [The engine](packages/visualizair/README.md) | in notebooks and on the command line: import, SQL, options |
| [The server](packages/visualizair-server/README.md) | options, safety, HTTP interface |
| [Style file](packages/visualizair/src/visualizair/style/README.md) | colours of tracks, airspaces and page |
| [Architecture](docs/architecture.md) | how it is built and why, with measurements |
| [Contributing](CONTRIBUTING.md), [changes](CHANGELOG.md) | how to work on it, and what is new |

Created in [T3 Code](https://t3.codes).
