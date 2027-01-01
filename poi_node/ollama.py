"""Minimal client for an Ollama server on this computer. Standard library only."""
from __future__ import annotations
import json
import urllib.error
import urllib.request
import uuid
from collections import deque
from urllib.parse import urlsplit

DEFAULT_URL = 'http://127.0.0.1:11434'
# One size for every request: Ollama loads the whole model again when this changes. It is also Ollama's own default,
# which speech uses because that request cannot name a size.
CONTEXT = 4096  # tokens
THINKING = 1500  # tokens more for a model that thinks before it answers, also when asked not to


class OllamaError(RuntimeError):
    """Ollama is not running, or it refused the request."""


def without_thinking(text):
    """The answer alone. Some models write their thinking into it even when asked not to think."""
    start = text.lstrip().startswith('<think>')
    if '</think>' in text and (start or '<think>' not in text):
        return text.partition('</think>')[2].lstrip()
    return '' if start else text


class Ollama:
    def __init__(self, url=DEFAULT_URL, timeout=60, context=CONTEXT, options=None):
        """`options` are model settings that a request does not choose itself, e.g. {'num_thread': 8}."""
        parts = urlsplit(url)
        if parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('the Ollama server must be on this computer')
        if not 1024 <= context <= 262144:
            raise ValueError('the context must be 1024 to 262144 tokens')
        self.url, self.timeout, self.context, self.options = url.rstrip('/'), timeout, context, options or {}
        self.thinkers = set()  # models seen to need that
        self.speeds = deque(maxlen=10)  # tokens written per second in recent answers
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # ignore proxy settings

    def post(self, path, document, patient=True):
        """Send a request. In a chat, a model that cannot answer without thinking first gets room for it, unless not `patient`."""
        if path != '/api/chat':
            return self._send(path, json.dumps(document).encode('utf-8'))
        model = document['model']
        reply, thought_only = self._chat(document, model in self.thinkers)
        if patient and thought_only and model not in self.thinkers:
            self.thinkers.add(model)
            reply, thought_only = self._chat(document, True)
        if patient and thought_only:
            raise OllamaError(f'{model} used its whole answer for thinking. Ask something smaller, or use a model that can answer directly')
        return reply

    def _chat(self, document, thinks):
        """Return (reply, whether it holds thinking and no answer)."""
        options = {**self.options, **document.get('options', {}), 'num_ctx': self.context}
        if thinks and 'num_predict' in options:
            options['num_predict'] = max(options['num_predict'], min(options['num_predict'] + THINKING, self.context * 3 // 4))
        reply = self._send('/api/chat', json.dumps({**document, 'options': options}).encode('utf-8'))
        if reply.get('eval_count', 0) >= 20 and reply.get('eval_duration'):
            self.speeds.append(reply['eval_count'] / reply['eval_duration'] * 1e9)
        message = reply.get('message')
        if not isinstance(message, dict) or not isinstance(message.get('content'), str):
            return reply, False
        written, message['content'] = message['content'], without_thinking(message['content'])
        return reply, not message['content'].strip() and not message.get('tool_calls') and bool(message.get('thinking') or written.strip())

    def get(self, path, timeout=5):
        return self._send(path, timeout=timeout)

    def post_file(self, path, fields, filename, content):
        """Send a multipart form with one file in the field `file`."""
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode('utf-8') for name, value in fields.items()]
        parts += [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode('utf-8'),
                  content, f'\r\n--{boundary}--\r\n'.encode('utf-8')]
        return self._send(path, b''.join(parts), 'multipart/form-data; boundary=' + boundary)

    def _send(self, path, body=None, content_type='application/json', timeout=None):
        request = urllib.request.Request(self.url + path, body, {'Content-Type': content_type})
        try:
            with self._open(request, timeout=timeout or self.timeout) as response:
                document = json.load(response)
        except urllib.error.HTTPError as error:
            raise OllamaError(f'Ollama refused the request: {error.read(500).decode("utf-8", "replace")}') from error
        except (OSError, ValueError) as error:
            if isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError):
                raise OllamaError(f'Ollama is not answering at {self.url}: no answer within {timeout or self.timeout:g} seconds. The model may be too slow here for a request this long') from error
            raise OllamaError(f'Ollama is not answering at {self.url}: {error}') from error
        if not isinstance(document, dict):
            raise OllamaError('Ollama returned an unexpected reply')
        return document
