"""Live camera, microphone and voice control in the browser. This computer only.

The browser captures sound and pictures and sends them here; local Ollama models read them. Nothing
is written to disk unless the person presses Save, gives a command that saves, or asks the chat model
to remember or send something.
"""
from __future__ import annotations
import argparse
import json
import sqlite3
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit
from . import voice_commands
from .conversation import converse, trim
from .developer import develop
from .local_http import LocalHandler, LocalServer, load_assets
from .lounge import USER, Lounge, summary
from .memory_service import MemoryService
from .ollama import CONTEXT, DEFAULT_URL, OllamaError
from .perception import Perception
from .personas import Personas
from .semantic_index import OllamaEmbedder
from .team import DEFAULT, Team
from .tuner import Steward, tuned

WEB = Path(__file__).resolve().parent/'live'
# Clips are at most 30 s; 16-bit stereo at 96 kHz fits.
LIMITS = {'/api/v1/image': 5 * 1024 * 1024, '/api/v1/audio': 12 * 1024 * 1024, '/api/v1/command': 128 * 1024, '/api/v1/persona': 32 * 1024, '/api/v1/note': 64 * 1024,
          '/api/v1/ask': 64 * 1024, '/api/v1/answer': 1024, '/api/v1/swarm': 4096, '/api/v1/lesson': 32 * 1024}


class LiveServer(LocalServer):
    def __init__(self, open_service, open_personas, perception, chat, info, port=8774, token=None):
        self.open_service, self.open_personas, self.perception, self.chat, self.info = open_service, open_personas, perception, chat, info
        self.steward = self.team = None
        super().__init__(Handler, load_assets(WEB), port, token)

    def voice(self, agent):
        """The client and model that speak for an agent."""
        return self.team.of(agent) if self.team else (self.chat, self.info['chat'])

    def look_after(self):
        """Fit the model's settings to the memory that is free now. Return a warning for the page, or ''."""
        if self.steward is None:
            return ''
        if self.team:
            return self.team.look()
        warning = self.steward.look() or ('Answers are much slower than when this model was tuned. Close heavy programs, or run "tune" again.' if self.steward.slow() else '')
        self.perception.ollama.context = self.chat.context
        return warning


