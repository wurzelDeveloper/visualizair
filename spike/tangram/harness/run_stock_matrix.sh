#!/usr/bin/env bash
# One locked run per data set (each well under 8 minutes). usage: run_stock_matrix.sh GPU DPR SET...
cd "$(dirname "$0")/.."
LOCK=../gpu.lock; GPU=$1; DPR=$2; shift 2
for s in "$@"; do
  w0=$(date +%s)
  flock $LOCK bash -c "echo \"=== $s $GPU dpr$DPR lock waited \$(( \$(date +%s) - $w0 )) s, start \$(date +%H:%M:%S), loadavg \$(cut -d' ' -f1-3 /proc/loadavg)\"; timeout 470 env/bin/python harness/bench_stock.py $s --gpu $GPU --dpr $DPR --timeout 240; echo \"=== $s exit \$? end \$(date +%H:%M:%S)\"" 2>&1 | grep -v -E '^\s+(File|\^|~|raise|return|self\.|result|\.\.\.|\)|await|expression)' | cut -c1-2500
done
