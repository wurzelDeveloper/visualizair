# NVIDIA: c4 at 2M (all modes), then the ladder top in 2D
env/bin/python run_bench.py --gpu nvidia --data synth_r2M_all_20s --arms c4 --modes 3d --timeout 200
env/bin/python run_bench.py --gpu nvidia --data synth_r2M_all_20s,synth_r10M_all_4s --arms c4 --modes 2d,cv --extra "frame=merc" --timeout 200
env/bin/python run_bench.py --gpu nvidia --data synth_r10M_all_4s --arms c4 --modes 3d --timeout 200
