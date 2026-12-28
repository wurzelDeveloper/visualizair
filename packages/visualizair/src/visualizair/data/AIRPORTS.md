# airports.parquet

72,813 airports, heliports and seaplane bases of the world, from [OurAirports](https://ourairports.com/data/):
<https://davidmegginson.github.io/ourairports-data/airports.csv>, downloaded on 2026-12-27.

OurAirports has released its data to the public domain and gives no warranty that they are correct. Do not use them for
navigation.

Made by `scripts/build_airports.py`: closed airports are left out, elevations are converted to metres. `airport` is the
ICAO code, or the code that OurAirports uses where there is none. 46 codes are given to two airports there; the one that
does not have it as its ICAO code now is called, for example, `SVMY-2`.
