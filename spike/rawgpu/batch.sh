#!/bin/bash
# Measurement batches. One batch = a few run.py invocations held together under the shared GPU lock
# (each batch is sized to stay under about 8 minutes).
#   ./batch.sh <name> [<name> ...]      runs the named batches one after the other, each separately locked
# Logs: logs/batch-<name>.log. The local server must be running (./run.sh server).
cd "$(dirname "$0")"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$(realpath ../browsers)}"
LOCK=../gpu.lock
PY=env/bin/python
S2M=synth_r2M_all_20s
S10M=synth_r10M_all_4s
BIG="--timeout 400"
inner() {
  case "$1" in
    # ---- Intel, WebGL2, standalone: 1M, full L2 day, 2M (the pass line)
    i-small) $PY run.py --gpu intel --data synth_r1M_L2_subset,synth_L2_full,$S2M --variants line,quad --hosts none ;;
    # ---- Intel, WebGL2, standalone: 5M, 10M, then 20M (1 Hz day, every 2nd vertex) and 40M (the whole 1 Hz day)
    i-big) $PY run.py --gpu intel --data synth_r5M_all_8s,$S10M --variants line,quad --hosts none
           $PY run.py --gpu intel --data synth_L0_full --variants line,quad --hosts none --extra "stride=2&dur=6" $BIG
           $PY run.py --gpu intel --data synth_L0_full --variants line,quad --hosts none --extra "dur=6" $BIG ;;
    # ---- Intel: fill versus vertex (canvas size, quad width, rasteriser off) on 2M and 10M; range culling
    i-fill) ./fill.sh intel $S2M; ./fill.sh intel $S10M ;;
    i-cull) $PY run.py --gpu intel --data $S2M,$S10M --variants line,quad --hosts none --scenarios S3,S4 --extra "cull=1"
            $PY run.py --gpu intel --data synth_L0_full --variants line,quad --hosts none --scenarios S3,S4 --extra "cull=1&dur=6" $BIG ;;
    # ---- Intel: MapLibre custom layer; device pixel ratio 2 on the 2M set
    i-map) $PY run.py --gpu intel --data $S2M,$S10M --variants line,quad --hosts map
           $PY run.py --gpu intel --data synth_L0_full --variants line --hosts map --extra "dur=6" $BIG
           $PY run.py --gpu intel --dpr 2 --data $S2M --variants line,quad --hosts none,map ;;
    i-map-small) $PY run.py --gpu intel --data synth_r1M_L2_subset,synth_L2_full,synth_r5M_all_8s --variants line,quad --hosts map ;;
    # ---- Intel: breaking point, shifted copies of the 40M day
    i-break) $PY run.py --gpu intel --data synth_L0_full --variants line,quad --hosts none --scenarios S1,S3,S5 --extra "rep=2&dur=6&durS1=4" --timeout 440
             $PY run.py --gpu intel --data synth_L0_full --variants quad,line --hosts none --scenarios S1,S3,S5 --extra "rep=3&dur=6&durS1=4" --timeout 440 ;;
    i-break2) $PY run.py --gpu intel --data synth_L0_full --variants quad,line --hosts none --scenarios S1,S3 --extra "rep=4&dur=6&durS1=4" --timeout 440
              $PY run.py --gpu intel --data synth_L0_full --variants quad --hosts none --scenarios S1,S3 --extra "rep=6&dur=6&durS1=4" --timeout 440 ;;
    # ---- Intel: real data sets
    i-real) $PY run.py --gpu intel --data real_L2_full,real_r2M_L1_subset,real_L0_full,real1hz_L1_full --variants line,quad --hosts none ;;
    # ---- Intel: like for like with the deck.gl benchmark's defaults (MSAA 4x, 1.5 px), instanced native lines, discard filter
    i-like) $PY run.py --gpu intel --data $S2M,$S10M --variants quad --hosts none --extra "aa=1&w=1.5"
            $PY run.py --gpu intel --data $S2M --variants line --hosts none --extra "aa=1"
            $PY run.py --gpu intel --data $S2M,$S10M --variants linei --hosts none
            $PY run.py --gpu intel --data $S2M --variants line --hosts none --extra "fmode=discard" --scenarios S1,S3,S4 ;;
    # ---- NVIDIA, WebGL2
    n-main) $PY run.py --gpu nvidia --data $S2M,$S10M --variants line,quad --hosts none
            $PY run.py --gpu nvidia --data synth_L0_full --variants line,quad --hosts none --extra "dur=6" $BIG
            $PY run.py --gpu nvidia --data synth_L0_full --variants line,quad --hosts none --scenarios S1,S3,S5 --extra "rep=2&dur=6&durS1=4" --timeout 440 ;;
    n-more) $PY run.py --gpu nvidia --data synth_r1M_L2_subset,synth_L2_full,synth_r5M_all_8s --variants line,quad --hosts none
            $PY run.py --gpu nvidia --data synth_L0_full --variants line,quad --hosts none --extra "stride=2&dur=6" $BIG
            $PY run.py --gpu nvidia --data $S2M,$S10M --variants line,quad --hosts none --scenarios S3,S4 --extra "cull=1" ;;
    n-map) $PY run.py --gpu nvidia --data $S2M,$S10M --variants line,quad --hosts map
           $PY run.py --gpu nvidia --data synth_L0_full --variants line --hosts map --extra "dur=6" $BIG
           $PY run.py --gpu nvidia --dpr 2 --data $S2M --variants line,quad --hosts none,map ;;
    n-fill) ./fill.sh nvidia $S10M
            $PY run.py --gpu nvidia --data synth_L0_full --variants line,quad --hosts none --scenarios S3,S4 --extra "cull=1&dur=6" $BIG
            $PY run.py --gpu nvidia --data $S2M --variants quad --hosts none --extra "aa=1&w=1.5" ;;
    n-break) $PY run.py --gpu nvidia --data synth_L0_full --variants quad,line --hosts none --scenarios S1,S3,S5 --extra "rep=3&dur=6&durS1=4" --timeout 440
             $PY run.py --gpu nvidia --data synth_L0_full --variants quad,line --hosts none --scenarios S1,S3 --extra "rep=4&dur=6&durS1=4" --timeout 440 ;;
    n-real) $PY run.py --gpu nvidia --data real_L2_full,real_r2M_L1_subset,real_L0_full,real1hz_L1_full --variants line,quad --hosts none ;;
    # ---- WebGPU on the Intel adapter: raw renderer, then deck.gl 10.0.0 PathLayer (WebGPU, and WebGL2 in the same page)
    w-intel) $PY run.py --gpu intel --api webgpu --data $S2M,$S10M --variants line,quad --hosts none
             $PY run.py --gpu intel --api webgpu --data synth_L0_full --variants line,quad --hosts none --extra "dur=6" $BIG
             $PY run.py --page deck10.html --gpu intel --api webgpu --data $S2M,$S10M --variants pathlayer --hosts none --scenarios S1,S2,S3,S4 --tag deck10-intel
             $PY run.py --page deck10.html --gpu intel --api webgl2 --data $S2M --variants pathlayer --hosts none --scenarios S1,S2,S3,S4 --tag deck10-intel ;;
    w-intel2) $PY run.py --gpu intel --api webgpu --data synth_r1M_L2_subset,synth_L2_full,synth_r5M_all_8s --variants line,quad --hosts none
              $PY run.py --gpu intel --api webgpu --data $S2M,$S10M --variants line,quad --hosts none --extra "target=offscreen" ;;
    # ---- WebGPU on the NVIDIA adapter: offscreen target only (its canvas cannot be presented here)
    w-nvidia) $PY run.py --gpu nvidia --api webgpu --data $S2M,$S10M --variants line,quad --hosts none --extra "target=offscreen"
              $PY run.py --gpu nvidia --api webgpu --data synth_L0_full --variants line,quad --hosts none --extra "target=offscreen&dur=6" $BIG
              $PY run.py --gpu nvidia --api webgpu --data synth_L0_full --variants line,quad --hosts none --scenarios S1,S3 --extra "target=offscreen&rep=2&dur=6&durS1=4" --timeout 440 ;;
    # ---- installed Firefox, headless, throw-away profile, Intel, frame-rate limit off
    f-intel) $PY run_firefox.py --gpu intel --uncapped --data $S2M,$S10M --variants line,quad --hosts none
             $PY run_firefox.py --gpu intel --uncapped --data $S2M --variants quad --hosts map ;;
    *) echo "unknown batch $1"; return 1 ;;
  esac
}
if [ "$1" = "--inner" ]; then inner "$2"; exit; fi
for b in "$@"; do
  echo "##### batch $b queued $(date +%T)" | tee -a logs/batch-$b.log
  flock $LOCK bash -c "echo \"##### batch $b start \$(date +%T)\"; ./batch.sh --inner $b; echo \"##### batch $b end \$(date +%T)\"" 2>&1 | tee -a logs/batch-$b.log
done
