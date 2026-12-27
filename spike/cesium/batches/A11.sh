# Intel, 2M: wide lines as triangles in a glTF Model (1.5 px, as deck.gl PathLayer), and devicePixelRatio 2
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4w --modes 2d,cv --extra "frame=merc" --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4w --modes 3d --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4,c4w --modes 2d --extra "frame=merc" --dpr 2 --timeout 200
env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 3d --dpr 2 --timeout 200
