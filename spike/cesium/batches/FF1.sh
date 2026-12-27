# Firefox (installed, headless, throw-away profile, frame-rate limit off), Intel: 2M set
env/bin/python run_firefox.py --gpu intel --uncapped --data synth_r2M_all_20s --arms c4,c4w --modes 2d --extra "frame=merc" --timeout 200
env/bin/python run_firefox.py --gpu intel --uncapped --data synth_r2M_all_20s --arms c4 --modes 3d --timeout 200
env/bin/python run_firefox.py --gpu intel --uncapped --data synth_r10M_all_4s --arms c4 --modes 2d --extra "frame=merc" --timeout 200
