# Intel, c4 pre-projected glTF in 2D: the vertex ladder
env/bin/python run_bench.py --gpu intel --data synth_r1M_L2_subset,synth_L2_full,synth_r5M_all_8s,synth_r10M_all_4s,real_L2_full --arms c4 --modes 2d --extra "frame=merc" --timeout 200
