#!/usr/bin/env python3
"""Local server for the CesiumJS benchmark page (copied from ../bench/server.py; port and excluded folders changed).

  python3 server.py [--port 47741] [--data-manifest PATH/manifest.json]

Serves this directory, plus the render-ready Arrow files named in the data manifest
under /data/<name>.arrow (only names listed there are served). Accepts
POST /result?name=X (JSON) and POST /shot?name=X (PNG) into results/ and shots/,
so a browser that is not driven by Playwright (the owner's own, or headless Firefox)
can hand its results back. Binds 127.0.0.1 only. Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MANIFEST = os.path.normpath(os.path.join(HERE, '..', 'data', 'out', 'manifest.json'))
TYPES = {
    '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.json': 'application/json', '.geojson': 'application/json', '.pbf': 'application/x-protobuf',
    '.png': 'image/png', '.gltf': 'model/gltf+json', '.bin': 'application/octet-stream', '.glb': 'model/gltf-binary', '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.jpg': 'image/jpeg', '.arrow': 'application/vnd.apache.arrow.file', '.md': 'text/plain; charset=utf-8',
}
SAFE = re.compile(r'^[A-Za-z0-9_.\-]+$')


def find_arrow_files(manifest_path):
    """Map data-set name -> absolute path. Walks the manifest JSON for *.arrow paths and
    falls back to scanning <data>/out/*/render/*.arrow."""
    found = {}
    base = os.path.dirname(manifest_path)

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.endswith('.arrow'):
            p = o if os.path.isabs(o) else os.path.join(base, o)
            if os.path.isfile(p):
                found[os.path.basename(p)[:-6]] = os.path.abspath(p)

    try:
        walk(json.load(open(manifest_path, encoding='utf-8')))
    except (OSError, ValueError) as e:
        print('manifest not readable:', e, file=sys.stderr)
    if os.path.isdir(base):
        for ds in sorted(os.listdir(base)):
            rd = os.path.join(base, ds, 'render')
            if os.path.isdir(rd):
                for f in sorted(os.listdir(rd)):
                    if f.endswith('.arrow'):
                        found.setdefault(f[:-6], os.path.join(rd, f))
    return found


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    arrow = {}
    lock = threading.Lock()

    def log_message(self, fmt, *args):
        if self.server.verbose:
            sys.stderr.write('%s %s\n' % (self.address_string(), fmt % args))

    def _headers(self, code, ctype, length):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        # Cross-origin isolation: 5 microsecond performance.now() and measureUserAgentSpecificMemory().
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.end_headers()

    def _send_bytes(self, code, body, ctype='text/plain; charset=utf-8'):
        self._headers(code, ctype, len(body))
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _send_file(self, path):
        ext = os.path.splitext(path)[1].lower()
        size = os.path.getsize(path)
        self._headers(200, TYPES.get(ext, 'application/octet-stream'), size)
        if self.command != 'HEAD':
            with open(path, 'rb') as f:
                shutil.copyfileobj(f, self.wfile, 1 << 20)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path)
        if path == '/':
            path = '/index.html'
        if path == '/datasets.json':
            out = [{'name': k, 'bytes': os.path.getsize(v)} for k, v in sorted(self.arrow.items())]
            return self._send_bytes(200, json.dumps(out).encode(), 'application/json')
        if path.startswith('/data/'):
            name = path[6:]
            if name.endswith('.arrow'):
                name = name[:-6]
            p = self.arrow.get(name)
            if not p:
                return self._send_bytes(404, b'unknown data set')
            return self._send_file(p)
        full = os.path.normpath(os.path.join(HERE, path.lstrip('/')))
        if not full.startswith(HERE + os.sep) or not os.path.isfile(full):
            return self._send_bytes(404, b'not found')
        rel = os.path.relpath(full, HERE)
        if rel.split(os.sep)[0] in ('env', 'profiles', '.uvcache', 'logs', 'dl'):
            return self._send_bytes(404, b'not found')
        return self._send_file(full)

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(u.query)
        name = (q.get('name') or ['unnamed'])[0]
        n = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(n) if n else b''
        if not SAFE.match(name) or n > 64 << 20:
            return self._send_bytes(400, b'bad name or too large')
        if u.path == '/result':
            d, ext = 'results', '.json'
        elif u.path == '/shot':
            d, ext = 'shots', '.png'
        else:
            return self._send_bytes(404, b'not found')
        sub = (q.get('dir') or [''])[0]
        if sub and not SAFE.match(sub):
            return self._send_bytes(400, b'bad dir')
        os.makedirs(os.path.join(HERE, d, sub), exist_ok=True)
        with self.lock, open(os.path.join(HERE, d, sub, name + ext), 'wb') as f:
            f.write(body)
        return self._send_bytes(200, b'ok')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=47741)
    ap.add_argument('--data-manifest', default=DEFAULT_MANIFEST)
    ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()
    Handler.arrow = find_arrow_files(a.data_manifest)
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    srv.daemon_threads = True
    srv.verbose = a.verbose
    print('serving %s on http://127.0.0.1:%d/ with %d data sets' % (HERE, a.port, len(Handler.arrow)), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
