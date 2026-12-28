# airports.parquet, runways.parquet

72,813 airports, heliports and seaplane bases of the world and the 34,954 directions of their runways, from
[OurAirports](https://ourairports.com/data/): <https://davidmegginson.github.io/ourairports-data/airports.csv>, downloaded on
2026-12-27, and <https://davidmegginson.github.io/ourairports-data/runways.csv>, downloaded on 2026-12-28.

OurAirports has released its data to the public domain and gives no warranty that they are correct. Do not use them for
navigation.

Made by `scripts/build_airports.py`:

- Airports: closed ones are left out, elevations are converted to metres. `airport` is the ICAO code, or the code that
  OurAirports uses where there is none. 46 codes are given to two airports there; the one that does not have it as its ICAO
  code now is called, for example, `SVMY-2`.
- Runways: one row for each direction. The threshold is that for landing, so it lies behind the beginning of the runway where
  it is displaced. The heading is true and calculated from both ends. Runways that are closed or whose ends have no position
  are left out, and so are 40 whose position, length or numbers contradict each other. Many small airfields have none.

Compared on 2026-12-28 with the German aeronautical data of the DFS: all 80 localizers lie within 20 m of the centre line.
