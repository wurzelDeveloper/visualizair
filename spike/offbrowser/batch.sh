#!/bin/bash
# ./batch.sh raster <data[:decimate[:rep]]>...        in-memory datashader matrix
# ./batch.sh native <gpu> <msaa> <sync> <dur> <data[:decimate[:rep]]>...
# ./batch.sh duckdb <set:level>...
# ./batch.sh browser <runs> <data[:decimate]>...
# ./batch.sh pygfx <gpu> <data[:decimate]>...
cd "$(dirname "$0")"
kind=$1; shift
case "$kind" in
  raster)
    for spec in "$@"; do IFS=: read -r data dec rep <<<"$spec"
      env/bin/python raster_bench.py --data "$data" --decimate "${dec:-1}" --rep "${rep:-1}" 2>&1 | grep -v -e RuntimeWarning -e "np.add" -e "astype"
    done ;;
  native)
    gpu=$1; msaa=$2; sync=$3; dur=$4; shift 4
    for spec in "$@"; do IFS=: read -r data dec rep <<<"$spec"
      env/bin/python native_wgpu.py --gpu "$gpu" --msaa "$msaa" --sync "$sync" --dur "$dur" --durS1 "$dur" --data "$data" --decimate "${dec:-1}" --rep "${rep:-1}" 2>&1
    done ;;
  duckdb)
    for spec in "$@"; do IFS=: read -r set level <<<"$spec"
      env/bin/python raster_duckdb.py --set "$set" --level "$level" 2>&1 | grep -v -e RuntimeWarning -e "np.add" -e "astype"
    done ;;
  browser)
    runs=$1; shift
    for spec in "$@"; do IFS=: read -r data dec <<<"$spec"
      env/bin/python run_raster_browser.py --data "$data" --decimate "${dec:-1}" --runs "$runs" 2>&1
    done ;;
  pygfx)
    gpu=$1; shift
    for spec in "$@"; do IFS=: read -r data dec <<<"$spec"
      env/bin/python native_pygfx.py --gpu "$gpu" --data "$data" --decimate "${dec:-1}" --dur 5 --durS1 5 2>&1
    done ;;
esac
