#!/bin/bash
# Raw WebGL2 / WebGPU track renderer benchmark: helper commands.
#   ./run.sh server                 start the local server on 127.0.0.1:47731 (foreground)
#   ./run.sh bench [args]           one or more headless Chromium runs, see: ./run.sh bench --help
#   ./run.sh batch <name> ...       the batches used for REPORT.md (see batch.sh), each under ../gpu.lock
#   ./run.sh probe                  which flag combinations expose WebGPU, and on which adapter
#   ./run.sh report                 rebuild results/summary.json and results/tables.md from results/
# Open in your own browser (after ./run.sh server):
#   http://127.0.0.1:47731/?data=synth_r2M_all_20s&variant=line              interactive (drag, wheel), press Run
#   http://127.0.0.1:47731/?data=synth_r2M_all_20s&variant=quad&host=map&autorun=1   measure straight away
#   http://127.0.0.1:47731/?data=synth_r2M_all_20s&api=webgpu&variant=quad&autorun=1
set -eu
cd "$(dirname "$0")"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$(realpath ../browsers)}"
cmd=${1:-help}; shift || true
case "$cmd" in
  server)  exec env/bin/python server.py "$@" ;;
  bench)   exec env/bin/python run.py "$@" ;;
  batch)   exec ./batch.sh "$@" ;;
  probe)   exec env/bin/python webgpu_probe.py "$@" ;;
  report)  exec env/bin/python make_tables.py "$@" ;;
  *) sed -n '2,12p' "$0" ;;
esac
