# visualizair-testdata

This package gives you recordings to try [visualizAIR](../../README.md) with. It adds the command
`visualizair testdata`, which `visualizair` itself does not need. [Getting started](../../docs/getting-started.md)
shows how to install all packages, or how to use them with Docker.

## A made-up day

```
visualizair testdata example
visualizair serve example-day
```

The first command makes the folder `example-day` in about 15 seconds, without the internet. It holds a summer day over
northern Germany with about 1,750 flights and 20 MB. There are airlines and overflights, cargo at night, business
jets, flying schools, private flights, gliders, parachutists and rescue helicopters. As in real recordings, there are
holes in the reception and a few wrong positions and altitudes.

Each flight is made on its own, without an air traffic control that keeps all of them apart. Now and then two aircraft
come closer than they ever would, so the day is no material for studies of conflicts or separation.

None of these flights took place, and only the airports and their runways are real. No callsign, address or
registration can belong to a real aircraft: the addresses begin with `d`, in a block that ICAO has given to no
country, the registrations begin with `Q-`, and the airlines have codes of four letters instead of three. The day is
the same every time. Because it is free of rights (CC0 1.0), you can show it, change it and pass it on as you like.

## A real day

```
visualizair testdata adsblol 2023-07-23 --area 5.5,47,15.5,55.5 --out germany
```

This looks up the day in the public releases of [adsb.lol](https://github.com/adsblol), says how large it is,
downloads it and imports the area (west, south, east, north). A day holds the whole world and has 1 to 5 GB, and the
first one is 2023-02-16.

If the download breaks or you stop it with Ctrl+C, the same command continues it. It asks GitHub again first, and
begins anew if the files of the day were replaced there meanwhile. Only one download can use a folder at a time. The
archive waits beside the new dataset, or in the folder that you name with `--download-to`, and is deleted afterwards
unless you add `--keep`, for example to import another area of the same day.

GitHub answers 60 questions per hour without an account, of which a download needs a few.

The data has the licence ODbL 1.0, so you may pass it on if you name the source and keep the licence. visualizAIR
stores both in the dataset and shows them in the page.

## From Python

```python
from visualizair_testdata import adsblol, example

dataset = example("example-day")
dataset = adsblol("2023-07-23", "germany", area=(5.5, 47, 15.5, 55.5))
```

Both functions return the same as `visualizair.open`.

## OpenSky

There is no command for OpenSky, because its public samples are no longer available (looked up on 28 December 2026)
and everything else needs an account of your own.
[Getting started](../../docs/getting-started.md#5-your-own-opensky-files) says how to download with the library
`traffic` and import the files.

## Develop

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests use small invented archives and a server of their own, so they need no internet.
