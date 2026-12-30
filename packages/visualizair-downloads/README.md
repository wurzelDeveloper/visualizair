# visualizair-downloads

With this package [visualizAIR](../../README.md) can download recordings for you, in the page and in the terminal. It is
optional: without it the program has no source of traffic, and with it nothing is downloaded either unless you ask for
it.

[Download flights](../../docs/downloads.md) is the page for users. It says which source suits which question, how to get
access, and what the terms are. The page that you are reading is a short reference.

```sh
visualizair download                                          # which sources there are
visualizair download adsblol-hours --help                     # what you can choose there
visualizair download adsblol-hours --set date=2026-12-29 --set start=09:00 --area 5.5,47,15.5,55.5 --out germany-hour
visualizair serve germany-hour
```

With access to OpenSky's historical database, this is a week within 25 NM of Hamburg, up to 10,000 ft:

```sh
visualizair download opensky-history --set airport=EDDH --set date=2025-07-10 --set days=7 --set max_altitude=10000 --out eddh-week
```

| Source | What comes from there | You need | Licence |
|---|---|---|---|
| `adsblol-hours` | 0.5 to 12 hours of [adsb.lol](https://www.adsb.lol), with a position every 10 to 20 seconds; 11 to 29 MB per half hour in 2026; not for counting movements at airports | nothing | ODbL 1.0: you may pass the data on if you name the source and keep the licence |
| `adsblol-day` | a whole day of adsb.lol with every position; 1 to 5 GB | nothing | the same |
| `opensky-history` | up to 31 past days of the [OpenSky Network](https://opensky-network.org) with up to one position per second: around an airport, in an area, the flights of an airport or single aircraft; the area and the time together are limited | access to its historical database (Trino); you sign in in the browser | OpenSky's terms: non-profit research and education only, and the data may not be passed on |
| `opensky-area` | an area of OpenSky, at most 55 minutes back | an API client of your account | the same |
| `opensky-airport` | arrivals and departures of a day of the last month, as simplified tracks | an API client of your account | the same |

**The three sources of OpenSky were only tested against an imitation of the service so far**, which is part of the tests
here.

If a download breaks or you stop it with Ctrl+C, the same command continues it within seven days. The files wait in a
hidden folder beside the new dataset, which therefore needs the same name again, and are deleted after the import,
unless you add `--keep`. Then `visualizair import` can read them once more, with the options of the source from the file
`import-options.json` beside them. The dataset remembers where it is from and what you have chosen, which
`visualizair info` shows.

In Python the same download is one call:

```python
import visualizair as vz

ds = vz.download(
    "adsblol-hours", "germany-hour", date="2026-12-29", start="09:00", area=(5.5, 47, 15.5, 55.5)
)
```

## Develop

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests use small invented recordings and servers of their own, so they need no internet, and no test may ask the real
services. The package is a plugin like any other:
[Write a plugin](../../docs/plugins.md#download-flights-from-another-source) explains how to write a source.

Each source has a module of its own in `src/visualizair_downloads/adsblol` or `opensky`, and is named in `SOURCES` of
that folder. `transport.py` does the requests to files and JSON interfaces. It asks only the hosts that a source names,
continues files that broke off, and takes no key along to another server. OpenSky's database has its own protocol, in
`opensky/trino.py`. How much one query asks for there is decided in `opensky/pace.py`, which knows neither a server nor
a clock, and `tests/invented_trino.py` can make queries slow or end them, so try a change of the pace there and not at
OpenSky. The plugin is loaded at every start of the program, so a module may import what it needs for a download only
inside of `fetch`, which a test checks.
