#!/bin/bash
# Main measurement matrix for one GPU: 9 data sets x 3 hosts x S1..S5, 1920x1080 at device pixel ratio 1.
# usage: ./run_matrix.sh intel|nvidia     (the server must be running: ./run.sh server)
set -u
cd "$(dirname "$0")"
GPU=${1:-intel}
SYNTH=synth_r1M_L2_subset,synth_L2_full,synth_r2M_all_20s,synth_r5M_all_8s,synth_r10M_all_4s
REAL=real_L2_full,real_r2M_L1_subset,real_L0_full,real1hz_L1_full
env/bin/python run_bench.py --gpu "$GPU" --data "$SYNTH,$REAL" --hosts none,overlaid,interleaved --scenarios S1,S2,S3,S4,S5
