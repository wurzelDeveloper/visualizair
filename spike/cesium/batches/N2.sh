# NVIDIA: 40M stress and the other arms at 2M
env/bin/python run_bench.py --gpu nvidia --data synth_L0_full --arms c4 --modes 2d --extra "frame=merc" --timeout 400
env/bin/python run_bench.py --gpu nvidia --data synth_r2M_all_20s --arms c2a,c2b --modes 2d --timeout 200
env/bin/python run_bench.py --gpu nvidia --data synth_r2M_all_20s --arms c3 --modes 3d --timeout 200
