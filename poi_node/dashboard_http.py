"""Live dashboard server: loopback only, read-only, bearer-token authenticated."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .dashboard_state import IntegrityMonitor, StateReader
from .local_http import LocalHandler, LocalServer, load_assets

DEFAULT_WEB = Path(__file__).resolve().parent.parent/'polyglot'/'web'/'dist'


class DashboardServer(LocalServer):
    def __init__(self, reader, assets, port=8773, token=None):
        self.reader = reader
        super().__init__(Handler, assets, port, token)


class Handler(LocalHandler):
    def do_GET(self):
        if not self.local_host():
            return
        url = urlsplit(self.path)
        if url.path == '/api/v1/state':
            return self.state(url.query)
        self.reply_asset(url.path)

    def state(self, query):
        if not self.authorized():
            return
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
    if not (Path(args.web)/'index.html').is_file():
        print(f'The dashboard is not built: {args.web}. In polyglot/web run: npm ci, then npm run build', file=sys.stderr)
        return 1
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
