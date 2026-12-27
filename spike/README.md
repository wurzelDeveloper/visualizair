# Rendering spike

Benchmarks behind the choice of **deck.gl + MapLibre GL JS with a custom track layer** (2026-12-26).
This is throwaway measurement code, not product code. The part worth keeping is
[`bench/track-layer.js`](bench/track-layer.js), the prototype layer.

## Run it

```sh
./setup.sh                 # Python env, Chromium, JS libraries, basemap, synthetic day
bench/run.sh server        # leave running
./matched.sh intel synth_r2M_all_20s mytag path track path-il track-il     # in another terminal
```

`matched.sh <intel|nvidia> <data> <tag> <arms...>`: `path` is deck.gl's `PathLayer`, `track` the custom layer,
`-il` draws it inside the MapLibre basemap. Results go to `bench/results/`, screenshots to `bench/shots/`.
The server prints "manifest not readable" at start; that is harmless, it then finds the data files by itself.
Useful data sets: `synth_r2M_all_20s`, `synth_r10M_all_4s`, `synth_L0_full` (40M points).
Set `DUR`, `DURS1` (seconds) and `SC` (scenarios) to change a run. Run one benchmark at a time, on an idle machine.

Scenarios: S1 full day, static view. S2 pan and zoom. S3 30-minute playback window. S4 playback plus altitude and
category filter. S5 picking.

## Results

All frame rates are in [`results.csv`](results.csv). Median fps at 1920x1080, Intel Arc iGPU, static view / playback:

| | 2M points | 10M points | real Germany day, 6M, with basemap |
|---|---|---|---|
| deck.gl, custom track layer | 95 / 96 | 35 / 36 | 45 / 43 |
| deck.gl `PathLayer` | 51 / 49 | 13 / 13 | 18 / 19 |
| raw WebGL2 | 126 / 138 | - | - |
| Cesium, own shader, 1 px lines | 81 / 89 | 29 / 33 | - |
| Cesium, own shader, 1.5 px lines | 21 / 22 | - | - |

Limits: short runs; a desktop Firefox was using part of the Intel GPU, so compare only rows of the same batch
(last CSV column = share of the GPU used by other programs); headless Chromium; not independently checked;
not measured in Firefox, on macOS or Windows, or on a high-resolution screen.

### Second prototype: `bench/track-layer-v2.js`

Draws only the hourly chunks that overlap the time window, keeps colour and visibility per flight in a small
texture, and switches between flat 2D and 3D with one number (`zScale`). Run it with the server running:

```sh
./v2.sh intel synth_r2M_all_20s interleaved mytag S1,S3,S7 layer=track2
./v2.sh intel synth_r2M_all_20s interleaved my3d S1,S3 'layer=track2&pitch=55&zscale=10'
```

`chunk=<seconds>` sets the chunk length (0 = one chunk). S7 changes the flight filter on every frame, S8 checks that
picking returns the right flight. Median fps, 1920x1080, with basemap, 2 s runs, full day / 30-minute playback:

| Data | GPU | fps |
|---|---|---|
| real Germany day, 6.0M | Intel | 46 to 55 / 77 to 100 (first prototype, same batch: 45 to 61 / 50 to 54) |
| real Germany day, 6.0M, 3D (pitch 55, altitude x10) | Intel | 49 / 94 |
| real Germany day, 6.0M | NVIDIA | 138 / 273 |
| synthetic 1 Hz day, all 40.1M points | Intel | 9.5 / 57 |
| same day at 5 s, 8.1M | Intel | 45 / 119 |
| same day at 30 s, 1.5M | Intel | 58 / 92 |

Flight filter changed every frame: 50 fps (real day), 47 fps (5 s level). Picking: 0 wrong flights in 120 tries (2D and
3D), 3 misses, all on tracks smaller than a pixel. Without a basemap, 24 chunks cost about 25 % on the full 2M day.

### Plugin proof: `bench/plugin-proof/`

A separately loaded plugin module with its own shader and a panel, using the host's deck.gl and luma.gl through an
import map. With the server running, from `bench/`: `env/bin/python plugin-proof/run.py`.

## Folders

- `bench/` deck.gl. `setup.sh` prepares this one completely.
- `cesium/`, `rawgpu/`, `offbrowser/`, `tangram/` the other candidates. Their scripts are kept for reference; `setup.sh`
  does not fetch their libraries (CesiumJS 1.148.1; datashader 0.19.1, wgpu 0.33.0, pygfx 0.18.0; tangram 0.6.0 and Redis).
- `data/` test data scripts. [`data/REPORT.md`](data/REPORT.md) describes the data and how the real adsb.lol day was built.
  The real day itself is not included.
