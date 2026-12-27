# Intel, no-LOD stress: the whole 1 Hz synthetic day (40.1M vertices) as glTF
env/bin/python run_bench.py --gpu intel --data synth_L0_full --arms c4 --modes 2d --extra "frame=merc" --timeout 400
env/bin/python run_bench.py --gpu intel --data synth_L0_full --arms c4 --modes 3d --timeout 400
