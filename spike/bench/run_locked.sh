#!/bin/bash
# For the measuring agents only: run_bench.py (or any command) under the shared GPU lock.
#   ./run_locked.sh bench --gpu intel --data synth_r2M_all_20s
#   ./run_locked.sh firefox --data synth_r2M_all_20s
cd "$(dirname "$0")"
LOCK=../gpu.lock
t0=$(date +%s)
exec flock "$LOCK" bash -c 'echo "[lock] waited $(( $(date +%s) - '"$t0"' )) s, start $(date +%H:%M:%S)"; ./run.sh "$@"; rc=$?; echo "[lock] released $(date +%H:%M:%S)"; exit $rc' _ "$@"
