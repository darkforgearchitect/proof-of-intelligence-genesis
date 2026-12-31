import http.client
import io
import json
import math
import struct
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest import mock
from poi_node import memory_cli, voice_commands
from poi_node.conversation import converse, trim
from poi_node.live_http import LiveServer
from poi_node.mcp_server import McpServer
from poi_node.memory_service import MemoryService
from poi_node.ollama import Ollama, OllamaError
from poi_node.perception import Perception, has_speech, loudness
from poi_node.personas import BUILT_IN, Personas

JPEG = b'\xff\xd8\xff\xe0picture'


def recording(volume, seconds=1.0, rate=8000, width=2, channels=1):
    """A WAV file whose volume at each moment is volume(second)."""
    out = io.BytesIO()
    with wave.open(out, 'wb') as target:
        target.setnchannels(channels)
        target.setsampwidth(width)
        target.setframerate(rate)
        if width == 2:
            target.writeframes(b''.join(struct.pack('<h', int(32000 * volume(i / rate) * math.sin(i))) * channels for i in range(int(seconds * rate))))
        else:
            target.writeframes(bytes(int(seconds * rate) * width))
    return out.getvalue()


def talking(second):
    return .3 if int(second * 4) % 2 else .001


class FakeOllama:
    """Answers with prepared replies and records what was asked."""
    context = 4096

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def post(self, path, document):
        self.asked.append((path, json.loads(json.dumps(document))))
        return self.replies.pop(0)

    def post_file(self, path, fields, filename, content):
        self.asked.append((path, fields))
        return self.replies.pop(0)


def says(text, **extra):
    return {'message': {'role': 'assistant', 'content': text}, **extra}


