"""Several local models: who speaks for whom, one in memory at a time, trials, and the rules of a project."""
import contextlib
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from poi_node import dev, live_http, project, team as teams, trial, tuner
from poi_node.conversation import converse
from poi_node.languages import Languages
from poi_node.lounge import Lounge
from poi_node.memory_service import MemoryService
from poi_node.ollama import Ollama, OllamaError, without_thinking

GB = 10**9
RUNS = 'import sys\nfrom itertools import groupby\nprint("".join(f"{len(list(same))}{letter}" for letter, same in groupby(sys.argv[1])))\n'
RANGES = ('import sys\nmerged = []\nfor start, end in sorted(tuple(map(int, line.split("-"))) for line in sys.argv[1].splitlines()):\n'
          '    if merged and start <= merged[-1][1]:\n        merged[-1][1] = max(end, merged[-1][1])\n    else:\n        merged.append([start, end])\nprint("\\n".join(f"{a}-{b}" for a, b in merged))\n')
ANSWERS = ('02:30', '16', 'UNKNOWN', '35 GB', 'copper\nriver\nwindow')


class FakeOllama:
    """A real HTTP server that behaves like Ollama with these models. `loaded` is what is in memory."""

    def __init__(self, models):
        self.models, self.loaded, self.log = models, ['words:latest'], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.answer(200, {'/api/tags': lambda: {'models': [{'name': name, 'size': model.get('size', GB), 'digest': model.get('digest', name), 'capabilities': model.get('capabilities', ['completion']),
                                                                    'details': {'quantization_level': model.get('bits', 'Q4_K_M'), 'parameter_size': '3B'}} for name, model in fake.models.items()]},
                                  '/api/ps': lambda: {'models': [{'name': name} for name in fake.loaded]}, '/api/version': lambda: {'version': '1.0'}}[self.path]())

            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                name = asked['model']
                if self.path == '/api/generate' and asked.get('keep_alive') == 0:
                    fake.log.append(('unload', name))
                    fake.loaded.remove(name)
                    return self.answer(200, {'done': True})
                fake.log.append(('ask', name))
                if name not in fake.loaded:
                    fake.loaded.append(name)
                model = fake.models[name]
                if asked.get('tools') and not model.get('tools', True):
                    return self.answer(400, {'error': f'{name} does not support tools'})
                reply = model['reply'](asked) if 'reply' in model else f'{name} says hello.'
                self.answer(200, {'message': {'role': 'assistant', **({'content': reply} if isinstance(reply, str) else reply)}, 'eval_count': 50, 'eval_duration': int(50 / model.get('speed', 10) * 1e9), 'prompt_eval_count': 500, 'prompt_eval_duration': 10**9})

            def answer(self, status, document):
                body = json.dumps(document).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                with contextlib.suppress(ConnectionError):  # a test stopped waiting
                    self.end_headers()
                    self.wfile.write(body)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def asked(self):
        return [name for what, name in self.log if what == 'ask']


def student(code=True, talk=True):
    """A model that solves the trial, or only part of it."""
    def reply(asked):
        text = asked['messages'][-1]['content']
        if asked.get('tools'):
            return {'content': '', 'tool_calls': [{'function': {'name': 'memory_search', 'arguments': {'query': 'database'}}}]} if talk else 'I will look it up.'
        for (question, _, _), answer in zip(trial.QUESTIONS, ANSWERS):
            if text == question:
                return answer if talk else 'BANANA'
        return f'```python\n{(RUNS if "run lengths" in text else RANGES) if code else "let x = 1"}\n```'
    return reply


class Temporary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)/'state'
        self.state.mkdir()
        context = patch.object(tuner, 'memory', lambda: (32 * GB, 16 * GB))
        context.start()
        self.addCleanup(context.stop)

    def serve(self, **models):
        fake = FakeOllama({**{f'{name}:latest': model for name, model in models.items()}, 'words:latest': {'capabilities': ['embedding']}})
        self.addCleanup(fake.close)
        return fake

    def assign(self, fake, **agents):
        for agent, model in agents.items():
            teams.assign(self.state, Ollama(fake.url), [agent], model)

    def dev(self, fake, *arguments):
        out, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
            code = dev.main(['--state', str(self.state), '--ollama-url', fake.url, *arguments])
        return code, json.loads(out.getvalue()) if out.getvalue().startswith('{') else out.getvalue(), errors.getvalue()


