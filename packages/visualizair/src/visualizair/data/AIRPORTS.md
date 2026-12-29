# airports.parquet, runways.parquet

These files hold 72,813 airports, heliports and seaplane bases of the world and the 34,954 directions of their runways.
They come from [OurAirports](https://ourairports.com/data/):
<https://davidmegginson.github.io/ourairports-data/airports.csv> was downloaded on 2026-12-27, and
<https://davidmegginson.github.io/ourairports-data/runways.csv> on 2026-12-28.

OurAirports has released its data to the public domain and gives no warranty that they are correct. Do not use them for
navigation.

`scripts/build_airports.py` makes both files:

- Airports that are closed are left out, and elevations are converted to metres. `airport` is the ICAO code, or the code
  that OurAirports uses where there is none. OurAirports gives 46 codes to two airports each, and the one that does not
  have the code as its ICAO code now is called, for example, `SVMY-2`.
- Runways have one row for each direction. The threshold is that for landing, so where it is displaced, it lies behind
  the beginning of the runway. The heading is true and calculated from both ends. Runways that are closed or whose ends
  have no position are left out, and so are 40 whose position, length or numbers contradict each other. Many small
  airfields have no runways in the file.

The runways were compared on 2026-12-28 with the German aeronautical data of the DFS, and all 80 localizers lie within
20 m of the centre line.
