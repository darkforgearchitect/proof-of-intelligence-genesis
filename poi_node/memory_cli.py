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
from . import library
from .conversation import converse
from .mcp_server import McpServer
from .memory_service import MemoryService
from .observer import Observer
from .ollama import CONTEXT, DEFAULT_URL, Ollama, OllamaError
from .perception import Perception
from .personas import Personas
from .semantic_index import OllamaEmbedder


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m poi_node.memory_cli', description='PoI persistent memory')
    parser.add_argument('--state', default='private-poi-state', help='state directory (keep outside Git)')
    parser.add_argument('--namespace', default='default', help='the only memories this tool can see')
    parser.add_argument('--agent', default='assistant', help='name recorded on notes and messages')
    parser.add_argument('--embed-model', help='Ollama embedding model for search by meaning, e.g. all-minilm')
    parser.add_argument('--vision-model', help='Ollama model that describes images, e.g. gemma4:e2b')
    parser.add_argument('--speech-model', help='Ollama model that transcribes speech, e.g. gemma4:e2b')
    parser.add_argument('--context', type=int, default=CONTEXT, help='tokens a model can see at once (default %(default)s)')
    parser.add_argument('--ollama-url', default=DEFAULT_URL)
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve', help='run as an MCP server over stdio')
    serve.add_argument('--read-only', action='store_true', help='hide the tools that save anything')
    serve.add_argument('--media', help='the only folder from which tools may read images and recordings')
    serve.add_argument('--allow-code-check', action='store_true', help='let tools compile code they send with the compilers on this computer')
    serve.add_argument('--allow-simulation', action='store_true', help='let tools run simulations on this computer')
    serve.add_argument('--allow-tools', action='store_true', help='let tools run programs of the workshop that are built in or that you accepted. They run with your rights, not in a sandbox')
    serve.add_argument('--allow-workspaces', action='store_true', help='let tools read and write files in the folders you opened with "dev workspace add"')
    serve.add_argument('--allow-stations', metavar='FOLDER', help='let tools make workstations: new project folders below this one, which they may then read and write')
    serve.add_argument('--allow-commands', action='store_true', help='with --allow-stations, let tools run the fixed commands of a workstation, such as its tests. They run with your rights, not in a sandbox')
    serve.add_argument('--allow-market', action='store_true', help='let tools ask CoinGecko what the crypto market shows now')
    commands.add_parser('add-image', help='describe a PNG, JPEG or WebP image and save it as a note').add_argument('file')
    commands.add_parser('add-audio', help='transcribe a WAV recording and save it as notes').add_argument('file')
    chat = commands.add_parser('chat', help='talk with a local Ollama model that uses this memory')
    chat.add_argument('message', nargs='?', help='leave out for a conversation')
    chat.add_argument('--chat-model', required=True, help='e.g. gemma4:e2b')
    chat.add_argument('--persona', default='assistant', help='see the personas command')
    chat.add_argument('--allow-simulation', action='store_true', help='let the model run simulations on this computer')
    personas = commands.add_parser('personas', help='list the roles the chat model can take, or save your own')
    personas.add_argument('--save', metavar='TITLE')
    personas.add_argument('--instructions', help='who the model should be; needed with --save')
    personas.add_argument('--remove', metavar='NAME')
    learn = commands.add_parser('learn', help='fill memory with sourced knowledge on a topic')
    learn.add_argument('topic', nargs='?', help=f'built in: {", ".join(library.names())}; or the path of your own topic file. Leave out to list areas')
    learn.add_argument('--area', help='only this area')
    learn.add_argument('--papers', type=int, default=0, metavar='N', help='also fetch up to N more papers per area from OpenAlex (needs internet)')
    learn.add_argument('--chat-model', help='local Ollama model that judges what kind of evidence each fetched paper gives')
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


def chat(service, args):
    with Personas(args.state) as personas:
        persona = personas.find(args.persona) or personas.get(args.persona)
        ollama, history = Ollama(args.ollama_url, 600, args.context), []
        if args.message:
            show(converse(service, ollama, args.chat_model, persona, [], args.message))
            return
        print(f'Talking with your {persona["title"]}. "/persona NAME" changes role, "/quit" ends.')
        while True:
            try:
                text = input('\nYou: ').strip()
            except EOFError:
                return
            if text == '/quit':
                return
            if text.startswith('/persona'):
                found = personas.find(text[8:])
                persona = found or persona
                print(f'Now your {persona["title"]}.' if found else 'Personas: ' + ', '.join(item['name'] for item in personas.all()))
                continue
            if not text:
                continue
            try:
                answer = converse(service, ollama, args.chat_model, persona, history, text)
            except (OllamaError, ValueError) as error:
                print(f'Error: {error}')
                continue
            for call in answer['used']:
                print(f'[{call["tool"]}{"" if call["ok"] else " failed"}]')
            print(f'{persona["title"]}: {answer["reply"]}')
            history += [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': answer['reply']}]


def learn(service, args):
    if not args.topic:
        return {name: {area['id']: area['title'] for area in library.load(name)['areas']} for name in library.names()}
    if not 0 <= args.papers <= 50:
        raise ValueError('--papers must be 0 to 50')
    ollama = Ollama(args.ollama_url, 600, args.context) if args.chat_model else None
    return library.learn(service, library.load(args.topic), args.area, args.papers, ollama, args.chat_model)


def personas(args):
    with Personas(args.state) as store:
        if args.save:
            store.save(args.save, args.instructions or '')
        if args.remove:
            store.remove(args.remove)
        return {'personas': store.all()}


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
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(errors='replace')  # a console font may lack a character the model uses
        if args.command == 'personas':
            show(personas(args))
            return 0
        if args.command in ('observe', 'dismiss'):
            if not Path(args.state).is_dir():
                raise ValueError(f'no state directory at {args.state}')
            show(observe(args))
            return 0
        embedder = OllamaEmbedder(args.embed_model, args.ollama_url) if args.embed_model else None
        media = getattr(args, 'media', None)
        if media and not Path(media).is_dir():
            raise ValueError(f'no media folder at {media}')
        perception = Perception(args.vision_model, args.speech_model, args.ollama_url, context=args.context)
        with MemoryService(args.state, args.namespace, args.agent, embedder, getattr(args, 'read_only', False), perception, media, getattr(args, 'allow_code_check', False), getattr(args, 'allow_simulation', False),
                           getattr(args, 'allow_tools', False), getattr(args, 'allow_workspaces', False), getattr(args, 'allow_stations', None), getattr(args, 'allow_commands', False), getattr(args, 'allow_market', False)) as service:
            if args.command == 'serve':
                if args.agent == 'user':
                    raise ValueError('choose another --agent name: "user" is you')
                McpServer(service, service.personas).serve()
                return 0
            if args.command == 'learn':
                show(learn(service, args))
                return 0
            if args.command == 'chat':
                chat(service, args)
                return 0
            show({'search': lambda: service.search(args.question), 'recall': lambda: service.recall(args.subject),
                  'remember': lambda: service.remember(args.subject, args.text), 'propose': lambda: service.propose(args.note_id),
                  'send': lambda: service.send(args.to, args.text, args.reply_to), 'inbox': lambda: service.inbox(args.include_read),
                  'add-image': lambda: service.save_image(Path(args.file).read_bytes(), Path(args.file).name),
                  'add-audio': lambda: service.save_audio(Path(args.file).read_bytes(), Path(args.file).name),
                  'index': service.build_index, 'review': lambda: review(service, args)}[args.command]())
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error, OllamaError, library.LibraryError) as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
