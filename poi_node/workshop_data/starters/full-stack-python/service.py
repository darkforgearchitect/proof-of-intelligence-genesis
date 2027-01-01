"""Serves the task board on this computer: GET, POST, PATCH and DELETE under /api/tasks, and the page.

    python service.py --port 8000 --database tasks.db
"""
import argparse
import json
import logging
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from data import Conflict, Tasks

PAGES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8')}
STATIC = Path(__file__).resolve().parent/'static'
BODY = 10_000  # bytes
CHANGES = 120  # changes a minute, for everyone together
TASK = re.compile(r'/api/tasks/(\d{1,15})')
HEADERS = {'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
           'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'}
log = logging.getLogger('service')


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Limit:
    """Allows `most` changes in any minute."""

    def __init__(self, most):
        self.most, self.times, self.lock = most, [], threading.Lock()

    def take(self):
        with self.lock:
            now = time.monotonic()
            self.times = [at for at in self.times if now - at < 60]
            if len(self.times) >= self.most:
                raise Refused(429, 'too many changes; try again in a minute')
            self.times.append(now)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version, timeout = 'tasks', '', 'HTTP/1.1', 20

    def _handle(self):
        started, status = time.monotonic(), 500
        try:
            status, kind, body = self._answer()
        except Refused as error:
            status, kind, body = error.status, 'application/json', {'error': str(error)}
        except ValueError as error:
            status, kind, body = 400, 'application/json', {'error': str(error)}
        except Conflict as error:
            status, kind, body = 409, 'application/json', {'error': str(error)}
        except KeyError:
            status, kind, body = 404, 'application/json', {'error': 'there is no such task'}
        except Exception:  # the caller learns nothing about the inside; the log does
            log.exception('request failed')
            status, kind, body = 500, 'application/json', {'error': 'something went wrong here'}
        data = b'' if body is None else body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
        if status >= 400:
            self.close_connection = True  # part of the request may not have been read
        self.send_response(status)
        for name, value in {**HEADERS, 'Content-Type': kind, 'Content-Length': str(len(data)), **({'Connection': 'close'} if self.close_connection else {})}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)
        log.info(json.dumps({'method': self.command, 'path': urlsplit(self.path).path, 'status': status, 'ms': round((time.monotonic() - started) * 1000, 1)}))

    do_GET = do_POST = do_PATCH = do_DELETE = _handle

    def log_message(self, *_):
        pass  # _handle logs every request once

    def _answer(self):
        # A web page elsewhere could point its own name at this computer, or send forms to it.
        if self.headers.get('Host') not in self.server.names:
            raise Refused(403, 'unknown host')
        url = urlsplit(self.path)
        if self.command == 'GET' and url.path in PAGES:
            file, kind = PAGES[url.path]
            return 200, kind, (STATIC/file).read_bytes()
        found = TASK.fullmatch(url.path)
        if url.path != '/api/tasks' and not found:
            raise Refused(404, 'there is nothing here')
        allowed = ('PATCH', 'DELETE') if found else ('GET', 'POST')
        if self.command not in allowed:
            raise Refused(405, f'use {" or ".join(allowed)}')
        if self.command == 'GET':
            with Tasks(self.server.database) as tasks:
                return 200, 'application/json', {'tasks': tasks.all(parse_qs(url.query).get('state', [None])[0])}
        if self.headers.get('Origin') not in (None, *(f'http://{name}' for name in self.server.names)):
            raise Refused(403, 'this page may not change tasks')
        given = self._body()
        self.server.limit.take()
        with Tasks(self.server.database) as tasks:
            if self.command == 'POST':
                return 201, 'application/json', tasks.add(given.get('title'))
            version = given.get('version')
            if type(version) is not int:
                raise ValueError('give the version of the task that you saw')
            if self.command == 'PATCH':
                return 200, 'application/json', tasks.change(int(found[1]), version, given.get('title'), given.get('state'))
            tasks.remove(int(found[1]), version)
            return 200, 'application/json', {'removed': int(found[1])}

    def _body(self):
        if self.headers.get_content_type() != 'application/json':
            raise Refused(415, 'send application/json')
        length = self.headers.get('Content-Length', '')
        if not length.isdecimal():
            raise Refused(411, 'send a Content-Length')
        if int(length) > BODY:
            raise Refused(413, f'send at most {BODY} bytes')
        try:
            given = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise ValueError('the body is not JSON') from None
        if not isinstance(given, dict):
            raise ValueError('the body must be an object')
        return given


def make_server(database, port=0, changes=CHANGES):
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.database, server.limit = database, Limit(changes)
    server.names = {f'127.0.0.1:{server.server_port}', f'localhost:{server.server_port}'}
    try:
        with Tasks(database):
            pass  # creates the tables, and fails now instead of at the first request
    except BaseException:
        server.server_close()
        raise
    return server


def main():
    parser = argparse.ArgumentParser(description='Task board')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--database', default='tasks.db')
    args = parser.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    server = make_server(args.database, args.port)

    def stop(*_):
        threading.Thread(target=server.shutdown).start()  # shutdown waits for the loop that runs in this thread
    for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    print(f'http://127.0.0.1:{server.server_port}/ (Ctrl+C stops)', flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
