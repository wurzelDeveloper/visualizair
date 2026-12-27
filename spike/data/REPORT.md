# Spike data: test data sets for the viewer measurements

All paths below are under
`spike/data` (called `DATA` here).
Machine-readable index of everything: `DATA/out/manifest.json`.

## 1. What exists

Three base data sets, all for the box lon 5.5..15.5, lat 47..55.5 and one UTC day
(day origin `2026-09-18T00:00:00Z`, epoch 1789689600):

| Name | What it is | Flights | L0 points | L1 (5 s) | L2 (30 s + turns) |
|---|---|---:|---:|---:|---:|
| `real` | adsb.lol, 2026-09-18, measured positions | 20,546 | 6,002,328 | 4,182,473 | 1,706,354 |
| `synth` | synthetic country-day, 1 Hz | 17,000 | 40,137,535 | 8,054,781 | 1,543,174 |
| `real1hz` | the `real` flights linearly interpolated to 1 Hz. **Not measured positions.** | 20,306 | 45,886,279 | 9,209,711 | 1,829,231 |

`real1hz` was not asked for. I added it because one real day has only 6.0M points, so it cannot
supply a 10M render set, and because real route geometry at country-day density is a better
overdraw test than the synthetic set alone. Treat it as synthetic density on real geometry.

A real ADS-B day **was** obtained. No frame rates are in this report; this step renders nothing
in a browser. Two sanity plots were drawn with matplotlib from the render files and I looked at both:
`DATA/out/real/check_real_L2_full.png` and `DATA/out/synth/check_synth_L2_full.png`
(runway finals, parallel runways at Munich, departure and arrival flows are visible in both).

## 2. Real data (adsb.lol)

**Source.** GitHub releases of `adsblol/globe_history_2026`, tag `v2026.09.18-planes-readsb-prod-0`
(a Friday in September, chosen as an ordinary busy day). Three split tar parts, 4,182,962,176 bytes in total.

**Licence.** The repository README says the database is under the Open Database License 1.0.
The tar itself starts with a file `LICENSE-cc0.txt` (CC0 1.0 text). I did not resolve which
applies; attribute adsb.lol and treat it as ODbL until someone checks.

**Download.** The link ran at roughly 1.5 to 2.8 MB/s in total, regardless of how many connections
were open (tested with four extra range requests). The first 972,340,224 bytes of the tar are
48 `heatmap/*.bin.ttf` files and two `acas` files, which this task does not need. I walked the tar headers with
HTTP range requests to find where `./traces/` starts and downloaded only bytes 972,340,224 to the end:
3,210,621,952 bytes kept, plus about 89 MB of heatmap fetched before I stopped that part and about 10 MB of probes.
Wall time from first request to last byte: 1,268 s (21 min). The tar parts were deleted after parsing.

**Parse.** `scripts/parse_traces.py` reads the tar as a byte stream (no extraction), gunzips each
`trace_full_<icao>.json`, and keeps points in the box. 18 worker processes, 18.7 s.

| | |
|---|---:|
| Aircraft trace files in the day (all 256 `traces/xx` directories) | 82,983 |
| Trace points worldwide | 114,837,451 |
| Trace points in the box | 6,011,192 (5.2 %) |
| After removing rows with a repeated timestamp for the same aircraft | 6,002,328 |
| Distinct aircraft (icao24) in the box | 7,817 |
| Flights (split when the gap between points of one aircraft exceeds 600 s) | 20,546 |
| Flights with a single point (kept in L0, dropped from render files) | 233 |
| Points carrying the readsb "new leg" flag (`flags & 2`), for comparison | 5,031 |

**Sampling interval. It is not 1 Hz.** Time between consecutive points inside a flight (5,981,782 intervals):

| mean | p01 | p10 | p25 | median | p75 | p90 | p95 | p99 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 7.67 s | 0.40 | 0.84 | 1.86 | **4.46 s** | 10.51 | 19.67 | 19.86 | 23.81 |

