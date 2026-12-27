#!/usr/bin/env python3
"""O1 end to end: start raster_server.py for one data set, drive raster_page.html in headless Chromium.

  env/bin/python run_raster_browser.py --data synth_L0_full --runs png_p1:1,png_p1:4,jpeg_q85:1,raw_idx:1

Browser launch flags, viewport and device pixel ratio are the shared harness's (spike/bench/run_bench.py):
headless Chromium from the shared Playwright folder, GPU via ANGLE/EGL, frame-rate limit and vsync off.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', os.path.normpath(os.path.join(HERE, '..', 'browsers')))
sys.path.insert(0, HERE)
import common as C  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

GPU = {
    'intel': (['--use-gl=angle', '--use-angle=gl-egl'], {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
    'nvidia': (['--use-gl=angle', '--use-angle=gl-egl'], {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                                                         '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}),
}
COMMON = ['--enable-gpu', '--ignore-gpu-blocklist', '--enable-precise-memory-info', '--disable-background-timer-throttling',
          '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows']
UNCAPPED = ['--disable-frame-rate-limit', '--disable-gpu-vsync']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='synth_L2_full')
    ap.add_argument('--decimate', type=int, default=1)
    ap.add_argument('--gpu', choices=list(GPU), default='intel')
    ap.add_argument('--runs', default='png_p1:1', help='comma list of format:parallel-requests')
    ap.add_argument('--scenarios', default='S1,S2,S3,S4')
    ap.add_argument('--dur', type=float, default=10)
    ap.add_argument('--durS1', type=float, default=5)
    ap.add_argument('--port', type=int, default=47931)
    ap.add_argument('--no-lock', action='store_true')
    a = ap.parse_args()
    name = a.data + (f'_every{a.decimate}' if a.decimate > 1 else '')
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, 'raster_server.py'), '--data', a.data, '--decimate', str(a.decimate), '--port', str(a.port)],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out_all = {}
    lock = None
    try:
        line = srv.stdout.readline()
        if not line.startswith('ready'):
            raise SystemExit('server did not start: ' + line)
        print(line.strip(), flush=True)
        lock, waited = C.acquire_lock(not a.no_lock)
        args_gpu, env_gpu = GPU[a.gpu]
        env = dict(os.environ)
        env.update(env_gpu)
        with sync_playwright() as pw:
            for run in a.runs.split(','):
                fmt, par = run.split(':')
                browser = pw.chromium.launch(channel='chromium', headless=True, args=COMMON + args_gpu + UNCAPPED, env=env)
                try:
                    ctx = browser.new_context(viewport={'width': C.W, 'height': C.H}, device_scale_factor=1)
                    page = ctx.new_page()
                    shots = []
                    shot_dir = os.path.join(HERE, 'shots', 'raster_browser', name)
                    os.makedirs(shot_dir, exist_ok=True)

                    def do_shot(n):
                        p = os.path.join(shot_dir, re.sub(r'[^A-Za-z0-9_.\-]', '_', n) + '.png')
                        page.screenshot(path=p, timeout=60000)
                        shots.append(p)
                        return True

                    page.expose_function('__benchShot', do_shot)
                    c0 = cpu_of(srv.pid)
                    w0 = time.time()
                    page.goto(f'http://127.0.0.1:{a.port}/?autorun=1&fmt={fmt}&par={par}&scenarios={a.scenarios}&dur={a.dur}&durS1={a.durS1}', timeout=60000)
                    deadline = time.time() + 240
                    while time.time() < deadline and not page.evaluate('window.__benchDone === true'):
                        time.sleep(0.25)
                    res = page.evaluate('window.__benchResults')
                    res['runner'] = {'browser': 'Chromium ' + browser.version + ' (Playwright build, new headless mode)', 'gpu': a.gpu, 'chromium_args': COMMON + args_gpu + UNCAPPED,
                                     'screenshots': shots, 'locked': lock is not None, 'lock_wait_s': waited,
                                     'server_cores_busy': round((cpu_of(srv.pid) - c0) / (time.time() - w0), 2), 'server_rss_mb': rss_of(srv.pid)}
                    out_all[run] = res
                    print(f"=== {name} | {fmt} par {par} | {res['env'].get('renderer')} | {res['runner']['browser']} | server cores {res['runner']['server_cores_busy']} rss {res['runner']['server_rss_mb']} MB", flush=True)
                    for k, v in res['scenarios'].items():
                        print(f'  {k}: {json.dumps(v)}', flush=True)
                    if res.get('errors'):
                        print('  errors', res['errors'][:3], flush=True)
                finally:
                    browser.close()
    finally:
        C.release_lock(lock)
        srv.send_signal(signal.SIGTERM)
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
    C.dump(os.path.join(HERE, 'results', 'raster_browser', name + '.json'), out_all)


def cpu_of(pid):
    with open(f'/proc/{pid}/stat') as f:
        s = f.read()
    p = s[s.rindex(')') + 2:].split()
    return (int(p[11]) + int(p[12])) / os.sysconf('SC_CLK_TCK')


def rss_of(pid):
    with open(f'/proc/{pid}/status') as f:
        for line in f:
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) // 1024
    return 0


if __name__ == '__main__':
    main()
