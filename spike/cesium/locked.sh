#!/bin/bash
# Run a command under the shared GPU lock (all timings in REPORT.md were taken this way).
#   ./locked.sh env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d
cd "$(dirname "$0")"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$(realpath ../browsers)}"
t0=$(date +%s)
exec flock ../gpu.lock bash -c 'echo "[lock] waited $(( $(date +%s) - '"$t0"' )) s, start $(date +%H:%M:%S)"; "$@"; rc=$?; echo "[lock] released $(date +%H:%M:%S)"; exit $rc' _ "$@"