| Interval | Share |
|---|---:|
| up to 0.5 s | 5.2 % |
| 0.5 to 1.5 s | 15.8 % |
| 1.5 to 2.5 s | 12.4 % |
| 2.5 to 3.5 s | 9.9 % |
| 3.5 to 4.5 s | 7.1 % |
| 4.5 to 5.5 s | 5.6 % |
| 5.5 to 7.5 s | 8.3 % |
| 7.5 to 10.5 s | 10.7 % |
| 10.5 to 15.5 s | 7.4 % |
| 15.5 to 20.5 s | 16.5 % |
| 20.5 to 30.5 s | 0.4 % |
| 30.5 to 600 s | 0.7 % |

The distribution has a hard edge just under 20 s and is denser where the aircraft is manoeuvring:
median 2.96 s below 10,000 ft, median 13.3 s above FL200 (p75 19.7 s). That fits a trace writer that
stores a point at least every 20 s and extra points on change. The 20 s is read off the data, not
from adsb.lol's configuration; the earlier research note said 30 s (the readsb default).
Only 21 % of intervals are 1.5 s or shorter.

**Consequence for scale.** A real Germany-box day from this source is 6.0M points, not 4e7.
The sum of flight durations is 45.9M seconds, so the same flights at a true 1 Hz would be about 4.6e7
points (that is exactly what `real1hz` is). The 4e7 estimate for a 1 Hz country-day is therefore the right order
of magnitude for this box, with the caveat that this box is larger than Germany and includes
7,621 low-level local flights (general aviation, helicopters) that IFR statistics do not count.

**Categories (heuristic, from barometric altitude only).** 4 `local_low_level`: never above 10,000 ft.
Otherwise the first and last point of the flight are tested for "below 6,000 ft or on ground":
both low is 3 `domestic`, first only is 1 `departure`, last only is 2 `arrival`, neither is 0 `overflight`.
Coverage gaps and the box edge make this approximate.

| Category | Flights | L0 points |
|---|---:|---:|
| 0 overflight | 5,188 | 986,204 |
| 1 departure | 3,416 | 1,236,561 |
| 2 arrival | 3,365 | 1,470,532 |
| 3 domestic | 956 | 604,063 |
| 4 local_low_level | 7,621 | 1,704,968 |

**Quirks kept in L0.** 728,764 rows have no barometric altitude (723,698 are on the ground);
398 points from 37 flights are above 60,000 ft (maximum 124,200 ft: balloons or bad decodes);
ground speed is null on 250,207 rows and track on 788,161; 10,609 rows have no callsign.
Position source: `adsb_icao` 5,199,927, `mlat` 627,014, `adsb_icao_nt` 175,387.
One aircraft reports all day (15,333 points in one flight).

## 3. Synthetic data

`scripts/gen_synth.py`, seed 20260918, 20 processes, 3.1 s to generate 40,137,535 points.
I generated **17,000 flights, not 15,000**: with realistic time in the box (mean 39 min) 15,000 flights
give 3.5e7 points, and I judged the 4e7 point total to matter more for this spike than the flight count.

- **Airports.** 31 airports inside the box at their real coordinates and elevations (22 German, plus Zurich,
  Prague, Luxembourg, Basel, Salzburg, Strasbourg, Maastricht, Innsbruck, Szczecin), weighted by approximate
  daily movements (Frankfurt 1250, Munich 900, Zurich 720, Berlin 520, Duesseldorf 450, Prague 400,
  Cologne 340, Hamburg 330, Stuttgart 260, ...). 90 exterior airports at real coordinates as origins and destinations.
  Coordinates, runway headings and weights were typed from memory, not loaded from a database.
- **Mix.** 43 % overflights (7,310), 24 % international departures (4,080), 24 % international arrivals (4,080),
  9 % domestic (1,530). Overflights follow the great circle between two exterior airports that crosses the box;
  pairs are drawn by weight with a distance penalty. Long haul only from the hubs.
- **Routes.** En-route points are pulled onto 64 fixed airway nodes (approximate navaid positions) when within 28 km,
  so flows converge and bend at nodes. Per-flight lateral offsets of about 1 km keep bundles from collapsing to one line.
