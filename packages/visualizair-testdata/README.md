# visualizair-testdata

This package gives you a recording to try [visualizAIR](../../README.md) with. It adds the command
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

## From Python

```python
from visualizair_testdata import example

dataset = example("example-day")
```

The function returns the same as `visualizair.open`.

## Real days

The download of real days from adsb.lol, which was a part of this package, is now in
[`visualizair-downloads`](../visualizair-downloads/README.md), because it can be used in the page as well.

## Develop

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests need no internet.