class Handler(LocalHandler):
    timeout = 30
    extra_headers = {'Permissions-Policy': 'camera=(self), microphone=(self)'}

    def do_GET(self):
        if not self.local_host():
            return
        path = urlsplit(self.path).path
        if path == '/api/v1/info':
            if self.authorized():
                with self.server.open_service() as service:  # closed before the reply: a caller may delete or move the files next
                    document = {**self.server.info, 'personas': service.personas.all(), 'languages': [language['title'] for language in service.languages.all()]}
                self.reply_json(200, document)
            return
        if path == '/api/v1/lounge':
            if self.authorized():
                with self.server.open_service() as service:
                    document = service.lounge(60, everything=True)
                self.reply_json(200, document)
            return
        self.reply_asset(path)

    def do_POST(self):
        self.close_connection = True  # an early refusal leaves the body unread
        if not self.local_host() or not self.authorized():
            return
        path = urlsplit(self.path).path
        if path not in LIMITS:
            return self.reply_json(404, {'error': 'not found'})
        length = self.headers.get('Content-Length', '')
        if not length.isdecimal():
            return self.reply_json(411, {'error': 'length required'})
        if int(length) > LIMITS[path]:
            return self.reply_json(413, {'error': 'too large'})
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            return
        try:
            warning = self.server.look_after()
            self.reply_json(200, {**getattr(self, 'on_' + path.rpartition('/')[2])(body), **({'warning': warning} if warning else {})})
        except OllamaError as error:
            self.reply_json(502, {'error': str(error)})
        except (ValueError, KeyError, TypeError) as error:
            self.reply_json(400, {'error': str(error)})
        except sqlite3.Error as error:
            print(f'poi-live: {error}', file=sys.stderr)
            self.reply_json(500, {'error': 'memory could not be used'})

    def on_image(self, body):
        return {'text': self.server.perception.describe(body)}

    def on_audio(self, body):
        """Transcribe one clip. `spoken` is what was addressed to PoI: a held button, or the wake word."""
        text = ' '.join(segment['text'] for segment in self.server.perception.transcribe(body))
        spoken = voice_commands.after_wake_word(text)
        if spoken is None and self.headers.get('X-Mode') == 'command':
            spoken = text
        return {'text': text, 'spoken': spoken if text else None}

    def on_command(self, body):
        """Carry out a typed or spoken command, or answer in the chosen persona."""
        request = json.loads(body)
        with self.server.open_service() as service, self.server.open_personas() as personas:
            command = voice_commands.run(service, request['text'], personas)
            if command['action'] != 'chat':
                return command
            if self.server.info['chat'] is None:
                return {**command, 'say': 'That is not a command. To have a conversation, start PoI Live with --chat-model or --team.'}
            persona = personas.get(request.get('persona', 'assistant'))
            chat, model = self.server.voice(persona['name'])
            if persona['name'] == 'developer':
                language = service.languages.mentioned(request['text'])
                done = develop(service, service.languages, chat, model, request['text'], language and language['name'], transcript=trim(request.get('history', []), chat.context // 2), instructions=persona['instructions'])
                return {**command, 'say': done['reply'], 'persona': persona['title'], 'used': [], 'memory': done['used'], **({'checked': summary(done['report'])} if done['report'] else {})}
            answer = converse(service, chat, model, persona, request.get('history', []), request['text'], request.get('spoken') is True)
            return {**command, 'say': answer['reply'], 'persona': persona['title'], 'used': answer['used'], 'memory': answer['memory']}

    def _lounge(self, service):
        if self.server.info['chat'] is None:
            raise ValueError('to talk with agents, start PoI Live with --chat-model or --team')
        return Lounge(service, self.server.chat, self.server.info['chat'], self.server.team)

    def on_ask(self, body):
        """Post a message to agents and swarms. The page then asks each speaker in turn, so answers appear one by one."""
        request = json.loads(body)
        with self.server.open_service() as service:
            return self._lounge(service).ask(request['text'], request['to'], request.get('thread'))

    def on_answer(self, body):
        request = json.loads(body)
        with self.server.open_service() as service:
            return self._lounge(service).answer(request['message_id'], request['speaker'])

    def on_swarm(self, body):
        request = json.loads(body)
        with self.server.open_service() as service:
            if service.read_only:
                raise ValueError('this page is read-only')
            return service.save_swarm(request['name'], request['members'])

    def on_lesson(self, body):
        request = json.loads(body)
        with self.server.open_service() as service:
            if service.read_only:
                raise ValueError('this page is read-only')
            return service.speaking_as(USER).lesson_share(request['title'], request['lesson'], request.get('language') or None)

    def on_persona(self, body):
        if self.server.info['read_only']:
            raise ValueError('this page is read-only')
        request = json.loads(body)
        with self.server.open_personas() as personas:
            saved = personas.save(request['title'], request['instructions'])
            return {'name': saved['name'], 'personas': personas.all()}

    def on_note(self, body):
        """Save something the page is showing. The source line says a model produced it."""
        note = json.loads(body)
        kinds = {'camera': ('camera', f'Camera image, described by {self.server.perception.vision_model}'),
                 'speech': ('transcript', f'Live speech, transcribed by {self.server.perception.speech_model}')}
        subject, origin = kinds[note['kind']]
        with self.server.open_service() as service:
            if service.read_only:
                raise ValueError('this page is read-only')
            return service.call('memory_remember', {'subject': voice_commands.new_subject(subject), 'text': f'{origin}: {note["text"]}'})


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m poi_node.live_http', description='Live camera, microphone and voice control (this computer only)')
    parser.add_argument('--state', default='private-poi-state', help='state directory')
    parser.add_argument('--namespace', default='default')
    parser.add_argument('--agent', default='live', help='name recorded on notes and messages')
    parser.add_argument('--chat-model', help='Ollama model that talks with you, e.g. gemma4:e2b')
    parser.add_argument('--team', action='store_true', help='let each agent talk with the model it was given (see: poi_node.dev team)')
    parser.add_argument('--vision-model', help='Ollama model for the camera, e.g. gemma4:e2b')
    parser.add_argument('--speech-model', help='Ollama model for the microphone, e.g. gemma4:e2b')
    parser.add_argument('--embed-model', help='Ollama model for search by meaning')
    parser.add_argument('--context', type=int, help=f'tokens a model can see at once (default: tuned, else {CONTEXT})')
    parser.add_argument('--ollama-url', default=DEFAULT_URL)
    parser.add_argument('--read-only', action='store_true', help='allow nothing to be saved')
    parser.add_argument('--port', type=int, default=8774)
    parser.add_argument('--open', action='store_true', help='open the page in your browser')
    args = parser.parse_args(argv)
    try:
        if args.team and args.chat_model:
            raise ValueError('use --team or --chat-model, not both')
        team = Team(args.state, args.ollama_url, args.context, speech=bool(args.speech_model), say=lambda text: print(text, flush=True)) if args.team else None
        chat_model = team.model_of(DEFAULT) if team else args.chat_model
        if team and not chat_model:
            raise ValueError('give the agents a model first: python -m poi_node.dev team default --model NAME')
        chat, _ = tuned(args.state, chat_model, args.context, args.ollama_url, speech=bool(args.speech_model))
        perception = Perception(args.vision_model, args.speech_model, args.ollama_url, context=chat.context)
        perception.ollama.options = chat.options
        embedder = OllamaEmbedder(args.embed_model, args.ollama_url) if args.embed_model else None

        def open_service():  # one per request, because SQLite connections belong to one thread
            return MemoryService(args.state, args.namespace, args.agent, embedder, args.read_only)
        def open_personas():
            return Personas(args.state)
        for opened in (open_service(), open_personas()):  # report a bad name or folder now
            opened.close()
        info = {'chat': chat_model, 'vision': args.vision_model, 'speech': args.speech_model, 'namespace': args.namespace, 'agent': args.agent,
                'read_only': args.read_only, 'wake_word': voice_commands.WAKE, 'help': voice_commands.HELP}
        server = LiveServer(open_service, open_personas, perception, chat, info, args.port)
        server.team = team
        if chat_model:
            server.steward = Steward(args.state, chat, chat_model, fixed=bool(args.context or args.speech_model), say=lambda text: print(text, flush=True))
    except (OSError, OverflowError, ValueError, sqlite3.Error) as error:
        print(f'Cannot start: {error}', file=sys.stderr)
        return 1
    with server:
        print(f'PoI Live: {server.url}\nThe link contains this run\'s access token. Press Ctrl+C to stop.', flush=True)
        if args.open:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
