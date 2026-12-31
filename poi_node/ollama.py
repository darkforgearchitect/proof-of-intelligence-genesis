"""Minimal client for an Ollama server on this computer. Standard library only."""
from __future__ import annotations
import json
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

DEFAULT_URL = 'http://127.0.0.1:11434'


class OllamaError(RuntimeError):
    """Ollama is not running, or it refused the request."""


class Ollama:
    def __init__(self, url=DEFAULT_URL, timeout=60):
        parts = urlsplit(url)
        if parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('the Ollama server must be on this computer')
        self.url, self.timeout = url.rstrip('/'), timeout
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # ignore proxy settings

    def post(self, path, document):
        return self._send(path, json.dumps(document).encode('utf-8'), 'application/json')

    def post_file(self, path, fields, filename, content):
        """Send a multipart form with one file in the field `file`."""
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode('utf-8') for name, value in fields.items()]
        parts += [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode('utf-8'),
                  content, f'\r\n--{boundary}--\r\n'.encode('utf-8')]
        return self._send(path, b''.join(parts), 'multipart/form-data; boundary=' + boundary)

    def _send(self, path, body, content_type):
        request = urllib.request.Request(self.url + path, body, {'Content-Type': content_type})
        try:
            with self._open(request, timeout=self.timeout) as response:
                document = json.load(response)
        except urllib.error.HTTPError as error:
            raise OllamaError(f'Ollama refused the request: {error.read(500).decode("utf-8", "replace")}') from error
        except (OSError, ValueError) as error:
            raise OllamaError(f'Ollama is not answering at {self.url}: {error}') from error
        if not isinstance(document, dict):
            raise OllamaError('Ollama returned an unexpected reply')
        return document
