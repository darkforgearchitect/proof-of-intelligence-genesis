"""Model Context Protocol server over stdio, standard library only.

Speaks the stateless 2026-07-28 revision and the earlier handshake revisions, decided for each
request. stdout carries protocol messages only.
"""
from __future__ import annotations
import json
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version
from .memory_service import INSTRUCTIONS, to_json
from .ollama import OllamaError
from .personas import RULES

MODERN = ('2026-07-28',)
LEGACY = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
META = 'io.modelcontextprotocol/'
LINE_LIMIT = 1024 * 1024
PARSE_ERROR, INVALID_REQUEST, NO_METHOD, INVALID_PARAMS, INTERNAL, UNSUPPORTED_VERSION = -32700, -32600, -32601, -32602, -32603, -32022


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.body = {'code': code, 'message': message, **({'data': data} if data is not None else {})}


def _server_info():
    try:
        return {'name': 'poi-memory', 'version': version('deepml-poi-genesis')}
    except PackageNotFoundError:
        return {'name': 'poi-memory', 'version': '0'}


class McpServer:
    def __init__(self, service, personas=None):
        self.service, self.personas = service, personas
        self.capabilities = {'tools': {}, **({'prompts': {}} if personas else {})}
        self.info = _server_info()

    def handle(self, message):
        """Return the response to one decoded message, or None when none is due."""
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            return self._error(None, RpcError(INVALID_REQUEST, 'expected one JSON-RPC 2.0 message'))
        request_id, method = message.get('id'), message.get('method')
        if not isinstance(method, str):
            is_response = 'result' in message or 'error' in message
            return None if is_response else self._error(request_id, RpcError(INVALID_REQUEST, 'method required'))
        if 'id' not in message:
            return None  # notifications need no action here
        try:
            params = message.get('params', {})
            if not isinstance(params, dict):
                raise RpcError(INVALID_PARAMS, 'params must be an object')
            result = self._dispatch(method, params)
        except RpcError as error:
            return self._error(request_id, error)
        except Exception as error:  # one bad request must not end the session
            print(f'poi-memory: {method}: {type(error).__name__}: {error}', file=sys.stderr)
            return self._error(request_id, RpcError(INTERNAL, 'internal error'))
        return {'jsonrpc': '2.0', 'id': request_id, 'result': result}

    @staticmethod
    def _error(request_id, error):
        return {'jsonrpc': '2.0', 'id': request_id, 'error': error.body}

    def _dispatch(self, method, params):
        if method == 'initialize':
            asked = params.get('protocolVersion')
            return {'protocolVersion': asked if asked in LEGACY else LEGACY[0], 'capabilities': self.capabilities, 'serverInfo': self.info, 'instructions': INSTRUCTIONS}
        modern = self._is_modern(params.get('_meta'))
        if method == 'server/discover':
            result = {'supportedVersions': [*MODERN, *LEGACY], 'capabilities': self.capabilities, 'instructions': INSTRUCTIONS}
        elif method == 'tools/list':
            result = {'tools': [{'name': spec['name'], 'description': spec['description'], 'inputSchema': spec['parameters'],
                                 'annotations': {'readOnlyHint': spec['read_only'], 'destructiveHint': False, 'openWorldHint': False}} for spec in self.service.specs()]}
        elif method == 'tools/call':
            result = self._call(params)
        elif method == 'prompts/list' and self.personas:
            result = {'prompts': [{'name': persona['name'], 'title': persona['title'], 'description': f'Talk with a {persona["title"]} that uses PoI memory'} for persona in self.personas.all()]}
        elif method == 'prompts/get' and self.personas:
            try:
                persona = self.personas.get(params.get('name'))
            except ValueError as error:
                raise RpcError(INVALID_PARAMS, str(error)) from None
            text = f'For the rest of this conversation, take this role.\n\n{persona["instructions"]}\n\n{RULES}'
            result = {'description': persona['title'], 'messages': [{'role': 'user', 'content': {'type': 'text', 'text': text}}]}
        elif method == 'ping' and not modern:
            result = {}
        else:
            raise RpcError(NO_METHOD, f'unknown method: {method}')
        if modern:
            result.update(resultType='complete', _meta={META + 'serverInfo': self.info})
            if method in ('server/discover', 'tools/list', 'prompts/list'):
                result.update(ttlMs=3600000, cacheScope='private')
        return result

    @staticmethod
    def _is_modern(meta):
        if not isinstance(meta, dict) or META + 'protocolVersion' not in meta:
            return False
        asked = meta[META + 'protocolVersion']
        if asked not in MODERN:
            raise RpcError(UNSUPPORTED_VERSION, 'Unsupported protocol version', {'supported': [*MODERN, *LEGACY], 'requested': asked})
        if not isinstance(meta.get(META + 'clientCapabilities'), dict):
            raise RpcError(INVALID_PARAMS, f'_meta needs {META}clientCapabilities')
        return True

    def _call(self, params):
        try:
            return {'content': [{'type': 'text', 'text': to_json(self.service.call(params.get('name'), params.get('arguments', {})))}], 'isError': False}
        except KeyError:
            raise RpcError(INVALID_PARAMS, f'unknown tool: {params.get("name")}') from None
        except (ValueError, OSError, OllamaError, sqlite3.Error) as error:  # the model can read this and correct its call
            return {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}

    def serve(self, source=None, sink=None):
        # Binary streams: Windows text mode would rewrite newlines and may not be UTF-8.
        source, sink = source or sys.stdin.buffer, sink or sys.stdout.buffer
        while line := source.readline(LINE_LIMIT + 1):
            if len(line) > LINE_LIMIT:
                while line and not line.endswith(b'\n'):
                    line = source.readline(LINE_LIMIT)
                response = self._error(None, RpcError(INVALID_REQUEST, 'message longer than 1 MiB'))
            elif not line.strip():
                continue
            else:
                try:
                    message = json.loads(line)
                except (ValueError, RecursionError):
                    response = self._error(None, RpcError(PARSE_ERROR, 'invalid JSON'))
                else:
                    response = self.handle(message)
            if response is not None:
                sink.write(json.dumps(response, ensure_ascii=True, separators=(',', ':')).encode('ascii') + b'\n')
                sink.flush()
