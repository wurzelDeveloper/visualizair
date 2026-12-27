#!/bin/bash
# O1 in-memory matrix. Each data set is its own process and takes the measurement lock itself, after loading.
cd "$(dirname "$0")"
mkdir -p logs
for spec in "$@"; do
  IFS=: read -r data dec rep <<<"$spec"
  env/bin/python raster_bench.py --data "$data" --decimate "${dec:-1}" --rep "${rep:-1}" 2>&1 | grep -v -e RuntimeWarning -e "np.add" -e "astype"
done
