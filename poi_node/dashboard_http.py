"""Live dashboard server: loopback only, read-only, bearer-token authenticated."""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .dashboard_state import IntegrityMonitor, StateReader

DEFAULT_WEB = Path(__file__).resolve().parent.parent/'polyglot'/'web'/'dist'
# Fixed, because mimetypes reads the Windows registry, which can mislabel .js files.
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml'}
HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cross-Origin-Resource-Policy': 'same-origin',
}


def load_assets(web):
    """Read the built app once. Only these exact paths are served, so no request reaches the disk."""
    web = Path(web)
    if not (web/'index.html').is_file():
        raise FileNotFoundError(f'dashboard is not built: {web}. In polyglot/web run: npm ci, then npm run build')
    assets = {'/' + path.relative_to(web).as_posix(): (TYPES[path.suffix], path.read_bytes())
              for path in web.rglob('*') if path.is_file() and path.suffix in TYPES}
    assets['/'] = assets['/index.html']
    return assets


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let another process bind the same port.
    allow_reuse_address = os.name != 'nt'

    def __init__(self, reader, assets, port=8773, token=None):
        self.reader = reader
        self.assets = assets
        self.token = token or secrets.token_urlsafe(32)
        super().__init__(('127.0.0.1', port), Handler)
        self.hosts = {f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}

    @property
    def url(self):
        # The fragment never leaves the browser, so the token stays out of requests and logs.
        return f'http://127.0.0.1:{self.server_port}/#token={self.token}'


class Handler(BaseHTTPRequestHandler):
    server_version = 'PoI'
    sys_version = ''
    timeout = 10

    def do_GET(self):
        # A page on another site can point its own hostname at 127.0.0.1; refuse those names.
        if self.headers.get('Host') not in self.server.hosts:
            return self.reply_json(403, {'error': 'unexpected host'})
        url = urlsplit(self.path)
        if url.path == '/api/v1/state':
            return self.state(url.query)
        asset = self.server.assets.get(url.path)
        if asset is None:
            return self.reply_json(404, {'error': 'not found'})
        content_type, body = asset
        cache = 'public, max-age=31536000, immutable' if url.path.startswith('/assets/') else 'no-cache'
        self.reply(200, content_type, body, {'Cache-Control': cache})

    def state(self, query):
        scheme, _, token = self.headers.get('Authorization', '').partition(' ')
        if scheme.lower() != 'bearer' or not hmac.compare_digest(token.encode(), self.server.token.encode()):
            return self.reply_json(401, {'error': 'missing or wrong token'}, {'WWW-Authenticate': 'Bearer'})
        try:
            options = parse_qs(query)
            snapshot = self.server.reader.snapshot(int(options.get('days', ['30'])[0]), options.get('namespace', [None])[0])
        except ValueError as error:
            return self.reply_json(400, {'error': str(error)})
        body = json.dumps(snapshot, separators=(',', ':')).encode()
        etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        if self.headers.get('If-None-Match') == etag:
            return self.reply(304, None, b'', {'ETag': etag, 'Cache-Control': 'no-store'})
        self.reply(200, 'application/json', body, {'ETag': etag, 'Cache-Control': 'no-store'})

    def reply_json(self, status, document, headers=None):
        self.reply(status, 'application/json', json.dumps(document).encode(), {'Cache-Control': 'no-store', **(headers or {})})

    def reply(self, status, content_type, body, headers):
        self.send_response(status)
        for name, value in {**HEADERS, **headers}.items():
            self.send_header(name, value)
        if content_type:
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code='-', size='-'):
        if int(code) >= 400:
            super().log_request(code, size)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m poi_node.dashboard_http', description='Live PoI dashboard (read-only, this computer only)')
    parser.add_argument('--state', default='private-poi-state', help='state directory, as used by governance_cli')
    parser.add_argument('--port', type=int, default=8773)
    parser.add_argument('--web', default=DEFAULT_WEB, help='built dashboard files')
    parser.add_argument('--open', action='store_true', help='open the dashboard in your browser')
    args = parser.parse_args(argv)
    if not Path(args.state).is_dir():
        parser.error(f'state directory not found: {args.state}')
    integrity = IntegrityMonitor(args.state)
    try:
        # A fixed token is only for the Vite dev server; otherwise each run gets a new one.
        server = DashboardServer(StateReader(args.state, integrity), load_assets(args.web), args.port, os.environ.get('POI_DASHBOARD_TOKEN'))
    except (OSError, OverflowError) as error:
        print(f'Cannot start the dashboard: {error}', file=sys.stderr)
        return 1
    with server:
        integrity.start()
        print(f'Dashboard: {server.url}\nThe link contains this run\'s access token. Press Ctrl+C to stop.', flush=True)
        if args.open:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            integrity.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
