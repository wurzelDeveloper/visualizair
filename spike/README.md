# Rendering spike

These are the benchmarks behind the choice of **deck.gl + MapLibre GL JS with a custom track layer** (2026-12-26). The
code was written to measure and then be thrown away, so it is not product code. The part worth keeping is
[`bench/track-layer.js`](bench/track-layer.js), the prototype layer.

## Run it

```sh
./setup.sh                 # Python env, Chromium, JS libraries, basemap, synthetic day
bench/run.sh server        # leave running
./matched.sh intel synth_r2M_all_20s mytag path track path-il track-il     # in another terminal
```

The arguments are `matched.sh <intel|nvidia> <data> <tag> <arms...>`. Of the arms, `path` is deck.gl's `PathLayer` and
`track` the custom layer, and the ending `-il` draws either of them inside the MapLibre basemap. Results go to
`bench/results/` and screenshots to `bench/shots/`. When the server starts, it prints "manifest not readable", which is
harmless because it then finds the data files by itself.

Useful data sets are `synth_r2M_all_20s`, `synth_r10M_all_4s` and `synth_L0_full` (40M points). To change a run, set
`DUR` and `DURS1` (seconds) and `SC` (scenarios). Run one benchmark at a time, on an idle machine.

The scenarios are:

- S1: full day, static view
- S2: pan and zoom
- S3: 30-minute playback window
- S4: playback plus altitude and category filter
- S5: picking

## Results

All frame rates are in [`results.csv`](results.csv). The table shows the median fps at 1920x1080 on the Intel Arc iGPU,
for the static view / playback:

| | 2M points | 10M points | real Germany day, 6M, with basemap |
|---|---|---|---|
| deck.gl, custom track layer | 95 / 96 | 35 / 36 | 45 / 43 |
| deck.gl `PathLayer` | 51 / 49 | 13 / 13 | 18 / 19 |
| raw WebGL2 | 126 / 138 | - | - |
| Cesium, own shader, 1 px lines | 81 / 89 | 29 / 33 | - |
| Cesium, own shader, 1.5 px lines | 21 / 22 | - | - |

These numbers have limits. The runs were short, used headless Chromium and have not been checked independently. A
desktop Firefox was using part of the Intel GPU, so compare only rows of the same batch (the last CSV column gives the
share of the GPU used by other programs). The frame rates were
not measured in Firefox, on macOS or Windows, or on a high-resolution screen.

### Second prototype: `bench/track-layer-v2.js`

The second prototype draws only the hourly chunks that overlap the time window and keeps colour and visibility per
flight in a small texture. One number (`zScale`) switches it between flat 2D and 3D. Start it while the server is
running:

```sh
./v2.sh intel synth_r2M_all_20s interleaved mytag S1,S3,S7 layer=track2
./v2.sh intel synth_r2M_all_20s interleaved my3d S1,S3 'layer=track2&pitch=55&zscale=10'
```

The length of the chunks is set with `chunk=<seconds>`, where 0 means one chunk. Two scenarios are new: S7 changes the
flight filter on every frame, and S8 checks that picking returns the right flight. The table shows the median fps at
1920x1080 with basemap, in 2 s runs, for the full day / 30-minute playback:

| Data | GPU | fps |
|---|---|---|
| real Germany day, 6.0M | Intel | 46 to 55 / 77 to 100 (first prototype, same batch: 45 to 61 / 50 to 54) |
| real Germany day, 6.0M, 3D (pitch 55, altitude x10) | Intel | 49 / 94 |
| real Germany day, 6.0M | NVIDIA | 138 / 273 |
| synthetic 1 Hz day, all 40.1M points | Intel | 9.5 / 57 |
| same day at 5 s, 8.1M | Intel | 45 / 119 |
| same day at 30 s, 1.5M | Intel | 58 / 92 |

With the flight filter changed on every frame, the layer reached 50 fps on the real day and 47 fps on the 5 s level.
Picking returned 0 wrong flights in 120 tries (2D and 3D) and missed 3 times, always on tracks smaller than a pixel.
Without a basemap, 24 chunks cost about 25 % on the full 2M day.

### Plugin proof: `bench/plugin-proof/`

This folder shows that a separately loaded plugin module can have its own shader and a panel and use the host's deck.gl
and luma.gl through an import map. While the server is running, start it from `bench/` with
`env/bin/python plugin-proof/run.py`.

## Folders

- `bench/` is the deck.gl benchmark, which `setup.sh` prepares completely.
- `cesium/`, `rawgpu/`, `offbrowser/` and `tangram/` are the other candidates. Their scripts are kept for reference, but
  `setup.sh` does not fetch their libraries (CesiumJS 1.148.1; datashader 0.19.1, wgpu 0.33.0, pygfx 0.18.0; tangram
  0.6.0 and Redis).
- `data/` has the scripts for the test data. [`data/REPORT.md`](data/REPORT.md) describes the data and how the real
  adsb.lol day was built, but the real day itself is not included.
