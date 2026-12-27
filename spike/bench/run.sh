#!/bin/bash
# Track rendering benchmark: helper commands.
#   ./run.sh server                 start the local server on 127.0.0.1:47613 (foreground)
#   ./run.sh bench [args]           one or more headless Chromium runs, see: ./run.sh bench --help
#   ./run.sh matrix intel|nvidia    the full matrix used for REPORT.md
#   ./run.sh firefox [args]         headless run in the installed Firefox, throw-away profile
#   ./run.sh report                 rebuild results/summary.json and results/tables.md from results/
# Open in your own browser (after ./run.sh server):
#   http://127.0.0.1:47613/?data=synth_r2M_all_20s&host=overlaid            interactive, press Run
#   http://127.0.0.1:47613/?data=synth_r2M_all_20s&host=overlaid&autorun=1  measure straight away
set -eu
cd "$(dirname "$0")"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$(realpath ../browsers)}"
cmd=${1:-help}; shift || true
case "$cmd" in
  server)  exec env/bin/python server.py "$@" ;;
  bench)   exec env/bin/python run_bench.py "$@" ;;
  matrix)  exec ./run_matrix.sh "$@" ;;
  firefox) exec env/bin/python run_firefox.py "$@" ;;
  report)  exec env/bin/python make_tables.py "$@" ;;
  *) sed -n '2,11p' "$0" ;;
esac
