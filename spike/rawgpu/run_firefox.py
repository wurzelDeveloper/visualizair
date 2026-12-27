#!/usr/bin/env python3
"""(Copied from ../bench/run_firefox.py; port, variant and api parameters changed.)
Run the benchmark page in the installed Firefox, headless, with a throw-away profile kept in
this directory (never the user's profile). Firefox is not driven: the page runs by itself
(autorun=1), POSTs its results and in-page screenshots to the local server (post=1, shots=inpage),
and this script waits for the result file and then stops Firefox.

  python3 run_firefox.py --data synth_r2M_all_20s --hosts none,overlaid,interleaved [--gpu intel|nvidia|default]
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PREFS = {
    'browser.shell.checkDefaultBrowser': False,
    'browser.aboutwelcome.enabled': False,
    'browser.startup.homepage_override.mstone': 'ignore',
    'startup.homepage_welcome_url': 'about:blank',
    'startup.homepage_welcome_url.additional': '',
    'datareporting.policy.dataSubmissionEnabled': False,
    'datareporting.healthreport.uploadEnabled': False,
    'toolkit.telemetry.reportingpolicy.firstRun': False,
    'toolkit.telemetry.enabled': False,
    'app.update.auto': False,
    'app.update.enabled': False,
    'app.normandy.enabled': False,
    'extensions.update.enabled': False,
    'browser.sessionstore.resume_from_crash': False,
    'browser.tabs.warnOnClose': False,
    'network.captive-portal-service.enabled': False,
    'network.connectivity-service.enabled': False,
    'browser.safebrowsing.malware.enabled': False,
    'browser.safebrowsing.phishing.enabled': False,
    'browser.region.network.url': '',
    'services.settings.server': 'http://127.0.0.1:9/v1',  # no remote settings traffic
    # measurement-related
    'webgl.force-enabled': True,
    'webgl.sanitize-unmasked-renderer': False,  # report the real renderer string
    'privacy.resistFingerprinting': False,
    'privacy.reduceTimerPrecision': False,
    'dom.min_background_timeout_value': 4,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--hosts', default='none')
    ap.add_argument('--variants', default='line,quad')
    ap.add_argument('--api', default='webgl2')
    ap.add_argument('--scenarios', default='S1,S2,S3,S4,S5')
    ap.add_argument('--gpu', choices=['default', 'intel', 'nvidia'], default='default')
    ap.add_argument('--tag', default=None)
    ap.add_argument('--uncapped', action='store_true', help='layout.frame_rate=0 (no 60 Hz limit)')
    ap.add_argument('--extra', default='')
    ap.add_argument('--timeout', type=int, default=300)
    ap.add_argument('--port', type=int, default=47731)
    ap.add_argument('--firefox', default=shutil.which('firefox') or 'firefox')
    ap.add_argument('--pref', action='append', default=[], help='name=value, repeatable')
    a = ap.parse_args()
    tag = a.tag or f'firefox-{a.gpu}'
    env = dict(os.environ)
    env['MOZ_HEADLESS'] = '1'
    env['MOZ_HEADLESS_WIDTH'] = '1920'
    env['MOZ_HEADLESS_HEIGHT'] = '1080'
    if a.gpu == 'nvidia':
        env.update({'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                    '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'})
    elif a.gpu == 'intel':
        env.update({'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'})
    prefs = dict(PREFS)
    if a.uncapped:
        prefs['layout.frame_rate'] = 0
    for kv in a.pref:
        k, v = kv.split('=', 1)
        prefs[k] = json.loads(v) if v in ('true', 'false') or v.lstrip('-').isdigit() else v
    for data in a.data.split(','):
      for variant in a.variants.split(','):
        for host in a.hosts.split(','):
            prof = os.path.join(HERE, 'profiles', f'ff-{os.getpid()}-{int(time.time())}')
            os.makedirs(prof)
            with open(os.path.join(prof, 'user.js'), 'w') as f:
                for k, v in prefs.items():
                    f.write(f'user_pref({json.dumps(k)}, {json.dumps(v)});\n')
            q = {'data': data, 'api': a.api, 'variant': variant, 'host': host, 'scenarios': a.scenarios, 'autorun': '1', 'post': '1', 'shots': 'inpage', 'tag': tag}
            q.update(dict(urllib.parse.parse_qsl(a.extra)))
            url = f'http://127.0.0.1:{a.port}/index.html?' + urllib.parse.urlencode(q)
            ex = dict(urllib.parse.parse_qsl(a.extra))
            dname = data + (('s' + ex['stride']) if int(ex.get('stride', 1)) > 1 else '') + (('x' + ex['rep']) if int(ex.get('rep', 1)) > 1 else '')
            res = os.path.join(HERE, 'results', tag, f'{dname}__{a.api}-{variant}__{host}.json')
            if os.path.exists(res):
                os.remove(res)
            print(f'=== {tag} | {data} | {a.api} {variant} | {host}', flush=True)
            # --kiosk: no browser chrome, so the page gets the whole 1920x1080 headless screen.
            p = subprocess.Popen([a.firefox, '--headless', '--no-remote', '--new-instance', '--profile', prof,
                                  '--kiosk', url], env=env, stdout=subprocess.DEVNULL,
                                 stderr=open(os.path.join(HERE, 'logs', 'firefox.log'), 'ab'), start_new_session=True)
            t0 = time.time()
            ok = False
            while time.time() - t0 < a.timeout and p.poll() is None:
                if os.path.exists(res) and os.path.getsize(res) > 0:
                    time.sleep(0.5)
                    ok = True
                    break
                time.sleep(0.5)
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(10)
            except Exception:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except Exception:
                    pass
            shutil.rmtree(prof, ignore_errors=True)
            if not ok:
                print('  no result (timeout or Firefox exited)', flush=True)
                continue
            d = json.load(open(res))
            d['runner'] = {'browser': 'Firefox (installed), headless', 'gpu': a.gpu, 'backend': 'firefox', 'gpu_request': a.gpu, 'prefs': {k: prefs[k] for k in prefs if k.startswith(('webgl', 'layout', 'gfx', 'privacy'))}, 'url': url}
            json.dump(d, open(res, 'w'), indent=1)
            e = d.get('env', {})
            print(' ', e.get('renderer'), '|', e.get('userAgent'), '| canvas', e.get('canvasPx'), '| idle', e.get('rafBaselineHz'), 'Hz')
            for k, v in d.get('scenarios', {}).items():
                if 'fps_median' in v:
                    print(f"  {k}: fps med {v['fps_median']} p5 {v['fps_p5']} | draw ms med {v['work_ms']['median']} | frames {v['frames']} | cover {(v.get('coverage') or {}).get('fraction')}")
                else:
                    print(f'  {k}: {json.dumps(v)[:200]}')
            if d.get('errors'):
                print('  errors:', d['errors'][:3])


if __name__ == '__main__':
    sys.exit(main())
