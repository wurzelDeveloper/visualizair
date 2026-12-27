#!/usr/bin/env bash
# Run several benchmark commands under ONE hold of the shared GPU lock (keep the total under ~8 minutes).
# usage: bundle.sh LOGNAME 'cmd1' 'cmd2' ...   (commands are run from the tangram spike directory)
cd "$(dirname "$0")/.."
LOG=logs/$1.log; shift
w0=$(date +%s)
{
  flock 9
  echo "##### lock acquired after $(( $(date +%s) - w0 )) s at $(date +%H:%M:%S); loadavg $(cut -d' ' -f1-3 /proc/loadavg); nvidia $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader 2>/dev/null)"
  for c in "$@"; do
    echo "=== $c  start $(date +%H:%M:%S)"
    timeout 300 bash -c "$c" 2>&1 | grep -v -E '^\s+(File|\^|~|raise|return|self\.|result|\.\.\.|\)|await|expression)' | cut -c1-3000
    echo "=== exit ${PIPESTATUS[0]} end $(date +%H:%M:%S)"
  done
  echo "##### lock released at $(date +%H:%M:%S) after $(( $(date +%s) - w0 )) s total"
} 9>>../gpu.lock >"$LOG" 2>&1
