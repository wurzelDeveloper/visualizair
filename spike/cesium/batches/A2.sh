# Intel, 2M set: the other arms in 2D (and c3 in 3D, its only mode)
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c2a,c2b,c2c --modes 2d --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c3,c2a --modes 3d --timeout 200
