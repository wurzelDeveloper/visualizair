# Intel, breaking-point search: Primitive at 10M, buffer collection at 40M
env/bin/python run_bench.py --gpu intel --data synth_r10M_all_4s --arms c2b --modes 2d --timeout 400
env/bin/python run_bench.py --gpu intel --data synth_L0_full --arms c3 --modes 3d --timeout 400 --scenarios S1,S2,S3,S5