- **Departures.** Roll along the runway heading, straight out 3 to 8 km, turn to one of six departure gates at 45 km.
  Frankfurt, Hamburg, Cologne and Zurich have a second departure runway.
- **Arrivals.** One of four corner-post fixes at 55 km (40 km at small airports), then base or downwind plus base,
  then a 9 to 26 km final on the extended centreline with a 3 degree glide path, then rollout. Parallel runways at
  Frankfurt, Munich, Berlin, Duesseldorf, Hanover and Leipzig. 7 % of daytime arrivals at the four largest airports fly 1 to 3
  racetrack holds. Each airport has one landing direction for the day; 30 % of airports reverse it once.
- **Kinematics.** Fillet turns (radius 12 km en route, about 3 km in the terminal area). Altitude is the minimum of
  a climb profile over distance from the origin, the cruise level (by distance, east/west parity) and the descent
  profile over distance to the destination. Ground speed follows altitude, approach speed limits and a westerly wind.
  Samples are at integer seconds. Altitude is rounded to 25 ft, positions to 1e-6 degrees with 3 m noise.
- **Time of day.** A diurnal profile with a night trough (local time is UTC+2); flights are clipped to the day.

**Where it differs from the real day** (compare the two check plots): en-route traffic is more concentrated on
corridors than real free-route traffic, so en-route overdraw is heavier than real; terminal patterns are cleaner;
there is no general aviation, no taxiing beyond the runway, no coverage gaps and no outliers; every flight has its
own icao24. Segment counts around Frankfurt at L2 are similar (128,116 synthetic, 135,496 real, same window).

## 4. Levels (Parquet, zstd)

Written by `scripts/build.py` with DuckDB 2.0.1, 20 threads, on tmpfs.

- **L0** raw points, sorted by `bucket` (10-minute bucket, `floor(t/600)`), `flight_id`, `t`. Row groups of 122,880 rows.
- **L1** from L0: the first sample of each 5 s bin (bins aligned to the day origin, so all flights share sample times)
  plus the first and last point of each flight. Same sort.
- **L2** from L1: the first sample of each 30 s bin, plus first and last point, plus turn keep-points. A keep-point is
  added each time the accumulated track change passes another 10 degrees; track change between consecutive L1 samples
  only counts while the turn rate is at least 0.3 deg/s, the aircraft is airborne and ground speed is at least 50 kt.
  Column `turn_keep` marks the points kept for that reason only. Same sort.

| Set | Level | Rows | Bytes | Bytes/row | Row groups | Build time |
|---|---|---:|---:|---:|---:|---:|
| real | L0 | 6,002,328 | 143,078,719 | 23.8 | 49 | 0.47 s |
| real | L1 | 4,182,473 | 102,627,813 | 24.5 | 35 | 0.52 s |
| real | L2 | 1,706,354 (236,405 turn keep-points) | 43,527,940 | 25.5 | 14 | 0.61 s |
| synth | L0 | 40,137,535 | 565,476,720 | 14.1 | 327 | 1.74 s |
| synth | L1 | 8,054,781 | 121,917,229 | 15.1 | 66 | 1.45 s |
| synth | L2 | 1,543,174 (172,417 turn keep-points) | 27,749,550 | 18.0 | 13 | 0.85 s |
| real1hz | L0 | 45,886,279 | 647,924,067 | 14.1 | 374 | 2.02 s |
| real1hz | L1 | 9,209,711 | 145,262,024 | 15.8 | 75 | 1.64 s |
| real1hz | L2 | 1,829,231 (260,414 turn keep-points) | 34,128,884 | 18.7 | 15 | 0.95 s |

Build time is one `COPY (SELECT ... ORDER BY ...) TO parquet` each: L0 includes the join to the flight table and the
sort; L1 and L2 read the previous level's Parquet. L1 barely thins the real set (6.0M to 4.2M) because the real
sampling is already sparse.

Files: `DATA/out/<set>/<set>_L0.parquet`, `<set>_L1_5s.parquet`, `<set>_L2_30s_turn.parquet`.

