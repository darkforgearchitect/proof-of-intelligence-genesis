"""Use, serve and observe PoI memory from the command line.

`serve` is a Model Context Protocol server for AI tools. The other commands print JSON.
"""
from __future__ import annotations
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from .mcp_server import McpServer
from .memory_service import MemoryService
from .observer import Observer
from .semantic_index import EmbeddingError, OllamaEmbedder


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m poi_node.memory_cli', description='PoI persistent memory')
    parser.add_argument('--state', default='private-poi-state', help='state directory (keep outside Git)')
    parser.add_argument('--namespace', default='default', help='the only memories this tool can see')
    parser.add_argument('--agent', default='assistant', help='name recorded on notes and messages')
    parser.add_argument('--embed-model', help='Ollama embedding model for search by meaning, e.g. all-minilm')
    parser.add_argument('--ollama-url', default='http://127.0.0.1:11434')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('serve', help='run as an MCP server over stdio').add_argument('--read-only', action='store_true', help='hide the tools that save anything')
    commands.add_parser('search').add_argument('question')
    commands.add_parser('recall').add_argument('subject')
    remember = commands.add_parser('remember')
    remember.add_argument('subject')
    remember.add_argument('text')
    commands.add_parser('propose').add_argument('note_id', type=int)
    send = commands.add_parser('send')
    send.add_argument('to')
    send.add_argument('text')
    send.add_argument('--reply-to', type=int)
    commands.add_parser('inbox').add_argument('--include-read', action='store_true')
    commands.add_parser('index', help='build the meaning index for this namespace now')
    review = commands.add_parser('review', help='record a person\'s decision about a note')
    review.add_argument('note_id', type=int)
    review.add_argument('decision', choices=('supported', 'contested', 'retracted'))
    review.add_argument('--reviewer', required=True)
    review.add_argument('--why', required=True)
    review.add_argument('--source', help='what you checked; required for "supported"')
    observe = commands.add_parser('observe', help='check every namespace for things that need a person')
    observe.add_argument('--watch', type=int, metavar='SECONDS', help='repeat until Ctrl+C')
    dismiss = commands.add_parser('dismiss', help='hide a finding until its facts change')
    dismiss.add_argument('finding_id', type=int)
    dismiss.add_argument('--reason', required=True)
    return parser


def show(value):
    print(json.dumps(value, indent=2), flush=True)  # ASCII: Windows consoles may not be UTF-8


def observe(args):
    with Observer(args.state) as observer:
        if args.command == 'dismiss':
            observer.dismiss(args.finding_id, args.reason)
            return {'dismissed': args.finding_id}
        if args.watch is None:
            return {**observer.scan(), 'findings': observer.findings()}
        shown = None
        while True:
            result = {**observer.scan(), 'findings': observer.findings()}
            current = ([item['id'] for item in result['findings']], result['errors'])
            if current != shown:  # stay quiet until something changes
                show(result)
                shown = current
            time.sleep(max(5, args.watch))


def review(service, args):
    if service.notes.note(service.namespace, args.note_id) is None:
        raise ValueError(f'no note {args.note_id} in this namespace')
    if args.source:
        service.notes.attach_evidence(args.note_id, args.source, args.why, 'contradicts' if args.decision == 'retracted' else 'supports')
    service.notes.review(args.note_id, args.reviewer, args.decision, args.why)
    return {'note_id': args.note_id, 'status': args.decision}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command in ('observe', 'dismiss'):
            if not Path(args.state).is_dir():
                raise ValueError(f'no state directory at {args.state}')
            show(observe(args))
            return 0
        embedder = OllamaEmbedder(args.embed_model, args.ollama_url) if args.embed_model else None
        with MemoryService(args.state, args.namespace, args.agent, embedder, getattr(args, 'read_only', False)) as service:
            if args.command == 'serve':
                McpServer(service).serve()
                return 0
            show({'search': lambda: service.search(args.question), 'recall': lambda: service.recall(args.subject),
                  'remember': lambda: service.remember(args.subject, args.text), 'propose': lambda: service.propose(args.note_id),
                  'send': lambda: service.send(args.to, args.text, args.reply_to), 'inbox': lambda: service.inbox(args.include_read),
                  'index': service.build_index, 'review': lambda: review(service, args)}[args.command]())
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error, EmbeddingError) as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
