#!/usr/bin/env python3
"""Drive the CesiumJS benchmark page in headless Chromium (Playwright) on a chosen GPU.
Copied from ../bench/run_bench.py: same browser flags, GPU selection, viewport and memory sampler;
only the URL parameters (arm, mode instead of host) and file names differ.

  env/bin/python run_bench.py --gpu intel --data synth_r2M_all_20s --arms c4 --modes 3d,2d,cv

One fresh browser per (data set, arm, mode) so a crash or a lost context cannot leak into the next run.
Results: results/<tag>/<data>__<arm>-<mode>.json, screenshots: shots/<tag>/...
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
# Browser binaries live next to this directory unless the caller says otherwise.
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', os.path.normpath(os.path.join(HERE, '..', 'browsers')))

from playwright.sync_api import sync_playwright  # noqa: E402

# How each GPU/back end is selected. gl-egl is what desktop Chromium uses on Linux by default
# (ANGLE on OpenGL ES through EGL); vulkan is ANGLE's Vulkan back end.
GPU = {
    ('intel', 'gl-egl'): (['--use-gl=angle', '--use-angle=gl-egl'],
                          {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
    ('nvidia', 'gl-egl'): (['--use-gl=angle', '--use-angle=gl-egl'],
                           {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                            '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}),
    ('intel', 'vulkan'): (['--use-angle=vulkan', '--enable-features=Vulkan'],
                          {'VK_ICD_FILENAMES': '/usr/share/vulkan/icd.d/intel_icd.x86_64.json',
                           'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/intel_icd.x86_64.json'}),
    ('nvidia', 'vulkan'): (['--use-angle=vulkan', '--enable-features=Vulkan'],
                           {'VK_ICD_FILENAMES': '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json',
                            'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json'}),
    ('software', 'swiftshader'): ([], {}),
}
COMMON = ['--enable-gpu', '--ignore-gpu-blocklist', '--enable-precise-memory-info',
          '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
          '--disable-backgrounding-occluded-windows']
UNCAPPED = ['--disable-frame-rate-limit', '--disable-gpu-vsync']


def descendants(root_pid):
    kids = {}
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            with open(f'/proc/{d}/stat') as f:
                s = f.read()
            ppid = int(s[s.rindex(')') + 2:].split()[1])
            kids.setdefault(ppid, []).append(int(d))
        except (OSError, ValueError):
            pass
    out, todo = [], [root_pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


def find_browser(marker):
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                with open(f'/proc/{d}/cmdline', 'rb') as f:
                    c = f.read()
                if marker.encode() in c and b'--type=' not in c:
                    return int(d)
            except OSError:
                pass
    return None


def proc_kind(pid):
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            c = f.read().decode(errors='replace')
    except OSError:
        return None
    m = re.search(r'--type=([a-z\-]+)', c)
    return m.group(1) if m else 'browser'


def rss_kb(pid):
    try:
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def drm_mem_kb(pid):
    """Sum of drm-total-* over the DRM clients this process holds (i915/xe fdinfo), in KiB."""
    seen, total = set(), 0
    try:
        fds = os.listdir(f'/proc/{pid}/fdinfo')
    except OSError:
        return 0
    for fd in fds:
        try:
            with open(f'/proc/{pid}/fdinfo/{fd}') as f:
                txt = f.read()
        except OSError:
            continue
        if 'drm-client-id' not in txt:
            continue
        cid = re.search(r'drm-client-id:\s*(\d+)', txt)
        key = cid.group(1) if cid else fd
        if key in seen:
            continue
        seen.add(key)
        for m in re.finditer(r'drm-total-[\w\-]+:\s*(\d+)\s*(KiB|MiB|B)?', txt):
            v = int(m.group(1))
            total += v * 1024 if m.group(2) == 'MiB' else (v // 1024 if m.group(2) in (None, 'B') else v)
    return total


def nvidia_used_mib():
    try:
        o = subprocess.run(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
                           capture_output=True, text=True, timeout=5).stdout.strip()
        return int(o.splitlines()[0])
    except Exception:
        return None


def cpu_times():
    with open('/proc/stat') as f:
        v = list(map(int, f.readline().split()[1:9]))
    return sum(v), v[3] + v[4]


def intel_gpu_snapshot():
    """{pid: (comm, render-engine ns)} for every readable process holding an i915/xe DRM client."""
    out = {}
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        clients = {}
        try:
            for fd in os.listdir(f'/proc/{d}/fdinfo'):
                try:
                    with open(f'/proc/{d}/fdinfo/{fd}') as f:
                        txt = f.read()
                except OSError:
                    continue
                if 'drm-driver:\ti915' not in txt and 'drm-driver:\txe' not in txt:
                    continue
                cid = re.search(r'drm-client-id:\s*(\d+)', txt)
                ns = re.search(r'drm-engine-render:\s*(\d+) ns', txt)
                if cid and ns:
                    clients[cid.group(1)] = int(ns.group(1))
        except OSError:
            continue
        if clients:
            try:
                with open(f'/proc/{d}/comm') as f:
                    comm = f.read().strip()
            except OSError:
                comm = '?'
            out[int(d)] = (comm, sum(clients.values()))
    return out


def intel_gpu_diff(a, b, dt, own=()):
    """Render-engine busy fraction between two snapshots: (own, foreign, top foreign processes)."""
    o = f = 0.0
    tops = []
    for pid, (comm, ns) in b.items():
        if pid not in a:
            d = ns / 1e9 / dt if pid in own else 0.0
        else:
            d = (ns - a[pid][1]) / 1e9 / dt
        if pid in own:
            o += d
        else:
            f += d
            if d > 0.01:
                tops.append([comm, round(d, 3)])
    return round(o, 3), round(f, 3), sorted(tops, key=lambda x: -x[1])[:4]


def nvidia_util():
    try:
        o = subprocess.run(['nvidia-smi', '--query-gpu=utilization.gpu,memory.used', '--format=csv,noheader,nounits'],
                           capture_output=True, text=True, timeout=5).stdout.strip().splitlines()[0].split(',')
        return int(o[0]), int(o[1])
    except Exception:
        return None, None


def machine_load(dt=1.5):
    """What the rest of the machine is doing just before a run (the owner is using it)."""
    c0, g0, t0 = cpu_times(), intel_gpu_snapshot(), time.time()
    time.sleep(dt)
    c1, g1 = cpu_times(), intel_gpu_snapshot()
    el = time.time() - t0
    _, busy, tops = intel_gpu_diff(g0, g1, el)
    nu, nm = nvidia_util()
    with open('/proc/loadavg') as f:
        la = f.read().split()[:3]
    cpu = 100 * (1 - (c1[1] - c0[1]) / max(1, c1[0] - c0[0]))
    out = {'loadavg': [float(x) for x in la], 'cpu_busy_pct_all_cores': round(cpu, 1),
           'intel_render_busy': busy, 'intel_top': tops, 'nvidia_util_pct': nu, 'nvidia_mem_used_mib': nm}
    out['quiet'] = cpu < 8 and busy < 0.08 and (nu is None or nu < 10)
    return out


class Sampler(threading.Thread):
    """Peak resident memory per Chromium process type, and GPU memory, sampled twice a second."""

    def __init__(self, marker, gpu, nv_base):
        super().__init__(daemon=True)
        self.marker, self.gpu, self.nv_base = marker, gpu, nv_base
        self.stop = threading.Event()
        self.peak = {'renderer_rss_mb': 0, 'gpu_process_rss_mb': 0, 'gpu_process_drm_total_mb': 0, 'nvidia_used_delta_mib': None}
        self.own = set()
        self.g0 = self.g1 = None
        self.t0 = self.t1 = None
        self.c0 = self.c1 = None
        self.nv_util = []

    def during(self):
        """GPU and CPU use over the run: our own browser against everything else."""
        if not self.g0 or not self.g1 or self.t1 <= self.t0:
            return {}
        dt = self.t1 - self.t0
        own, foreign, tops = intel_gpu_diff(self.g0, self.g1, dt, self.own)
        cpu = 100 * (1 - (self.c1[1] - self.c0[1]) / max(1, self.c1[0] - self.c0[0]))
        out = {'seconds': round(dt, 1), 'intel_render_busy_own': own, 'intel_render_busy_other': foreign, 'intel_other_top': tops,
               'cpu_busy_pct_all_cores_incl_own': round(cpu, 1)}
        if self.nv_util:
            u = sorted(self.nv_util)
            out['nvidia_util_pct_median_incl_own'] = u[len(u) // 2]
        return out

    def run(self):
        root = None
        n = 0
        while not self.stop.is_set():
            if root is None:
                root = find_browser(self.marker)
            if root:
                kids = descendants(root)
                self.own.update(kids)
                if n % 6 == 0:
                    g, t, c = intel_gpu_snapshot(), time.time(), cpu_times()
                    if self.g0 is None:
                        self.g0, self.t0, self.c0 = g, t, c
                    self.g1, self.t1, self.c1 = g, t, c
                for pid in kids:
                    k = proc_kind(pid)
                    if k == 'renderer':
                        self.peak['renderer_rss_mb'] = max(self.peak['renderer_rss_mb'], rss_kb(pid) // 1024)
                    elif k == 'gpu-process':
                        self.peak['gpu_process_rss_mb'] = max(self.peak['gpu_process_rss_mb'], rss_kb(pid) // 1024)
                        self.peak['gpu_process_drm_total_mb'] = max(self.peak['gpu_process_drm_total_mb'], drm_mem_kb(pid) // 1024)
            if self.gpu == 'nvidia' and n % 2 == 0 and self.nv_base is not None:
                uu, u = nvidia_util()
                if u is not None:
                    self.peak['nvidia_used_delta_mib'] = max(self.peak['nvidia_used_delta_mib'] or 0, u - self.nv_base)
                    self.nv_util.append(uu)
            n += 1
            self.stop.wait(0.5)


def run_one(pw, a, data, arm, mode, extra):
    args_gpu, env_gpu = GPU[(a.gpu, a.backend)]
    marker = '--bench-marker=' + uuid.uuid4().hex
    args = COMMON + args_gpu + ([] if a.capped else UNCAPPED) + [marker]
    env = dict(os.environ)
    env.update(env_gpu)
    q = {'data': data, 'arm': arm, 'mode': mode, 'scenarios': a.scenarios, 'autorun': '1', 'tag': a.tag}
    q.update(extra)
    url = f'http://127.0.0.1:{a.port}/index.html?' + urllib.parse.urlencode(q)
    mf = extra.get('maxflights')
    base = f"{data}{'-n' + mf if mf else ''}__{arm}-{mode}{'-merc' if extra.get('frame') == 'merc' else ''}{a.suffix}"
    shot_dir = os.path.join(HERE, 'shots', a.tag)
    res_dir = os.path.join(HERE, 'results', a.tag)
    os.makedirs(shot_dir, exist_ok=True)
    os.makedirs(res_dir, exist_ok=True)
    out = {'runner': {'gpu': a.gpu, 'backend': a.backend, 'chromium_args': args, 'env': env_gpu, 'url': url,
                      'viewport': [a.width, a.height], 'device_scale_factor': a.dpr, 'capped': a.capped}}
    out['runner']['machine_before'] = machine_load()
    nv_base = nvidia_used_mib() if a.gpu == 'nvidia' else None
    sampler = Sampler(marker, a.gpu, nv_base)
    console = []
    t0 = time.time()
    browser = None
    try:
        browser = pw.chromium.launch(channel='chromium', headless=True, args=args, env=env)
        out['runner']['browser'] = 'Chromium ' + browser.version + ' (Playwright build, new headless mode)'
        ctx = browser.new_context(viewport={'width': a.width, 'height': a.height}, device_scale_factor=a.dpr)
        page = ctx.new_page()
        crashed = {'v': False}
        page.on('crash', lambda: crashed.__setitem__('v', True))
        page.on('console', lambda m: console.append(f'{m.type}: {m.text}'[:500]) if m.type in ('error', 'warning') else None)
        page.on('pageerror', lambda e: console.append(f'pageerror: {e}'[:500]))
        shots = []

        def do_shot(name):
            p = os.path.join(shot_dir, re.sub(r'[^A-Za-z0-9_.\-]', '_', name) + '.png')
            page.screenshot(path=p, timeout=120000)
            shots.append(p)
            return True

        page.expose_function('__benchShot', do_shot)
        sampler.start()
        page.goto(url, timeout=60000)
        deadline = time.time() + a.timeout
        done = False
        while time.time() < deadline:
            if crashed['v']:
                break
            try:
                done = page.evaluate('window.__benchDone === true', )
            except Exception as e:  # page gone
                console.append('evaluate failed: ' + str(e)[:200])
                crashed['v'] = True
                break
            if done:
                break
            time.sleep(0.5)
        if done:
            out.update(page.evaluate('window.__benchResults'))
        else:
            out['fatal'] = 'renderer crashed' if crashed['v'] else f'timeout after {a.timeout} s'
            try:
                out['partial'] = page.evaluate('window.__benchResults')
            except Exception:
                pass
        out['runner']['screenshots'] = shots
    except Exception as e:
        out['fatal'] = 'runner: ' + str(e)[:400]
    finally:
        sampler.stop.set()
        if sampler.is_alive():
            sampler.join(2)
        try:
            if browser:
                browser.close()
        except Exception:
            pass
    out['runner']['process_peaks'] = sampler.peak
    out['runner']['machine_during'] = sampler.during()
    out['runner']['wall_s'] = round(time.time() - t0, 1)
    out['runner']['console'] = console[:40]
    with open(os.path.join(res_dir, base + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    return out


def brief(out):
    if out.get('fatal'):
        return 'FATAL ' + out['fatal'] + (' | ' + '; '.join(out.get('partial', {}).get('errors', []))[:200] if out.get('partial') else '')
    env = out.get('env', {})
    ld = out.get('load', {})
    s = [f"{env.get('renderer', '?')[:60]} | {ld.get('vertices')} v | load {ld.get('total_ms')} ms (fetch {ld.get('fetch_ms')}, parse {ld.get('parse_ms')}, prep {ld.get('prep_ms')}, build {ld.get('build_ms')}, first {ld.get('first_frame_ms')}) | cmds {ld.get('commands')} | idle {env.get('rafBaselineHz')} Hz"]
    for k, v in out.get('scenarios', {}).items():
        if 'fps_median' in v:
            cov = v.get('coverage') or {}
            s.append(f"  {k}: fps med {v['fps_median']} p5 {v['fps_p5']} mean {v['fps_mean']} | render ms med {v['work_ms']['median']} p95 {v['work_ms']['p95']} upd {v['update_ms']['median']} | frames {v['frames']} | cover {cov.get('fraction')}" + (f" | catcheck {v.get('category_check')}" if 'category_check' in v else ''))
        elif 'pick_ms' in v:
            s.append(f"  {k}: pick ms med {v['pick_ms']['median']} p95 {v['pick_ms']['p95']} hit {v['hit']}/{v['picks']} flight {v.get('resolved_to_flight')} first {v.get('first_pick_ms')}")
        else:
            s.append(f'  {k}: {v}')
    if out.get('errors'):
        s.append('  errors: ' + ' | '.join(e[:160] for e in out['errors'][:4]))
    if out.get('checks'):
        s.append('  checks: ' + json.dumps(out['checks']))
    s.append('  peaks: ' + json.dumps(out['runner']['process_peaks']) + f" heap {out.get('memory', {}).get('after_run', {}).get('usedJSHeapSize')}")
    s.append('  machine before: ' + json.dumps(out['runner'].get('machine_before')) + ' | during: ' + json.dumps(out['runner'].get('machine_during')))
    return '\n'.join(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gpu', choices=['intel', 'nvidia', 'software'], default='intel')
    ap.add_argument('--backend', choices=['gl-egl', 'vulkan', 'swiftshader'], default=None)
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--arms', default='c4')
    ap.add_argument('--modes', default='3d,2d,cv')
    ap.add_argument('--scenarios', default='S1,S2,S3,S4,S5')
    ap.add_argument('--dpr', type=float, default=1)
    ap.add_argument('--width', type=int, default=1920)
    ap.add_argument('--height', type=int, default=1080)
    ap.add_argument('--tag', default=None)
    ap.add_argument('--suffix', default='', help='appended to the result file name')
    ap.add_argument('--extra', default='', help='extra URL parameters, e.g. "aa=1&rep=2"')
    ap.add_argument('--capped', action='store_true', help='leave the 60 Hz frame limit on')
    ap.add_argument('--timeout', type=int, default=420)
    ap.add_argument('--port', type=int, default=47741)
    a = ap.parse_args()
    if a.backend is None:
        a.backend = 'swiftshader' if a.gpu == 'software' else 'gl-egl'
    if a.tag is None:
        a.tag = f"{a.gpu}-{a.backend}-dpr{a.dpr:g}"
    extra = dict(urllib.parse.parse_qsl(a.extra))
    with sync_playwright() as pw:
        for data in a.data.split(','):
            for arm in a.arms.split(','):
                for mode in a.modes.split(','):
                    print(f'=== {a.tag} | {data} | {arm} {mode} {a.extra}', flush=True)
                    out = run_one(pw, a, data, arm, mode, extra)
                    print(brief(out), flush=True)


if __name__ == '__main__':
    sys.exit(main())
