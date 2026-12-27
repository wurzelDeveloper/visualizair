#!/bin/bash
# Fill-versus-vertex experiment for one GPU and one data set: S1 only (country view, full day), the same ground
# area at four canvas sizes, four quad widths, and once with the rasteriser switched off.
#   ./fill.sh intel|nvidia <data set>          (call under the GPU lock: ./batch.sh if2 ...)
cd "$(dirname "$0")"
GPU=$1; DATA=$2
PY=env/bin/python
X="durS1=4"
for size in "480 270" "960 540" "1920 1080" "3840 2160"; do
  set -- $size
  $PY run.py --gpu $GPU --data $DATA --variants line,quad --hosts none --scenarios S1 --width $1 --height $2 --extra "$X" --tag fill-$GPU
done
for w in 1 4 8; do
  $PY run.py --gpu $GPU --data $DATA --variants quad --hosts none --scenarios S1 --extra "$X&w=$w" --tag fill-$GPU
done
$PY run.py --gpu $GPU --data $DATA --variants line,quad --hosts none --scenarios S1 --extra "$X&noraster=1" --tag fill-$GPU
$PY run.py --gpu $GPU --data $DATA --variants line --hosts none --scenarios S1 --extra "$X&sync=0" --tag fill-$GPU
