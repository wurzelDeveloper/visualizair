#!/usr/bin/env python3
"""O1 end to end: a local HTTP server that rasterises one frame per request, and the page that shows them.

  env/bin/python raster_server.py --data synth_L0_full --port 47931      (binds 127.0.0.1 only)

  GET /frame?scn=S1|S2|S3|S4&u=<0..1>&fmt=png_p1|jpeg_q85|raw_idx|...   one 1920x1080 image
  GET /info                                                            data set facts
  GET /                                                                the measuring page (raster_page.html)
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import raster_core as RC  # noqa: E402

STORE = None
MIME = {'png': 'image/png', 'jpeg': 'image/jpeg', 'webp': 'image/webp', 'raw': 'application/octet-stream', 'zlib1': 'application/octet-stream'}


def render(scn, u):
    s = STORE
    if scn == 'S1':
        return s.lines_full(C.COUNTRY, s.best_threads)
    if scn == 'S2':
        return s.lines_full(C.zoom_path(u), s.best_threads)
    if scn == 'S3':
        return s.lines_window(C.COUNTRY, *C.s3_window(u))[0]
    if scn == 'S4':
        return s.lines_window(C.COUNTRY, *C.s3_window(u), C.S4_ALT, C.S4_CATS)[0]
    raise ValueError(scn)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    disable_nagle_algorithm = True  # headers and body are separate writes; without this every response waits ~40 ms
    wbufsize = 1 << 16

    def log_message(self, *a):
        pass

    def send(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == '/frame':
                t0 = time.perf_counter()
                agg = render(q.get('scn', 'S1'), float(q.get('u', 0)))
                t1 = time.perf_counter()
                fmt = q.get('fmt', 'png_p1')
                body = RC.encode(RC.to_index(agg), fmt)
                t2 = time.perf_counter()
                self.send(body, MIME[fmt.split('_')[0]], {'X-Raster-Ms': f'{(t1 - t0) * 1000:.2f}', 'X-Encode-Ms': f'{(t2 - t1) * 1000:.2f}'})
            elif url.path == '/info':
                s = STORE
                self.send(json.dumps(dict(data=s.name, vertices=s.nv, flights=s.nf, segments=s.nseg, best_threads=s.best_threads, rss_mb=C.rss_mb(),
                                          palette=RC.LUT.reshape(-1).tolist())).encode(), 'application/json')
            elif url.path in ('/', '/index.html'):
                with open(os.path.join(C.HERE, 'raster_page.html'), 'rb') as f:
                    self.send(f.read(), 'text/html; charset=utf-8')
            else:
                self.send_error(404)
        except BrokenPipeError:
            pass
        except Exception as e:  # report instead of hanging the page
            self.send_error(500, str(e)[:200])


def main():
    global STORE
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='synth_L2_full')
    ap.add_argument('--decimate', type=int, default=1)
    ap.add_argument('--port', type=int, default=47931)
    a = ap.parse_args()
    RC.warmup()
    d = C.load_arrow(a.data)
    if a.decimate > 1:
        d = C.decimate(d, a.decimate)
    STORE = RC.Store(d)
    # thread count for full-day frames: quick pick, as raster_bench.py does
    best, best_ms = 1, 1e9
    for th in (1, 4, 8, 16):
        t = time.perf_counter()
        STORE.lines_full(C.COUNTRY, th)
        ms = (time.perf_counter() - t) * 1000
        if ms < best_ms:
            best, best_ms = th, ms
    STORE.best_threads = best
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    print(f'ready {STORE.name} {STORE.nv} vertices, threads for full-day frames {best}, http://127.0.0.1:{a.port}/', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
