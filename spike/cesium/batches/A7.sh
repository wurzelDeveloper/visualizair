# Intel, Entity API with per-frame positions (CallbackProperty), as a moving-aircraft prototype would do
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1dyn --modes 2d --extra "maxflights=500" --scenarios S1,S5 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1dyn --modes 2d --extra "maxflights=2000" --scenarios S1,S5 --timeout 300
env/bin/python run_bench.py --gpu intel --data synth_L2_full --arms c1dyn --modes 2d --extra "maxflights=8000" --scenarios S1,S5 --timeout 300