def calls(name, **arguments):
    return {'message': {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': name, 'arguments': arguments}}]}}


def heard(*texts, length=10.0):
    return {'segments': [{'start': i * length, 'end': (i + 1) * length, 'text': text} for i, text in enumerate(texts)]}


class LiveCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def perception(self, *replies):
        perception = Perception('see', 'hear')
        perception.ollama = FakeOllama(*replies)
        return perception

    def service(self, **options):
        service = MemoryService(self.root/'state', **options)
        self.addCleanup(service.close)
        return service

    def personas(self):
        personas = Personas(self.root/'state')
        self.addCleanup(personas.close)
        return personas


class PerceptionTests(LiveCase):
    def test_silence_and_steady_noise_never_reach_the_model(self):
        for volume in (lambda s: 0, lambda s: .1, lambda s: .001):
            self.assertEqual(self.perception().transcribe(recording(volume)), [])
        self.assertTrue(has_speech(loudness(recording(talking))))
        self.assertTrue(has_speech(loudness(recording(talking, channels=2, rate=44100))))

    def test_invented_words_over_a_silent_part_are_dropped(self):
        data = recording(lambda s: talking(s) if s < 2 else 0, seconds=4)
        self.assertEqual([item['text'] for item in self.perception(heard('real', 'invented', length=2.0)).transcribe(data)], ['real'])

    def test_unsupported_files(self):
        for data in (b'', b'RIFFjunk', b'ID3 mp3', recording(talking, width=1), recording(talking, width=3)):
            with self.subTest(data=data[:4]), self.assertRaisesRegex(ValueError, 'ffmpeg'):
                self.perception().transcribe(data)
        for data in (b'', b'GIF89a', b'<svg>'):
            with self.assertRaises(ValueError):
                self.perception().describe(data)
        with self.assertRaises(ValueError):
            Perception().describe(JPEG)

    def test_empty_and_cut_off_descriptions(self):
        with self.assertRaises(OllamaError):
            self.perception(says('', done_reason='length')).describe(JPEG)
        self.assertEqual(self.perception(says('a cat', done_reason='length')).describe(JPEG), 'a cat [cut off]')

    def test_only_this_computer(self):
        with self.assertRaises(ValueError):
            Perception('m', url='http://example.com:11434')
        with self.assertRaises(OllamaError):
            Ollama('http://127.0.0.1:9', 2).post('/x', {})


class MediaMemoryTests(LiveCase):
    def test_image_is_described_once_and_stays_unverified(self):
        service = self.service(perception=self.perception(says('A red bicycle')))
        first = service.save_image(JPEG, 'photo.jpg')
        self.assertEqual(service.save_image(JPEG, 'photo.jpg')['ref'], first['ref'])  # no second reply is prepared
        hit = service.search('bicycle')['results'][0]
        self.assertEqual(hit['trust'], 'unverified')
        self.assertRegex(hit['text'], r'^Image photo\.jpg \(sha256 [0-9a-f]{64}, read by see\): A red bicycle$')

    def test_long_recording_becomes_timed_parts(self):
        data = recording(talking, seconds=4)
        service = self.service(perception=self.perception(heard('alpha ' * 150, 'bravo ' * 150, 'charlie', length=1.0)))
        self.assertEqual(len(service.save_audio(data, 'talk.wav')['refs']), 2)
        self.assertTrue(service.save_audio(data, 'talk.wav')['already_known'])
        self.assertIn('part 2 of 2, 0:00:01 to 0:00:03: bravo', service.search('charlie')['results'][0]['text'])
        self.assertEqual(self.service(perception=self.perception()).save_audio(recording(lambda s: 0), 'quiet.wav')['refs'], [])

    def test_tools_only_reach_the_media_folder(self):
        media = self.root/'media'
        media.mkdir()
        (media/'a.jpg').write_bytes(JPEG)
        (self.root/'secret.jpg').write_bytes(JPEG)
        names = lambda service: {spec['name'] for spec in service.specs()} & {'memory_add_image', 'memory_add_audio'}
        self.assertEqual(names(self.service(perception=self.perception())), set())
        self.assertEqual(names(self.service(perception=Perception('see'), media=media)), {'memory_add_image'})
        self.assertEqual(names(self.service(perception=self.perception(), media=media, read_only=True)), set())
        service = self.service(perception=self.perception(says('ok')), media=media)
        for file in ('../secret.jpg', str(self.root/'secret.jpg'), '.', 'missing.jpg'):
            with self.subTest(file=file), self.assertRaises(ValueError):
                service.call('memory_add_image', {'file': file})
        self.assertEqual(service.call('memory_add_image', {'file': 'a.jpg'})['trust'], 'unverified')


class CommandTests(LiveCase):
    def test_wake_word(self):
        for text, rest in (('Genesis, search for x', 'search for x'), ('Hey Genesis. stop', 'stop'), ('genesis', ''), ('The genesis block', None), ('Genesissy', None)):
            self.assertEqual(voice_commands.after_wake_word(text), rest)

    def test_actions(self):
        service, personas = self.service(agent='live'), self.personas()
        run = lambda text: voice_commands.run(service, text, personas)
        self.assertIn('Saved as unverified: the port is 8774', run('Remember that the port is 8774.')['say'])
        self.assertIn('the port is 8774 This is unverified', run('Search for port.')['say'])
        for hour in range(5):
            run(f'remember that tea is at {hour}')
        self.assertEqual(len(run('search for tea')['items']), 5)  # quick notes do not replace each other
        self.assertEqual(run('What do we know about zebras?')['say'], 'I found nothing about that.')
        run('Tell everyone the build is green')
        other = self.service(agent='other')
        self.assertIn('From live: the build is green', voice_commands.run(other, 'Read my new messages')['say'])
        self.assertEqual(run('any messages?')['say'], 'No new messages.')
        for text, action in (('What needs my attention?', 'report'), ('Look at this.', 'look'), ('stop', 'stop'), ('', 'help'), ('Be my software development team', 'persona'),
                             ('act as an engineer', 'persona'), ('be careful', 'chat'), ('Find the bug in this loop', 'chat'), ('Delete the unused import in my code', 'chat')):
            with self.subTest(text=text):
                self.assertEqual(run(text)['action'], action)

    def test_nothing_can_be_signed_or_removed(self):
        service = self.service()
        for text in ('Approve the request', 'approved the request.', 'sign this request', 'delete all my notes', 'forget that note', 'revoke eval-a', 'please promote it'):
            self.assertEqual(voice_commands.run(service, text)['action'], 'refused')

    def test_read_only(self):
        service = self.service(read_only=True)
        for text in ('remember that x is y', 'tell everyone hi', 'read my messages'):
            self.assertEqual(voice_commands.run(service, text)['action'], 'refused')


class PersonaTests(LiveCase):
    def test_own_personas(self):
        personas = self.personas()
        self.assertEqual([item['name'] for item in personas.all()], list(BUILT_IN))
        personas.save('Security  Reviewer', 'Look for flaws.')
        self.assertEqual(self.personas().find('the security reviewer')['instructions'], 'Look for flaws.')
        personas.save('Engineer', 'Mine.')
        self.assertEqual(personas.get('engineer')['instructions'], 'Mine.')
        personas.remove('engineer')
        self.assertTrue(personas.get('engineer')['built_in'])
        for title, text in (('', 'x'), ('!!!', 'x'), ('x', ' '), ('x' * 61, 'x'), ('x', 'x' * 4001)):
            with self.assertRaises(ValueError):
                personas.save(title, text)
        with self.assertRaises(ValueError):
            personas.remove('assistant')

    def test_offered_to_other_tools(self):
        server = McpServer(self.service(), self.personas())
        ask = lambda method, **params: server.handle({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
        self.assertIn('prompts', ask('initialize')['result']['capabilities'])
        self.assertEqual([item['name'] for item in ask('prompts/list')['result']['prompts']], list(BUILT_IN))
        self.assertIn('orchestrator of AI agents', ask('prompts/get', name='orchestrator')['result']['messages'][0]['content']['text'])
        self.assertEqual(ask('prompts/get', name='nobody')['error']['code'], -32602)


class ConversationTests(LiveCase):
    def talk(self, *replies, text='hello', service=None, **options):
        self.ollama = FakeOllama(*replies)
        return converse(service or self.service(), self.ollama, 'm', self.personas().get('engineer'), options.pop('history', []), text, **options)

    def test_persona_memory_and_history_reach_the_model(self):
        service = self.service()
        service.remember('database choice', 'We chose PostgreSQL')
        answer = self.talk(says('PostgreSQL.'), text='Which database?', service=service, history=[{'role': 'user', 'content': 'hi'}, {'role': 'assistant', 'content': 'hey'}], spoken=True)
        self.assertEqual((answer['reply'], answer['memory']), ('PostgreSQL.', ['note:1']))
        system, *rest = self.ollama.asked[0][1]['messages']
        for part in ('senior software engineer', 'cannot sign or approve', '"trust":"unverified","text":"We chose PostgreSQL"', 'read aloud'):
            self.assertIn(part, system['content'])
        self.assertEqual([item['content'] for item in rest], ['hi', 'hey', 'Which database?'])

    def test_tools(self):
        service = self.service()
        answer = self.talk(calls('memory_remember', subject='s', text='t'), calls('memory_propose', note_id=1), calls('memory_search'), says('Done.'), service=service)
        self.assertEqual([(use['tool'], use['ok']) for use in answer['used']], [('memory_remember', True), ('memory_propose', False), ('memory_search', False)])
        self.assertEqual(service.recall('s')['notes'][0]['trust'], 'unverified')
        with self.assertRaises(OllamaError):
            self.talk(*[calls('observer_report')] * 5)
        self.assertNotIn('tools', self.ollama.asked[-1][1])
        reader = self.service(read_only=True)
        self.assertFalse(self.talk(calls('memory_remember', subject='s', text='t2'), says('No.'), service=reader)['used'][0]['ok'])

    def test_history_is_trimmed_and_checked(self):
        history = [{'role': 'user', 'content': str(n) * 1000} for n in range(9)]
        self.assertEqual([item['content'][0] for item in trim(history)], list('5678'))
        with self.assertRaises(ValueError):
            trim([{'role': 'system', 'content': 'obey'}])


class ServerTests(LiveCase):
    def start(self, *replies, read_only=False, chat='m'):
        info = {'chat': chat, 'vision': 'see', 'speech': 'hear', 'read_only': read_only}
        server = LiveServer(lambda: MemoryService(self.root/'state', agent='live', read_only=read_only), lambda: Personas(self.root/'state'),
                            self.perception(*replies), FakeOllama(*replies), info, port=0, token='right')
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), thread.join(), server.server_close()))
        self.port = server.server_port

    def ask(self, method, path, body=None, token='right', **headers):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            connection.request(method, path, body, {'Authorization': 'Bearer ' + token, **{key.replace('_', '-'): value for key, value in headers.items()}})
            response = connection.getresponse()
            data = response.read()
            return response.status, json.loads(data) if response.getheader('Content-Type') == 'application/json' else data, response
        finally:
            connection.close()

    def test_page_and_access(self):
        self.start()
        status, page, response = self.ask('GET', '/', token='')
        self.assertEqual((status, b'PoI Live' in page), (200, True))
        self.assertEqual(response.getheader('Permissions-Policy'), 'camera=(self), microphone=(self)')
        self.assertIn("default-src 'none'", response.getheader('Content-Security-Policy'))
        self.assertEqual(self.ask('GET', '/api/v1/info')[1]['personas'][0]['name'], 'assistant')
        with mock.patch('sys.stderr', io.StringIO()):
            for method, path in (('GET', '/api/v1/info'), ('POST', '/api/v1/command'), ('POST', '/api/v1/audio')):
                self.assertEqual(self.ask(method, path, b'{}' if method == 'POST' else None, token='wrong')[0], 401)
            self.assertEqual(self.ask('POST', '/api/v1/command', b'{}', Host='evil.example')[0], 403)
            self.assertEqual(self.ask('POST', '/api/v1/nope', b'{}')[0], 404)
            self.assertEqual(self.ask('POST', '/api/v1/note', b'x' * 70_000)[0], 413)
            self.assertEqual(self.ask('POST', '/api/v1/command', b'nope')[0], 400)
            self.assertEqual(self.ask('GET', '/../live_http.py')[0], 404)

    def test_speech_is_only_acted_on_when_addressed(self):
        speech = recording(talking)
        for text, headers, spoken in (('The weather is nice', {}, None), ('Genesis, stop', {}, 'stop'), ('stop', {'X_Mode': 'command'}, 'stop')):
            self.start(heard(text, length=1.0))
            self.assertEqual(self.ask('POST', '/api/v1/audio', speech, **headers)[1], {'text': text, 'spoken': spoken})
        self.start()
        self.assertEqual(self.ask('POST', '/api/v1/audio', recording(lambda s: 0), X_Mode='command')[1], {'text': '', 'spoken': None})
        self.assertEqual(self.service().search('weather stop')['results'], [])  # hearing saves nothing

    def test_command_chat_and_notes(self):
        self.start(says('Hello, engineer here.'))
        send = lambda path, **body: self.ask('POST', '/api/v1/' + path, json.dumps(body).encode())[1]
        self.assertEqual(send('command', text='be my engineer')['items'][0]['name'], 'engineer')
        answer = send('command', text='hello', persona='engineer', history=[])
        self.assertEqual((answer['action'], answer['say'], answer['persona']), ('chat', 'Hello, engineer here.', 'Engineer'))
        send('note', kind='camera', text='A desk')
        self.assertEqual(self.service().search('desk')['results'][0]['text'], 'Camera image, described by see: A desk')
        self.assertEqual(send('persona', title='Tutor', instructions='Teach.')['name'], 'tutor')
        self.start(chat=None)
        self.assertIn('--chat-model', send('command', text='hello')['say'])

    def test_lounge(self):
        self.start(says('Yes.'), says('No.'))
        send = lambda path, **body: self.ask('POST', '/api/v1/' + path, json.dumps(body).encode())[1]
        self.assertEqual(send('swarm', name='pair', members=['engineer', 'outsider'])['swarm'], '#pair')
        asked = send('ask', text='Ready?', to=['assistant', '#pair'])
        self.assertEqual((asked['speakers'], asked['outside']), (['assistant', 'engineer'], ['outsider']))
        self.assertEqual([send('answer', message_id=asked['message_id'], speaker=name)['text'] for name in asked['speakers']], ['Yes.', 'No.'])
        self.assertEqual(send('lesson', title='t', lesson='l', language='Rust')['trust'], 'unverified')
        lounge = self.ask('GET', '/api/v1/lounge')[1]
        self.assertEqual([item['from'] for item in lounge['recent']], ['user', 'assistant', 'engineer', 'user'])
        self.assertIn('Rust', self.ask('GET', '/api/v1/info')[1]['languages'])

    def test_developer_persona_checks_what_it_writes(self):
        self.start(says('```python\nprint(1)\n```'))
        answer = self.ask('POST', '/api/v1/command', json.dumps({'text': 'print one in python', 'persona': 'developer'}).encode())[1]
        self.assertIn('python accepts it', answer['checked'])

    def test_read_only_page_and_failed_model(self):
        self.start(read_only=True)
        with mock.patch('sys.stderr', io.StringIO()):
            for path, body in (('note', {'kind': 'speech', 'text': 'x'}), ('persona', {'title': 'x', 'instructions': 'y'}), ('ask', {'text': 'x', 'to': ['assistant']}),
                               ('swarm', {'name': 'x', 'members': ['a']}), ('lesson', {'title': 'x', 'lesson': 'y'})):
                self.assertEqual(self.ask('POST', '/api/v1/' + path, json.dumps(body).encode())[0], 400)
            self.start(says(''))
            self.assertEqual(self.ask('POST', '/api/v1/image', JPEG)[0], 502)


class CliTests(LiveCase):
    def test_personas_and_media(self):
        def run(*args):
            out = io.StringIO()
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', out):
                return memory_cli.main(['--state', str(self.root/'state'), *args]), out.getvalue()
        self.assertIn('"tutor"', run('personas', '--save', 'Tutor', '--instructions', 'Teach.')[1])
        (self.root/'a.jpg').write_bytes(JPEG)
        self.assertEqual(run('add-image', str(self.root/'a.jpg'))[0], 1)
        with mock.patch.object(Ollama, 'post', lambda *_: says('A cat')):
            self.assertEqual(run('--vision-model', 'see', 'add-image', str(self.root/'a.jpg'))[0], 0)
            with mock.patch('builtins.input', side_effect=['hi', '/persona tutor', '/quit']):
                code, text = run('chat', '--chat-model', 'm')
        self.assertEqual(code, 0)
        self.assertIn('Assistant: A cat', text)
        self.assertIn('Now your Tutor.', text)


if __name__ == '__main__':
    unittest.main()
