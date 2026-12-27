# Intel, 2M, c4 pre-projected 2D: what Cesium's defaults cost (one setting changed per run)
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&oit=1" --tag intel-sens --suffix _oit1 --scenarios S1,S2,S3 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&msaa=4" --tag intel-sens --suffix _msaa4 --scenarios S1,S2,S3 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&logdepth=0" --tag intel-sens --suffix _logdepth0 --scenarios S1,S2,S3 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&globe=0" --tag intel-sens --suffix _globe0 --scenarios S1,S2,S3 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&vcull=0" --tag intel-sens --suffix _vcull0 --scenarios S1,S2,S3,S4 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&oit=1&msaa=4&aa=1" --tag intel-sens --suffix _defaults --scenarios S1,S2,S3 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 2d --extra "frame=merc&pick=0" --tag intel-sens --suffix _pick0 --scenarios S1,S2,S3 --timeout 200