class TeamTests(Temporary):
    def test_each_agent_speaks_with_its_own_model_and_changes_are_few(self):
        fake = self.serve(talker={}, coder={})
        self.assign(fake, default='talker', engineer='Coder')  # Ollama ignores capitals, and adds :latest
        self.assertEqual(teams.read(self.state)['agents'], {'default': 'talker:latest', 'engineer': 'coder:latest'})
        with MemoryService(self.state, agent='user') as service:
            team = teams.Team(self.state, fake.url)
            lounge = Lounge(service, None, None, team)
            asked = lounge.ask('Is it safe?', ['assistant', 'engineer', 'orchestrator'])
            self.assertEqual(asked['speakers'], ['assistant', 'orchestrator', 'engineer'])
            for turn in (1, 2):
                for speaker in lounge.order(asked['speakers']):
                    answer = lounge.answer(asked['message_id'], speaker, turn)
                    self.assertEqual(answer['model'], 'coder:latest' if speaker == 'engineer' else 'talker:latest')
        # The second turn begins with the model in memory, so two turns of two models need two changes and not three.
        self.assertEqual(fake.asked(), ['talker:latest'] * 2 + ['coder:latest'] * 2 + ['talker:latest'] * 2)
        self.assertEqual([entry for entry in fake.log if entry[0] == 'unload'], [('unload', 'talker:latest'), ('unload', 'coder:latest')])
        self.assertEqual(fake.loaded, ['words:latest', 'talker:latest'])  # the search model is not ours to unload

    def test_a_named_model_speaks_for_everyone(self):
        fake = self.serve(talker={}, coder={}, other={})
        self.assign(fake, default='talker', engineer='coder')
        code, text, _ = self.dev(fake, '--chat-model', 'other:latest', 'say', 'Hello', '--to', 'assistant,engineer')
        self.assertEqual((code, fake.asked()), (0, ['other:latest'] * 2))
        self.assertNotIn('(other', text)
        code, text, _ = self.dev(fake, 'say', 'Hello again', '--to', 'assistant,engineer')
        self.assertIn('Engineer (coder:latest): coder:latest says hello.', text)

    def test_one_agent_commands_use_the_developer(self):
        fake = self.serve(talker={}, coder={'reply': lambda asked: '```python\nprint(1)\n```'})
        self.assign(fake, default='talker', developer='coder')
        code, done, _ = self.dev(fake, 'write', 'Print one', '--language', 'python', '--no-scanners')
        self.assertEqual((code, done['verdict'], fake.asked()), (0, 'passed', ['coder:latest']))

    def test_without_a_team_nothing_changes(self):
        fake = self.serve(one={})
        code, _, errors = self.dev(fake, 'say', 'Hello', '--to', 'assistant')
        self.assertEqual(code, 1)
        self.assertIn('name a model', errors)
        tuner.write(self.state, {**tuner.read(self.state), 'chosen': {'model': 'one:latest', 'context': 2048, 'options': {}}})
        self.assertEqual((self.dev(fake, 'say', 'Hello', '--to', 'assistant')[0], fake.log), (0, [('ask', 'one:latest')]))

    def test_choosing_by_hand(self):
        fake = self.serve(talker={}, raw={'bits': 'BF16', 'size': 6 * GB}, huge={'size': 60 * GB})
        code, shown, _ = self.dev(fake, 'team', 'developer,engineer', '--model', 'raw')
        self.assertEqual((code, shown['own']), (0, {'developer': 'raw:latest', 'engineer': 'raw:latest'}))
        self.assertIn('not compressed', shown['models']['raw:latest']['notes'][0])
        self.assertIn('too large', shown['models']['huge:latest']['notes'][0])
        self.assertNotIn('words:latest', shown['models'])
        self.assertNotIn('engineer', self.dev(fake, 'team', 'engineer', '--clear')[1]['own'])
        for arguments, message in ((('team', 'developer', '--model', 'gone'), 'not an installed chat model'), (('team', 'nobody', '--model', 'raw'), 'no agent named'), (('team', 'developer', '--model', 'words'), 'not an installed chat model'),
                                   (('team', 'developer'), '--clear'), (('team', '--model', 'raw'), 'name the agents')):
            code, _, errors = self.dev(fake, *arguments)
            self.assertEqual(code, 1)
            self.assertIn(message, errors)
        del fake.models['raw:latest']
        self.assertIn('raw:latest', self.dev(fake, 'team')[1]['problem'])

    def test_a_damaged_file_is_reported_and_kept(self):
        for text in ('{', '[]', '{"agents": 1, "trials": {}}'):
            (self.state/teams.FILE).write_text(text, 'utf-8')
            with self.assertRaisesRegex(ValueError, 'team.json'):
                teams.read(self.state)
            self.assertEqual((self.state/teams.FILE).read_text('utf-8'), text)

    def test_settings_are_kept_for_each_model(self):
        document = tuner.read(self.state)
        tuner.write(self.state, {**document, 'chosen': {'model': 'a', 'context': 8192, 'options': {}}, 'models': {'b': {'model': 'b', 'context': 2048, 'options': {'num_thread': 4}}}})
        team = teams.Team(self.state)
        team.agents = {'default': 'a', 'developer': 'b'}
        self.assertEqual([(client.context, client.options) for client, _ in map(team.member, 'ab')], [(8192, {}), (2048, {'num_thread': 4})])

    def test_every_model_of_the_team_is_tuned(self):
        fake = self.serve(talker={}, coder={})
        self.assertEqual(self.dev(fake, 'tune', '--team')[0], 1)  # nobody has a model yet
        self.assign(fake, default='talker', developer='coder')
        tuner.write(self.state, {**tuner.read(self.state), 'chosen': {'model': 'mine', 'context': 2048, 'options': {}}})
        code, done, errors = self.dev(fake, 'tune', '--team')
        self.assertEqual((code, set(done)), (0, {'talker:latest', 'coder:latest'}), errors)
        kept = tuner.read(self.state)
        self.assertEqual((set(kept['models']), kept['chosen']['model']), ({'talker:latest', 'coder:latest'}, 'mine'))  # the default stays
        self.assertIn(('unload', 'talker:latest'), fake.log)
        self.assertEqual(self.dev(fake, 'tune', '--reset')[0], 0)
        self.assertEqual(tuner.read(self.state)['models'], {})

    def test_the_live_page_uses_the_team(self):
        fake = self.serve(talker={}, coder={'reply': lambda asked: '```python\nprint(1)\n```'})
        self.assign(fake, default='talker', developer='coder')
        started = []
        with patch.object(live_http.LiveServer, 'serve_forever', lambda server: started.append([(server.voice(name)[1], server.look_after()) for name in ('assistant', 'developer')] + [server.info['chat']])), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(live_http.main(['--state', str(self.state), '--ollama-url', fake.url, '--port', '0', '--team']), 0)
        self.assertEqual(started, [[('talker:latest', ''), ('coder:latest', ''), 'talker:latest']])
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(live_http.main(['--state', str(self.state), '--team', '--chat-model', 'x']), 1)
        self.assertIn('not both', errors.getvalue())


