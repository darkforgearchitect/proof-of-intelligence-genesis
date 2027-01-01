"""Loopback-only HTTP server base: random access token, pinned Host names and strict headers."""
from __future__ import annotations
import hmac
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cross-Origin-Resource-Policy': 'same-origin',
}


# Fixed, because mimetypes reads the Windows registry, which can mislabel .js files.
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml'}


def load_assets(web):
    """Read the page once. Only these exact paths are served, so no request reaches the disk."""
    web = Path(web)
    assets = {'/' + path.relative_to(web).as_posix(): (TYPES[path.suffix], path.read_bytes())
              for path in web.rglob('*') if path.is_file() and path.suffix in TYPES}
    assets['/'] = assets['/index.html']
    return assets


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let another process bind the same port.
    allow_reuse_address = os.name != 'nt'

    def __init__(self, handler, assets, port, token=None):
        self.assets = assets
        self.token = token or secrets.token_urlsafe(32)
        super().__init__(('127.0.0.1', port), handler)
        self.hosts = {f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}

    @property
    def url(self):
        # The fragment never leaves the browser, so the token stays out of requests and logs.
        return f'http://127.0.0.1:{self.server_port}/#token={self.token}'


class LocalHandler(BaseHTTPRequestHandler):
    server_version = 'PoI'
    sys_version = ''
    timeout = 10
    extra_headers = {}

    def local_host(self):
        """A page on another site can point its own hostname at 127.0.0.1; refuse those names."""
        if self.headers.get('Host') in self.server.hosts:
            return True
        self.reply_json(403, {'error': 'unexpected host'})
        return False

    def authorized(self):
        scheme, _, token = self.headers.get('Authorization', '').partition(' ')
        if scheme.lower() == 'bearer' and hmac.compare_digest(token.encode(), self.server.token.encode()):
            return True
        self.reply_json(401, {'error': 'missing or wrong token'}, {'WWW-Authenticate': 'Bearer'})
        return False

    def reply_asset(self, path):
        asset = self.server.assets.get(path)
        if asset is None:
            return self.reply_json(404, {'error': 'not found'})
        content_type, body = asset
        cache = 'public, max-age=31536000, immutable' if path.startswith('/assets/') else 'no-cache'
        self.reply(200, content_type, body, {'Cache-Control': cache})

    def reply_json(self, status, document, headers=None):
        self.reply(status, 'application/json', json.dumps(document).encode(), {'Cache-Control': 'no-store', **(headers or {})})

    def reply(self, status, content_type, body, headers):
        self.send_response(status)
        for name, value in {**HEADERS, **self.extra_headers, **headers}.items():
            self.send_header(name, value)
        if content_type:
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code='-', size='-'):
        if int(code) >= 400:
            super().log_request(code, size)
