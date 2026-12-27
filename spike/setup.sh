#!/bin/bash
# Set up the deck.gl benchmark: Python env, browser, JS libraries, basemap, synthetic test day.
# Needs: uv, curl, about 5 GB of disk. Safe to run again; finished parts are skipped.
set -euo pipefail
cd "$(dirname "$0")"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$PWD/browsers}"
get() { [ -s "$1" ] || { mkdir -p "$(dirname "$1")"; curl -sSfL --retry 3 -o "$1.part" "$2"; mv "$1.part" "$1"; }; }

if [ ! -x env/bin/python ]; then uv venv -q -p 3.14 env; fi
uv pip install -q -p env/bin/python playwright==1.66.1 numpy==2.5.5 pyarrow==27.0.0 duckdb==2.0.1 polars==2.2.0 orjson==3.13.0
for d in bench cesium rawgpu data; do ln -sfn ../env $d/env; done
echo "Downloading Chromium, map data and libraries. This can take several minutes on a slow connection."
env/bin/python -m playwright install chromium &

V=bench/vendor M=bench/vendor/maplibre-gl-6.23.1
get $V/deck.gl-9.4.3.min.js https://unpkg.com/deck.gl@9.4.3/dist.min.js &
get $V/apache-arrow-21.2.0.es2015.min.js https://unpkg.com/apache-arrow@21.2.0/Arrow.es2015.min.js &
for f in maplibre-gl.css maplibre-gl.mjs maplibre-gl-worker.mjs; do get $M/$f https://unpkg.com/maplibre-gl@6.23.1/dist/$f & done
mkdir -p $M; touch $M/maplibre-gl-shared.mjs   # empty file in the published package too

for r in 0-255 256-511 512-767; do
  get "bench/basemap/glyphs/Noto Sans Regular/$r.pbf" "https://demotiles.maplibre.org/font/Noto%20Sans%20Regular/$r.pbf" & done
NE=https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson
for n in 50m_admin_0_countries 10m_admin_0_boundary_lines_land 10m_admin_1_states_provinces_lines 10m_rivers_lake_centerlines \
         10m_lakes 10m_roads 10m_populated_places_simple 10m_urban_areas; do
  get bench/basemap/dl/ne_$n.geojson $NE/ne_$n.geojson & done

if [ ! -d data/out/synth/render ]; then
  env/bin/python data/scripts/gen_synth.py data/stage/synth 17000
  env/bin/python -I data/scripts/build.py synth data/stage/synth data/out/synth 1789689600 --l0-render --allflight-variants
fi
fail=0; for j in $(jobs -p); do wait "$j" || fail=1; done
[ $fail = 0 ] || { echo "a download failed, run setup.sh again" >&2; exit 1; }
[ -s bench/basemap/urban.geojson ] || env/bin/python -I bench/build_basemap.py bench/basemap/dl bench/basemap
echo "Ready. Next: bench/run.sh server   (then, in another terminal) ./matched.sh intel synth_r2M_all_20s mytag path track"
