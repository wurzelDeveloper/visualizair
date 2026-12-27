# Intel, breaking-point search at 10M
env/bin/python run_bench.py --gpu intel --data synth_r10M_all_4s --arms c3 --modes 3d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r10M_all_4s --arms c2a --modes 2d --timeout 400
