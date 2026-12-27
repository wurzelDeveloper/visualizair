"""Per-process GPU engine time on the Intel GPU (i915 fdinfo, drm-engine-render in ns).
Used to quantify how much other processes (other agents' browsers, the desktop) used the GPU during a run."""
import glob, os, re, time

def snapshot():
    """{pid: (comm, render_ns)} for every readable process holding an i915 DRM client."""
    out = {}
    for d in glob.glob("/proc/[0-9]*"):
        pid = int(d.rsplit("/", 1)[1])
        clients = {}
        try:
            for f in os.listdir(f"{d}/fdinfo"):
                try:
                    s = open(f"{d}/fdinfo/{f}").read()
                except OSError:
                    continue
                if "drm-driver:\ti915" not in s and "drm-driver:\txe" not in s:
                    continue
                cid = re.search(r"drm-client-id:\s*(\d+)", s); ns = re.search(r"drm-engine-render:\s*(\d+) ns", s) or re.search(r"drm-cycles-rcs:\s*(\d+)", s)
                if cid and ns:
                    clients[cid.group(1)] = int(ns.group(1))
        except OSError:
            continue
        if clients:
            try: comm = open(f"{d}/comm").read().strip()
            except OSError: comm = "?"
            out[pid] = (comm, sum(clients.values()))
    return out

def diff(a, b, dt, own_pids=()):
    """GPU busy fraction between two snapshots: (own, foreign, top foreign list)."""
    own = foreign = 0.0; tops = []
    for pid, (comm, ns) in b.items():
        d = (ns - a.get(pid, (comm, 0))[1]) / 1e9 / dt if pid in a else 0.0
        if pid in own_pids: own += d
        else:
            foreign += d
            if d > 0.01: tops.append((comm, pid, round(d, 3)))
    return round(own, 3), round(foreign, 3), sorted(tops, key=lambda x: -x[2])[:5]

if __name__ == "__main__":
    a = snapshot(); time.sleep(2); b = snapshot()
    print(len(b), "drm clients;", diff(a, b, 2.0))
    for pid, (comm, ns) in sorted(b.items(), key=lambda kv: -kv[1][1])[:8]: print(pid, comm, round(ns / 1e9, 1), "s total")


class Guard:
    """Wait for a quiet GPU before a scenario and report how much other processes used it during the scenario.
    Intel: exact engine time from fdinfo. NVIDIA: nvidia-smi pmon samples (sm % of other pids), coarse."""
    def __init__(self, gpu, own_pids_fn):
        self.intel = gpu.startswith("intel"); self.own = own_pids_fn

    def foreign_now(self, dt=1.0):
        if self.intel:
            a = snapshot(); time.sleep(dt); return diff(a, snapshot(), dt, self.own())[1]
        return self._nv_sample()[0]

    def _nv_sample(self):
        import subprocess
        own = self.own(); tot = 0.0; tops = []
        try:
            out = subprocess.run(["nvidia-smi", "pmon", "-c", "1", "-s", "u"], capture_output=True, text=True, timeout=10).stdout
            for line in out.splitlines():
                p = line.split()
                if len(p) >= 4 and p[1].isdigit() and p[3].isdigit():
                    if int(p[1]) not in own:
                        tot += int(p[3]) / 100; tops.append((p[-1], int(p[1]), int(p[3]) / 100))
        except Exception:
            pass
        return tot, [t for t in tops if t[2] > 0.01]

    def wait_quiet(self, limit=0.05, max_wait=8):
        t0 = time.time()
        while time.time() - t0 < max_wait:
            if self.foreign_now() <= limit: break
        return round(time.time() - t0, 1)

    def measure(self, fn):
        """Run fn(); return (result, info) with the foreign GPU share during the call."""
        import threading
        if self.intel:
            a = snapshot(); t = time.time(); r = fn(); dt = max(time.time() - t, 1e-3)
            own, foreign, tops = diff(a, snapshot(), dt, self.own())
            return r, {"gpu_busy_own": own, "gpu_busy_foreign": foreign, "gpu_foreign_top": tops}
        samples = []; stop = []
        def loop():
            while not stop:
                samples.append(self._nv_sample()); time.sleep(0.5)
        th = threading.Thread(target=loop, daemon=True); th.start()
        r = fn(); stop.append(1); th.join(timeout=12)
        f = [s[0] for s in samples] or [0.0]
        return r, {"gpu_busy_foreign": round(sum(f) / len(f), 3), "gpu_foreign_top": samples[len(samples) // 2][1] if samples else [], "nv_samples": len(samples)}