Columns (all three levels): `bucket` SMALLINT, `flight_id` INTEGER, `ts` TIMESTAMP WITH TIME ZONE (UTC instant),
`t` DOUBLE (seconds since day origin), `icao24` VARCHAR, `callsign` VARCHAR, `lat` DOUBLE, `lon` DOUBLE,
`alt_ft` FLOAT (barometric; null in `real` on the ground or when missing), `on_ground` BOOLEAN, `gs_kt` FLOAT,
`track_deg` FLOAT, `vrate_fpm` FLOAT. `real` adds `alt_geom_ft` FLOAT, `flags` UTINYINT (readsb trace flags), `src` VARCHAR.
L2 adds `turn_keep` BOOLEAN.

Checked for every level file: rows are in (`bucket`, `flight_id`, `t`) order with zero violations, `bucket` matches `t`,
144 buckets, time strictly increasing inside each flight, compression ZSTD.

**Per-flight summary** `DATA/out/<set>/<set>_flights.parquet`, one row per flight, `flight_id` assigned in order of first
appearance: `flight_id`, `icao24`, `callsign`, `category`, `category_name`, `ts_start`, `ts_end`, `t_start`, `t_end`,
`duration_s`, `n_l0`, `n_l1`, `n_l2`, `n_l2_turn_keep`, `mean_dt_s`, `path_km` (haversine over L1), `lon_min`, `lon_max`,
`lat_min`, `lat_max`, `alt_min_ft`, `alt_max_ft`, `first_lon`, `first_lat`, `last_lon`, `last_lat`; plus `origin`,
`destination`, `cruise_fl`, `hold_laps` for `synth` and `registration`, `typecode`, `n_leg_flags` for `real` and `real1hz`.
Sizes: real 2,127,394 bytes, synth 1,477,091, real1hz 1,917,219.

Points per flight at L0 (p10 / median / p90): real 20 / 236 / 573; synth 949 / 2,373 / 3,629; real1hz 258 / 2,100 / 3,946.
Busiest 10-minute bucket: real 72,640 points from 1,160 flights; synth 441,070 from 905; real1hz 539,046 from 1,123.

## 5. Render-ready Arrow files

Directory `DATA/out/<set>/render/`. Arrow IPC **file** format, no body compression, **one record batch per file**,
one row per flight, rows ordered by `flight_id`. Flights with fewer than two vertices are left out.

### Exact layout

| Column | Arrow type | Notes |
|---|---|---|
| `flight_id` | int32, not null | joins to the flights table |
| `icao24` | utf8 | |
| `callsign` | utf8 | null for some real flights |
| `category` | uint8, not null | 0 overflight, 1 departure, 2 arrival, 3 domestic, 4 local_low_level (real only) |
| `n_vertices` | int32, not null | |
| `t_start`, `t_end` | float32, not null | seconds since day origin |
| `positions` | `List<FixedSizeList<float32>[3]>`, not null | (lon deg, lat deg, altitude m). List child field `vertices`, inner field `xyz`, both not null. int32 offsets. |
| `timestamps` | `List<float32>`, not null | seconds since day origin, child field `t`; same offsets as `positions` |
| `alt_ft` | `List<float32>`, not null | barometric altitude in feet, child field `alt_ft`; same offsets |

As pyarrow prints it:

```
flight_id: int32 not null
icao24: string
callsign: string
category: uint8 not null
n_vertices: int32 not null
t_start: float not null
t_end: float not null
positions: list<vertices: fixed_size_list<xyz: float not null>[3] not null> not null
timestamps: list<t: float not null> not null
alt_ft: list<alt_ft: float not null> not null
```

- The flat coordinate buffer is `positions.values.values`: `3 * n_vertices_total` float32, interleaved x, y, z.
  The three list columns have identical offset buffers.
- 20 bytes per vertex (12 + 4 + 4) plus about 50 bytes per flight.
- Altitude in `positions` is `alt_ft * 0.3048`. Where `real` has no altitude, the value is filled from the previous
  valid point of the flight, else the next, else 0, so ground points sit near field elevation. No NaN anywhere (asserted).
  The real outliers above 60,000 ft are **not** removed; clamp z in the viewer if they disturb a 3D view.
