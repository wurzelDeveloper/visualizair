# Intel: the same chunks as a 3D Tiles tileset (2M: one tile, 10M: two tiles); projectTo2D at 10M
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s,synth_r10M_all_4s --arms c4t --modes 3d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4t --modes 2d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r10M_all_4s --arms c4 --modes 2d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r10M_all_4s --arms c4 --modes cv --extra "frame=merc" --timeout 300
