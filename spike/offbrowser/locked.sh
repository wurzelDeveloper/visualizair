#!/bin/bash
# Run one batch of measurements under the machine-wide measurement lock:  ./locked.sh <label> <command...>
# The lock is taken once for the whole batch (children see SPIKE_LOCK_HELD=1 and do not take it again).
cd "$(dirname "$0")"
mkdir -p logs
label=$1; shift
t0=$(date +%s)
exec 9<../gpu.lock
flock 9
t1=$(date +%s)
echo "[lock] $label: waited $((t1 - t0)) s, start $(date +%H:%M:%S)"
SPIKE_LOCK_HELD=1 SPIKE_LOCK_WAIT_S=$((t1 - t0)) "$@"
rc=$?
echo "[lock] $label: held $(( $(date +%s) - t1 )) s, released $(date +%H:%M:%S)"
exit $rc