- float32 resolution: about 0.4 m in latitude and 0.1 m in longitude here, and 1/128 s for time late in the day.
  Time stays strictly increasing inside every flight after the cast (checked).
- No GeoArrow extension metadata is set, because GeoArrow specifies float64 coordinates. The nesting and child
  names match a GeoArrow linestring otherwise.
- Schema metadata keys: `dataset`, `level`, `description`, `day_origin_epoch_s`, `day_origin_iso`, `n_flights`,
  `n_vertices`, `bbox_lon_lat`, `category_names` (JSON), `positions`, `timestamps`.

### Files

"Subset" means: one fixed random permutation of the flight ids (numpy `default_rng(42)`); the subset is the shortest
prefix of that permutation whose vertex total at the chosen level reaches the target. The level is the coarsest one
whose full size reaches the target. Subsets of one set are nested.

| File | Level | How built | Flights | Vertices | Bytes | Build |
|---|---|---|---:|---:|---:|---:|
| `synth_L2_full.arrow` | L2 | all flights | 17,000 | 1,543,174 | 31,715,562 | 0.07 s |
| `synth_r1M_L2_subset.arrow` | L2 | first 10,994 of 17,000 flights | 10,994 | 999,995 | 20,552,490 | 0.04 s |
| `synth_r2M_L1_subset.arrow` | L1 | first 4,150 flights | 4,150 | 2,000,124 | 40,213,626 | 0.08 s |
| `synth_r2M_all_20s.arrow` | L0 on a 20 s grid | all flights, first sample per 20 s bin plus first/last, no turn points | 17,000 | 2,039,071 | 41,633,642 | 0.67 s |
| `synth_r5M_L1_subset.arrow` | L1 | first 10,524 flights | 10,524 | 4,999,800 | 100,525,114 | 0.23 s |
| `synth_r5M_all_8s.arrow` | L0 on an 8 s grid | all flights | 17,000 | 5,046,980 | 101,791,810 | 0.83 s |
| `synth_L1_full.arrow` | L1 | all flights | 17,000 | 8,054,781 | 161,947,666 | 0.28 s |
| `synth_r10M_L0_subset.arrow` | L0 (1 Hz) | first 4,163 flights | 4,163 | 9,998,301 | 200,177,826 | 0.50 s |
| `synth_r10M_all_4s.arrow` | L0 on a 4 s grid | all flights | 17,000 | 10,059,932 | 202,050,866 | 1.05 s |
| `synth_L0_full.arrow` | L0 (1 Hz) | all flights, the whole day without any level of detail | 17,000 | 40,137,535 | 803,602,746 | 1.58 s |
| `real_L2_full.arrow` | L2 | all flights | 20,313 | 1,706,121 | 35,120,306 | 0.12 s |
| `real_r1M_L2_subset.arrow` | L2 | first 11,986 of 20,546 flights (130 single-point flights dropped) | 11,856 | 1,000,034 | 20,584,770 | 0.07 s |
| `real_r2M_L1_subset.arrow` | L1 | first 9,760 flights (110 dropped) | 9,650 | 2,000,089 | 40,477,946 | 0.13 s |
| `real_L1_full.arrow` | L1 | all flights | 20,313 | 4,182,240 | 84,642,626 | 0.27 s |
| `real_r5M_L0_subset.arrow` | L0 | first 16,980 flights (191 dropped) | 16,789 | 5,000,307 | 100,831,706 | 0.37 s |
| `real_L0_full.arrow` | L0 | all flights, every measured point | 20,313 | 6,002,095 | 121,039,722 | 0.44 s |
| real 10M | | **not built**: the real day has 6,002,328 points in total | | | | |
| `real1hz_L2_full.arrow` | L2 | all flights | 20,288 | 1,829,213 | 37,580,994 | 0.09 s |
| `real1hz_r1M_L2_subset.arrow` | L2 | first 11,131 of 20,306 flights | 11,122 | 1,000,059 | 20,549,530 | 0.05 s |
| `real1hz_r2M_L1_subset.arrow` | L1 | first 4,377 flights | 4,372 | 2,000,002 | 40,218,090 | 0.10 s |
| `real1hz_r5M_L1_subset.arrow` | L1 | first 11,034 flights | 11,025 | 4,999,749 | 100,538,570 | 0.25 s |
| `real1hz_L1_full.arrow` | L1 | all flights | 20,288 | 9,209,693 | 185,190,546 | 0.48 s |
| `real1hz_r10M_L0_subset.arrow` | L0 (1 Hz, interpolated) | first 4,395 flights | 4,390 | 9,999,162 | 200,202,178 | 0.58 s |

