# Intel, breaking-point search at 5M for the classic and buffer primitives
env/bin/python run_bench.py --gpu intel --data synth_r5M_all_8s --arms c3 --modes 3d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r5M_all_8s --arms c2a --modes 2d --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_r5M_all_8s --arms c2b --modes 2d --timeout 300
