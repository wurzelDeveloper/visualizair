# Intel, Entity API: where it breaks (first n flights of the L2 day; S1 and S5 only, plus S3 for the show-flag cost)
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1 --modes 2d --extra "maxflights=2000" --scenarios S1,S2,S5 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1 --modes 2d --extra "maxflights=8000" --scenarios S1,S2,S5 --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1 --modes 2d,3d --scenarios S1,S2,S3,S5 --timeout 400