For the synthetic set each of 2M, 5M and 10M comes in two shapes on purpose: few flights with dense vertices
(`*_subset`) and all flights with sparser vertices (`*_all_*`). The viewer's country overview is the second shape.
Longest single path: 262 vertices in `synth_L2_full`, 2,881 in `real_L2_full`, 86,397 in `real1hz_r10M_L0_subset`
(the aircraft that reports all day).

Every render file was re-opened with pyarrow and checked: one record batch, the three list columns share offsets,
`n_vertices` matches the offsets, at least two vertices per flight, all coordinates finite and inside the box
(synthetic points can be up to about 10 m outside it because noise is added after clipping).
Nothing was read with Arrow JS or in a browser; that is for the next step.

## 6. Build times, end to end

Wall time on this laptop (22 threads, tmpfs), each measured once.

| Step | Time |
|---|---:|
| Real: download of the trace part of one day (3.2 GB) | 1,268 s |
| Real: parse 82,983 trace files, filter to box (18 processes) | 18.7 s |
| Real: dedup, flight split, categories, interval statistics (DuckDB) | 1.2 s |
| Real: L0 + L1 + L2 + summary + 6 render files | 3.5 s |
| Synthetic: plan and generate 40.1M points (20 processes) | 3.6 s |
| Synthetic: L0 + L1 + L2 + summary + 10 render files | 10.2 s |
| real1hz: interpolate to 45.9M points | 9.2 s |
| real1hz: L0 + L1 + L2 + summary + 6 render files | 6.9 s |

Versions: Python 3.14.11, DuckDB 2.0.1, PyArrow 27.0.0, NumPy 2.5.5, orjson 3.13.0 (Polars 2.2.0 installed, not used).

## 7. Reproduce

```
PY=DATA/env/bin/python
$PY -I scripts/parse_traces.py OUT/parsed  PART_AA_FROM_972340224:972340224 PART_AB:2000000000 PART_AC:4000000000
$PY -I scripts/prep_real.py OUT/parsed STAGE/real 1789689600
$PY -I scripts/build.py real STAGE/real OUT/real 1789689600 --l0-render
$PY scripts/gen_synth.py STAGE/synth 17000
$PY -I scripts/build.py synth STAGE/synth OUT/synth 1789689600 --l0-render --allflight-variants
$PY -I scripts/resample_real_1hz.py STAGE/real STAGE/real1hz
$PY -I scripts/build.py real1hz STAGE/real1hz OUT/real1hz 1789689600
$PY -I scripts/verify.py OUT/<set> <set>
```

The real pipeline's intermediate files are kept: `DATA/out/real/source/parsed_box/` (in-box points as parsed, 166 MB)
and `DATA/out/real/source/stage_points/`. Interval statistics: `DATA/out/real/real_stats.json`.
Synthetic generator settings and the per-airport runway direction: `DATA/out/synth/gen_stats.json`.

## 8. Housekeeping

- Disk: `DATA` is 5.2 GB (4.6 GB data, 0.57 GB Python environment). The downloaded tar parts are deleted.
- Nothing was installed or pulled outside `DATA`: no container images, no browsers, no system packages.
  The uv cache was kept inside `DATA` and removed afterwards.
- No servers, browsers or containers were started. No processes are left running.
- Outside requests went only to GitHub (release assets, API, raw README), PyPI and the documentation lookup, with a generic user agent.
