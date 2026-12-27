#!/bin/bash
# Matched, back-to-back runs. Serial on purpose: parallel GPU runs would distort each other.
# usage: matched.sh <gpu> <data> <tag> <arms...>   arms: path track path-il track-il c3 c4 c4w c4w3d rawq rawl
cd "$(dirname "$0")"; export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$PWD/browsers}"
gpu=$1 data=$2 tag=$3; shift 3
T="dur=${DUR:-3}&durS1=${DURS1:-2}"; SC=${SC:-S1,S2,S3,S5}; TO=${TO:-60}
for arm in "$@"; do
  s=$(date +%s)
  case $arm in
    path)     (cd bench; ./run.sh bench --gpu $gpu --data $data --hosts none --scenarios $SC --extra "$T&aa=0" --tag $tag-path --timeout $TO);;
    track)    (cd bench; ./run.sh bench --gpu $gpu --data $data --hosts none --scenarios $SC --extra "$T&aa=0&layer=track" --tag $tag-track --timeout $TO);;
    path-il)  (cd bench; ./run.sh bench --gpu $gpu --data $data --hosts interleaved --scenarios $SC --extra "$T&aa=0" --tag $tag-path --timeout $TO);;
    track-il) (cd bench; ./run.sh bench --gpu $gpu --data $data --hosts interleaved --scenarios $SC --extra "$T&aa=0&layer=track" --tag $tag-track --timeout $TO);;
    c3)       (cd cesium; env/bin/python run_bench.py --gpu $gpu --data $data --arms c3 --modes 3d --scenarios $SC --extra "$T" --tag $tag-cesium --timeout $TO);;
    c4|c4w)   (cd cesium; env/bin/python run_bench.py --gpu $gpu --data $data --arms $arm --modes 2d --scenarios $SC --extra "frame=merc&$T" --tag $tag-cesium --timeout $TO);;
    c4w3d)    (cd cesium; env/bin/python run_bench.py --gpu $gpu --data $data --arms c4w --modes 3d --scenarios $SC --extra "$T" --tag $tag-cesium --timeout $TO);;
    rawq)     (cd rawgpu; env/bin/python run.py --gpu $gpu --data $data --variants quad --hosts none --scenarios $SC --extra "$T&w=1.5" --tag $tag-raw --timeout $TO);;
  esac 2>&1 | grep -v 'console:\|checks:' | cut -c1-230
  echo "## $gpu $data $arm took $(( $(date +%s)-s )) s"
done