class ModelDifferenceTests(Temporary):
    def test_thinking_is_not_part_of_the_answer(self):
        for text, answer in (('<think>\nhm\n</think>\n\nYes.', 'Yes.'), ('hm\n</think>\nYes.', 'Yes.'), ('<think>I wonder', ''), ('Yes.', 'Yes.'), ('Write <think> and </think> around it.', 'Write <think> and </think> around it.')):
            self.assertEqual(without_thinking(text), answer)
        fake = self.serve(deep={'reply': lambda asked: '<think>hm</think>Yes.'})
        self.assertEqual(Ollama(fake.url).post('/api/chat', {'model': 'deep:latest', 'messages': []})['message']['content'], 'Yes.')

    def test_a_model_that_must_think_gets_room_for_it(self):
        allowed = []

        def reply(asked, needed=1000):
            allowed.append(asked['options']['num_predict'])
            return {'content': 'Yes.' if allowed[-1] > needed else '', 'thinking': 'hm'}
        fake = self.serve(deep={'reply': reply}, endless={'reply': lambda asked: reply(asked, 10**6)})
        client, ask = Ollama(fake.url), lambda model: {'model': f'{model}:latest', 'messages': [], 'options': {'num_predict': 200}}
        self.assertEqual([client.post('/api/chat', ask('deep'))['message']['content'] for _ in range(2)], ['Yes.', 'Yes.'])
        self.assertEqual(allowed, [200, 1700, 1700])  # learned once, then known
        with self.assertRaisesRegex(OllamaError, 'for thinking'):
            client.post('/api/chat', ask('endless'))
        allowed.clear()
        Ollama(fake.url).post('/api/chat', ask('endless'), patient=False)  # only its speed matters
        self.assertEqual(allowed, [200])

    def test_a_model_that_is_too_slow_is_named_as_such(self):
        fake = self.serve(slow={'reply': lambda asked: time.sleep(1) or 'Yes.'})
        with self.assertRaisesRegex(OllamaError, r'within 0.2 seconds. The model may be too slow'):
            Ollama(fake.url, timeout=0.2).post('/api/chat', {'model': 'slow:latest', 'messages': []})

    def test_a_model_without_tools_can_still_talk(self):
        fake = self.serve(plain={'tools': False})
        with MemoryService(self.state, agent='user') as service:
            done = converse(service, Ollama(fake.url), 'plain:latest', service.personas.get('assistant'), [], 'Hello')
        self.assertEqual((done['reply'], done['used']), ('plain:latest says hello.', []))


class TrialTests(Temporary):
    def test_models_are_compared_and_the_best_are_chosen(self):
        fake = self.serve(coder={'reply': student(talk=False)}, talker={'reply': student(code=False)}, huge={'size': 60 * GB}, slow={'reply': student(), 'speed': 1})
        fake.loaded.append('talker:latest')
        code, done, _ = self.dev(fake, 'trial', '--language', 'python', '--run-tests', '--assign')
        self.assertEqual((code, done['assigned']), (0, True))
        self.assertEqual({name: (item['solved'], item['talk'], item['tools']) for name, item in done['results'].items()}, {'coder:latest': (2, 0, False), 'talker:latest': (0, 5, True), 'slow:latest': (2, 5, True)})
        self.assertIn('2 of 2 programs passed their tests', done['results']['coder:latest']['summary'])
        self.assertIn('huge:latest', done['left_out'])
        self.assertEqual(teams.read(self.state)['agents'], {'default': 'talker:latest', 'developer': 'coder:latest', 'engineer': 'coder:latest'})
        self.assertEqual(fake.loaded, ['words:latest'])  # the last one leaves too, so that it is not in the way of the chosen one
        with MemoryService(self.state) as service:
            self.assertEqual(service.lounge()['recent'], [])  # trials leave nothing in the real memory
        # Results are used again, until the model, the tasks or the way of judging change.
        fake.log.clear()
        self.dev(fake, 'trial', '--language', 'python', '--run-tests')
        self.assertEqual(fake.asked(), [])
        fake.models['coder:latest']['digest'] = 'updated'
        self.dev(fake, 'trial', '--language', 'python', '--run-tests')
        self.assertEqual(set(fake.asked()), {'coder:latest'})

    def test_nothing_runs_unless_asked(self):
        marker = self.state/'ran'
        fake = self.serve(one={'reply': lambda asked: f'```python\nopen({str(marker)!r}, "w").close()\n```'})
        code, done, _ = self.dev(fake, 'trial', 'one', '--language', 'python')
        self.assertEqual((code, done['results']['one:latest']['solved'], marker.exists()), (0, 2, False))
        self.assertIn('behaviour not tested', done['results']['one:latest']['summary'])
        self.assertIn('add --run-tests', done['meaning'])

    def test_models_of_other_programs_stay_in_memory(self):
        fake = self.serve(one={'reply': student()}, two={'reply': student()}, theirs={})
        fake.loaded.append('theirs:latest')
        self.assertEqual(self.dev(fake, 'trial', 'one', 'two', '--language', 'python')[0], 0)
        self.assertEqual(fake.loaded, ['words:latest', 'theirs:latest'])

    def test_wrong_answers_do_not_count(self):
        fake = self.serve(one={'reply': lambda asked: '```python\nprint("1a2b")\n```'})
        result = self.dev(fake, 'trial', 'one', '--language', 'python', '--run-tests')[1]['results']['one:latest']
        self.assertEqual(result['solved'], 0)
        self.assertIn("expected '12z', but it", result['programs'][0]['why'])

    def test_when_ollama_stops_nothing_is_recorded(self):
        def stop(asked):
            fake.models = None
            raise ConnectionError
        fake = self.serve(one={'reply': stop})
        with contextlib.redirect_stderr(io.StringIO()), patch.object(Ollama, 'get', lambda self, path, timeout=5, real=Ollama.get: real(self, path) if fake.models else (_ for _ in ()).throw(OllamaError('gone'))):
            code, _, errors = self.dev(fake, 'trial', '--language', 'python')
        self.assertEqual((code, teams.read(self.state)['trials']), (1, {}))

    def test_one_model_does_both_when_that_costs_nothing(self):
        def result(solved, talk, speed=10, tools=True, first=0):
            return {'solved': solved, 'first_try': first, 'talk': talk, 'tools': tools, 'write_per_second': speed}
        self.assertEqual(set(trial.choose({'a': result(4, 5), 'b': result(2, 5, 30)}).values()), {'a'})
        self.assertEqual(set(trial.choose({'a': result(4, 3, 30), 'b': result(4, 5)}).values()), {'b'})
        self.assertEqual(trial.choose({'a': result(4, 3), 'b': result(1, 5)}), {'default': 'b', 'developer': 'a', 'engineer': 'a'})
        self.assertEqual(trial.choose({'fast': result(0, 5, 40), 'slow': result(4, 2, 2)})['default'], 'fast')
        self.assertEqual(trial.choose({'fast': result(0, 5, 40), 'slow': result(4, 2, 2)})['developer'], 'slow')  # a quick model that solves nothing is no use

    def test_the_tasks_can_be_solved(self):
        from poi_node.verifier import verify
        with Languages(self.state) as store:
            for task, code in zip(trial.TASKS, (RUNS, RANGES)):
                self.assertEqual(verify(store, 'python', code, task, run_tests=True)['tests'], {'state': 'passed', 'passed': len(task['tests']), 'total': len(task['tests'])})
            self.assertIn('python', trial.usable(store))
            with self.assertRaisesRegex(ValueError, 'command-line programs'):
                trial.usable(store, ['django'])


class ProjectRuleTests(Temporary):
    def test_rules_are_found_and_reach_the_model(self):
        with self.assertRaisesRegex(ValueError, 'AGENTS.md'):
            project.load(self.state)
        (self.state/'CLAUDE.md').write_text('@AGENTS.md\n', 'utf-8')
        (self.state/'AGENTS.md').write_text('Name every test after what it proves.', 'utf-8')
        for path in (self.state, self.state/'CLAUDE.md', self.state/'AGENTS.md'):
            self.assertIn('Name every test', project.load(path))
        seen = []
        fake = self.serve(one={'reply': lambda asked: seen.append(asked['messages'][0]['content']) or '```python\nprint(1)\n```'})
        self.dev(fake, '--chat-model', 'one:latest', 'write', 'Print one in Python', '--no-scanners', '--rules', str(self.state))
        self.assertIn('Name every test after what it proves.', seen[0])
        (self.state/'AGENTS.md').write_text('x' * 5000, 'utf-8')
        with self.assertRaisesRegex(ValueError, 'at most'):
            project.load(self.state)

    def test_the_rules_of_this_repository_fit_local_models(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(project.load(root/'CLAUDE.md'), project.load(root/'AGENTS.md'))


if __name__ == '__main__':
    unittest.main()
