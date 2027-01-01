"""The workshop, projects, workspaces and the agent stack: what is proven, who may do what, and that it works."""
import functools
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
from test_memory_service import ServiceCase
from test_team import Temporary
from poi_node import backup, gates, intent as intents, personas, stack, workshop
from poi_node.conversation import converse
from poi_node.mcp_server import META, McpServer
from poi_node.memory_service import MemoryService
from poi_node.team import Team
from poi_node.verifier import verify

TESTS = 'name = "double"\ngoal = "Double a whole number"\noutput = "integer"\n[inputs]\nn = "integer"\n[[tests]]\ninputs = {n = 4}\noutput = 8\n'
DOUBLE = 'import sys\nprint(int(sys.argv[1]) * 2)\n'
WRONG = 'import sys\nprint(int(sys.argv[1]) + 2)\n'
OWNER = {'reviewer': 'Owner', 'why': 'read it'}


class Case(ServiceCase):
    def service(self, **options):
        service = MemoryService(self.root/'state', **options)
        self.addCleanup(service.close)
        return service

    def double(self, service, code=DOUBLE, kind='algorithm', title='Double'):
        return service.workshop.publish(kind, title, 'Doubles a whole number', service.agent, service.languages, 'python', code, TESTS)['ref']

    def refs(self, service, *question, **options):
        return [item['ref'] for item in service.workshop_search(*question, **options)['results']]

    def project(self, service, *tasks, **options):
        name = service.project_create('Shop', 'Sell tea', **options)['name']
        for task in tasks:
            service.call('project_add', {'project': name, 'agent': 'backend-developer', 'task': 'Make it', **task})
        return name


class WorkshopTests(Case):
    def test_only_proven_items_are_offered(self):
        service = self.service(agent='maker')
        ref = self.double(service)
        self.assertEqual(ref, 'algorithm:double@1')
        self.assertNotIn(ref, self.refs(service, 'double'))
        self.assertIn(ref, self.refs(service, 'double', unproven=True))
        report = service.workshop.check(ref, service.languages, run_tests=True, scanners=False)
        self.assertEqual(report['tests']['state'], 'passed')
        found = service.workshop_search('double')['results'][0]
        self.assertEqual((found['ref'], found['trust'], found['evidence']), (ref, 'unverified', '1 of 1 tests passed here'))

    def test_a_wrong_version_never_hides_a_proven_one(self):
        service = self.service()
        service.workshop.check(self.double(service), service.languages, True, False)
        wrong = self.double(service, WRONG)
        self.assertEqual(wrong, 'algorithm:double@2')
        self.assertEqual(service.workshop.check(wrong, service.languages, True, False)['tests']['state'], 'failed')
        self.assertEqual(self.refs(service, 'double'), ['algorithm:double@1'])
        item = service.workshop_get('algorithm:double')
        self.assertEqual((item['ref'], item['newer_unproven'], item['content']['code']), ('algorithm:double@1', wrong, DOUBLE))
        with self.assertRaisesRegex(ValueError, 'fails its checks'):
            service.workshop.accept(wrong, **OWNER, personas=service.personas)
        self.assertEqual(self.double(service, WRONG), wrong)  # the same content again is the same version

    def test_a_check_that_did_not_run_hides_no_result(self):
        service = self.service()
        ref = self.double(service)
        service.workshop.check(ref, service.languages, True, False)
        service.workshop.check(ref, service.languages, False, False)
        self.double(service)
        self.assertTrue(service.workshop.get(ref)['proven'])

    def test_agents_cannot_vouch_or_run(self):
        service = self.service(tools=True, workspaces=True, code_check=True)
        names = {spec['name'] for spec in service.specs()}
        self.assertFalse([name for name in names if any(word in name for word in ('accept', 'approve', 'retire', 'review', 'undo', 'close'))])
        ref = service.call('workshop_publish', {'kind': 'tool', 'title': 'Double', 'summary': 'Doubles', 'language': 'python', 'code': DOUBLE, 'tests': TESTS})['ref']
        service.workshop.check(ref, service.languages, True, False)
        with self.assertRaisesRegex(ValueError, 'must look at it and accept'):  # passing tests alone starts nothing
            service.call('tool_run', {'ref': ref, 'inputs': '{"n": 21}'})
        service.workshop.accept(ref, **OWNER, personas=service.personas)
        self.assertEqual(service.call('tool_run', {'ref': ref, 'inputs': '{"n": 21}'})['output'], 42)
        for wrong in ('{"n": "x"}', '{}', '[]', '{', '{"n": 1, "m": 2}'):
            with self.assertRaises(ValueError, msg=wrong):
                service.call('tool_run', {'ref': ref, 'inputs': wrong})
        service.workshop.retire(ref, **OWNER)
        with self.assertRaises(ValueError):
            service.call('tool_run', {'ref': ref, 'inputs': '{"n": 21}'})
        for name in ('tool_run', 'workspace_write'):
            with self.assertRaises(KeyError):
                self.service().call(name, {})

    def test_an_accepted_agent_joins_and_others_stay(self):
        service = self.service()
        service.personas.save('Tea Expert', 'Mine.')
        publish = lambda title, text: service.workshop_publish('agent', title, 'Knows tea', details=text)['ref']
        with self.assertRaisesRegex(ValueError, 'did not come from the workshop'):
            service.workshop.accept(publish('Tea Expert', 'Other.'), **OWNER, personas=service.personas)
        with self.assertRaises(ValueError):
            service.workshop.accept(publish('Engineer', 'Other.'), **OWNER, personas=service.personas)
        first = publish('Coffee Expert', 'Know coffee.')
        self.assertNotIn('coffee-expert', [persona['name'] for persona in service.personas.all()])
        service.workshop.accept(first, **OWNER, personas=service.personas)
        second = publish('Coffee Expert', 'Know good coffee.')
        with self.assertRaisesRegex(ValueError, 'several versions'):
            service.workshop.accept('agent:coffee-expert', **OWNER, personas=service.personas)
        service.workshop.accept(second, **OWNER, personas=service.personas)
        self.assertEqual(service.personas.get('coffee-expert')['instructions'], 'Know good coffee.')
        self.assertEqual(self.refs(service, 'coffee', kind='agent'), ['agent:coffee-expert'])

    def test_everything_listed_can_be_opened(self):
        service = self.service(tools=True, workspaces=True)
        self.project(service)
        service.projects.workspaces.add('site', self.root/'site', {'a.txt': 'x'})
        items = service.hosted()
        self.assertEqual({item['kind'] for item in items} | {'artifact'}, set(workshop.KINDS) | set(workshop.ELSEWHERE))
        for item in items:
            self.assertTrue(service.workshop_get(item['ref'])['content'], item['ref'])
        self.assertEqual(len({item['ref'] for item in items}), len(items))
        for wrong in ('nothing', 'agent:nobody', 'project:none', 'algorithm:task-order@9', 'algorithm:../x'):
            with self.assertRaises(ValueError, msg=wrong):
                service.workshop_get(wrong)

    def test_bad_items_are_refused_with_the_reason(self):
        publish = self.service().workshop_publish
        flow = lambda **step: json.dumps([{'title': 'a', 'agent': 'engineer', 'task': 'b', **step}])
        for why, arguments in (('built in', ('gate', 'H', 's', None, None, None, '', '[[1, 0], [0, 1]]')), ('not unitary', ('gate', 'Mine', 's', None, None, None, '', '[[1, 1], [0, 1]]')), ('needs language', ('algorithm', 'Mine', 's')),
                               ('earlier steps', ('workflow', 'Mine', 's', None, None, None, '', flow(needs=[1]))), ('needs a language', ('workflow', 'Mine', 's', None, None, None, '', flow(gates=['tests']))),
                               ('unknown field', ('workflow', 'Mine', 's', None, None, None, '', flow(run='x'))), ('must be JSON', ('workflow', 'Mine', 's', None, None, None, '', '[')),
                               ('usable file name', ('framework', 'Mine', 's', None, None, None, '', '{"../a": ""}')), ('usable file name', ('framework', 'Mine', 's', None, None, None, '', '{".git/hooks/x": ""}')),
                               ('same on Windows', ('framework', 'Mine', 's', None, None, None, '', '{"a": "", "A": ""}')), ('title', ('artifact', '!!!', 's', None, None, None, '', 'x')), ('instructions', ('agent', 'Mine', 's'))):
            with self.assertRaisesRegex(ValueError, why):
                publish(*arguments)

    def test_a_gate_is_measured(self):
        service = self.service()
        half = math.sqrt(0.5)
        saved = service.workshop_publish('gate', 'My mix', 'Mixes', details=json.dumps([[half, [0, half]], [[0, half], half]]))
        self.assertTrue(saved['proven'])
        self.assertIn(saved['ref'], self.refs(service, 'mix', kind='gate'))

    def test_namespaces_are_apart(self):
        self.double(self.service(namespace='one'))
        other = self.service(namespace='two')
        with self.assertRaises(ValueError):
            other.workshop_get('algorithm:double')

    def test_file_names(self):
        for good in ('a.py', 'src/app.py', 'src\\app.py', 'my file.txt'):
            self.assertNotIn('\\', workshop.relative(good))
        for bad in ('', '/etc/passwd', 'C:/x', 'C:x', '../x', 'a/../../x', 'a//b', '.env', 'a/.git/config', 'nul', 'com1.txt', 'a.', 'a ', 'PRIVAT~1/x', 'a:stream', 'x' * 101, '/'.join('a' * 11)):
            with self.assertRaises(ValueError, msg=bad):
                workshop.relative(bad)

    def test_the_backup_has_it(self):
        self.assertIn('workshop.db', backup.DATABASES)


class BuiltInTests(Case):
    def test_algorithms_pass_their_tests(self):
        service = self.service()
        items = service.workshop.all('algorithm')
        self.assertGreaterEqual(len(items), 6)
        for item in items:
            report = service.workshop.check(item['ref'], service.languages, True, False)
            self.assertEqual((report['verdict'], report['tests']['state'], report['security']['findings']), ('passed', 'passed', []), item['ref'])

    def test_workflows_name_agents_and_languages_that_exist(self):
        service = self.service()
        for item in service.workshop.all('workflow'):
            for step in service.workshop.get(item['ref'])['body'].get('steps', []):
                self.assertIn(step['agent'], personas.BUILT_IN)
                if step['language']:
                    service.languages.get(step['language'])
        for names in personas.STACK.values():
            for name in names:
                self.assertIn(name, personas.BUILT_IN)

    def test_gates_are_exact(self):
        matrix = lambda name, angle=None: gates.read(gates.gate(name, angle)['matrix'])
        for name in gates.GATES:
            self.assertTrue(gates.unitary(matrix(name)), name)

        def same(one, other):
            return all(abs(a - b) < 1e-9 for row, others in zip(one, other, strict=True) for a, b in zip(row, others, strict=True))
        product = lambda *names: functools.reduce(gates.product, map(matrix, names))
        for names, equal in ((('h', 'x', 'h'), 'z'), (('s', 's'), 'z'), (('t', 't'), 's'), (('sx', 'sx'), 'x')):
            self.assertTrue(same(product(*names), matrix(equal)), names)
        for name in ('qutrit-shift', 'qutrit-clock'):
            self.assertFalse(same(product(name, name), product(name, name, name)))
            self.assertTrue(same(product(name, name, name), [[complex(row == column) for column in range(3)] for row in range(3)]))

    @unittest.skipUnless(importlib.util.find_spec('cirq'), 'needs cirq')
    def test_gates_match_cirq(self):
        import cirq
        import numpy
        from cirq.contrib.qasm_import import circuit_from_qasm
        for name, (_, parts, _, qasm, written, _) in gates.GATES.items():
            if written is None:
                continue
            gate = gates.gate(name, 0.7)
            ours = numpy.array(gates.read(gate['matrix']))
            numpy.testing.assert_allclose(cirq.unitary(eval(written.format(angle=0.7), {'cirq': cirq})), ours, atol=1e-8, err_msg=name)
            try:
                circuit = circuit_from_qasm(f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[{len(parts)}];\n{qasm.format(angle=0.7)}\n')
            except ImportError:
                continue  # Cirq reads QASM only with its optional package ply
            cirq.testing.assert_allclose_up_to_global_phase(circuit.unitary(qubit_order=[cirq.NamedQubit(f'q_{number}') for number in range(len(parts))]), ours, atol=1e-7)

    def test_the_starter_works(self):
        service = self.service()
        files = service.workshop.get('framework:full-stack-python')['body']['files']
        folder = self.root/'app'
        service.projects.workspaces.add('app', folder, files)
        done = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'], cwd=folder, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Ran 5 tests', done.stderr)
        for file, own in (('data.py', ()), ('service.py', ('data',))):
            report = verify(service.languages, 'python', files[file], own=own, scanners=False)
            self.assertEqual((report['verdict'], report['security']['findings']), ('passed', []), report)

    def test_own_modules_are_named_by_the_caller(self):
        service, code = self.service(), 'from shelf import Shelf\n\nprint(Shelf)\n'
        self.assertEqual(verify(service.languages, 'python', code, scanners=False)['verdict'], 'failed')
        self.assertEqual(verify(service.languages, 'python', code, scanners=False, own=('shelf',))['verdict'], 'passed')
        self.assertEqual(verify(service.languages, 'python', code, scanners=False)['verdict'], 'failed')  # and not remembered


class ProjectTests(Case):
    def test_from_workflow_to_done(self):
        owner, agent = self.service(agent='owner'), self.service(agent='worker')
        owner.projects.workspaces.add('tea', self.root/'tea', {'README.md': 'x'})
        name = self.project(owner, {'title': 'Plan'}, {'title': 'Code', 'needs': '1', 'language': 'python', 'file': 'src/double.py'}, workspace='tea')
        board = owner.project_status(name)
        self.assertEqual((board['ready'], board['tasks'][0]['gates']), ([1], {'result': 'waiting: nothing has been handed in yet'}))
        with self.assertRaisesRegex(ValueError, 'needs the results of: 1'):
            agent.project_update(name, 2, 'doing')
        with self.assertRaisesRegex(ValueError, 'first'):
            agent.project_update(name, 1, 'submitted', 'done')
        agent.project_update(name, 1, 'doing')
        with self.assertRaisesRegex(ValueError, 'taken by worker'):
            owner.project_update(name, 1, 'doing')
        with self.assertRaisesRegex(ValueError, 'put the result'):
            agent.project_update(name, 1, 'submitted')
        agent.project_update(name, 1, 'submitted', 'Double it.')
        agent.project_update(name, 2, 'doing')
        with self.assertRaisesRegex(ValueError, 'judged by checks'):
            agent.project_update(name, 2, 'submitted', 'I am sure it works')
        item = self.double(agent, kind='artifact', title='Shop code')
        task = agent.project_update(name, 2, 'submitted', item='artifact:shop-code')
        self.assertEqual((task['item'], task['gates']), (item, {'compiles': 'passed', 'secure': 'passed'}))
        self.double(agent, WRONG, 'artifact', 'Shop code')  # a later version is not what was handed in
        self.assertFalse((self.root/'tea/src').exists())
        with self.assertRaisesRegex(ValueError, 'name and a reason'):
            owner.projects.accept(name, [1, 2], ' ', 'x')
        board = owner.projects.accept(name, [1, 2], **OWNER)
        self.assertEqual((self.root/'tea/src/double.py').read_text('utf-8'), DOUBLE)
        self.assertEqual([task['state'] for task in board['tasks']], ['accepted'] * 2)
        self.assertEqual(owner.workshop.get(item)['trust'], 'reviewed')  # accepted work is now offered to every agent
        self.assertEqual(owner.projects.close(name, **OWNER)['state'], 'done')
        with self.assertRaisesRegex(ValueError, 'is done'):
            agent.project_add(name, 'More', 'engineer', 'x')
        self.assertEqual([entry['who'] for entry in owner.projects.history(name)][-3:], ['Owner', 'Owner', 'Owner'])

    def test_failed_and_open_gates(self):
        service = self.service(agent='worker')
        name = self.project(service, {'title': 'Code', 'language': 'python', 'gates': 'compiles tests'}, {'title': 'Next', 'needs': '1'})
        service.project_update(name, 1, 'doing')
        broken = service.workshop.publish('artifact', 'Broken', 'x', 'worker', service.languages, 'python', 'print(\n')['ref']
        with self.assertRaisesRegex(ValueError, 'fails: compiles'):
            service.project_update(name, 1, 'submitted', item=broken)
        ref = self.double(service)
        self.assertRegex(service.project_update(name, 1, 'submitted', item=ref)['gates']['tests'], '^waiting')
        with self.assertRaisesRegex(ValueError, '--run-tests.*--waive'):
            service.projects.accept(name, [1], **OWNER)
        service.workshop.check(ref, service.languages, True, False)
        self.assertEqual(service.project_status(name)['tasks'][0]['gates']['tests'], 'passed')
        self.assertEqual(service.projects.accept(name, [1], **OWNER)['ready'], [2])

    def test_the_owner_gate_stops_what_follows(self):
        service = self.service(agent='worker')
        name = self.project(service, {'title': 'Plan', 'gates': 'result owner'}, {'title': 'Next', 'needs': '1'})
        service.project_update(name, 1, 'doing')
        service.project_update(name, 1, 'submitted', 'A plan')
        board = service.project_status(name)
        self.assertEqual((board['ready'], board['for_the_owner']), ([], [1]))
        back = service.projects.send_back(name, 1, 'Owner', 'Add a date')
        self.assertEqual((back['ready'], back['tasks'][0]['note']), ([1], 'Sent back: Add a date'))

    def test_one_task_has_one_worker(self):
        name, won = self.project(self.service(), {'title': 'Plan'}), []

        def take(number):
            with MemoryService(self.root/'state', agent=f'worker-{number}') as service:
                try:
                    won.append(service.project_update(name, 1, 'doing')['holder'])
                except ValueError:
                    pass
        threads = [threading.Thread(target=take, args=(number,)) for number in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(won), 1)

    def test_workflows_and_languages(self):
        service = self.service()
        board = service.project_create('Shop', 'Sell tea', 'full-stack-app', languages='api=go')
        code = [task for task in board['tasks'] if task.get('file', '').startswith('service')]
        self.assertEqual([(task['language'], task['file']) for task in code], [('go', 'service.go')])
        for why, arguments in (('already a project', ('Shop', 'x')), ('no part', ('B', 'x', 'full-stack-app', None, 'engine=go')), ('not a known language', ('B', 'x', 'full-stack-app', None, 'api=cobol')), ('no workspace', ('B', 'x', None, 'nowhere')), ('has no', ('B', 'x', 'nothing'))):
            with self.assertRaisesRegex(ValueError, why):
                service.project_create(*arguments)
        self.assertEqual([item['name'] for item in service.project_status()['projects']], ['shop'])
        flow = service.workshop_publish('workflow', 'Mine', 'x', details=json.dumps([{'title': 'a', 'agent': 'engineer', 'task': 'b'}]))['ref']
        with self.assertRaisesRegex(ValueError, 'not been reviewed'):
            service.project_create('C', 'x', 'mine')
        service.workshop.accept(flow, **OWNER, personas=service.personas)
        self.assertEqual(len(service.project_create('C', 'x', 'mine')['tasks']), 1)


class WorkspaceTests(Case):
    def setUp(self):
        super().setUp()
        self.agent = self.service(agent='worker', workspaces=True)
        self.folder = self.root/'site'
        self.spaces = self.agent.projects.workspaces
        self.spaces.add('site', self.folder, {'app.py': 'one\n'})

    def write(self, file, text, **more):
        return self.agent.call('workspace_write', {'workspace': 'site', 'file': file, 'text': text, **more})

    def test_changes_need_the_version_that_was_read(self):
        with self.assertRaisesRegex(ValueError, 'Read it first'):
            self.write('app.py', 'two\n')
        seen = self.agent.call('workspace_read', {'workspace': 'site', 'file': 'app.py'})
        (self.folder/'app.py').write_bytes(b'changed by the owner\r\n')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            self.write('app.py', 'two\n', replaces=seen['sha256'])
        seen = self.agent.workspace_read('site', 'app.py')
        self.write('app.py', 'two\nthree\n', replaces=seen['sha256'])
        self.assertEqual((self.folder/'app.py').read_bytes(), b'two\r\nthree\r\n')  # line ends stay as they were
        self.spaces.undo('site', 'app.py')
        self.assertEqual((self.folder/'app.py').read_bytes(), b'changed by the owner\r\n')
        self.assertEqual(self.write('new/deep.txt', 'x')['new'], True)
        self.assertEqual([item['file'] for item in self.agent.workspace_files('site')['files']], ['app.py', 'new/deep.txt'])
        self.assertFalse(list(self.folder.rglob('*.tmp')))

    def test_nothing_outside_and_nothing_private(self):
        (self.root/'secret.txt').write_text('x')
        for name in ('.env', 'server.pem', 'credentials.json', 'notes.db', 'id_rsa', 'prod.env', 'api_token.txt'):
            (self.folder/name).write_text('x')
        for name in ('tokenizer.py', 'password_reset.py'):  # ordinary code about such things stays usable
            self.write(name, 'x = 1\n')
        self.assertEqual([item['file'] for item in self.spaces.files('site')['files']], ['app.py', 'password_reset.py', 'tokenizer.py'])
        for file in ('../secret.txt', str(self.root/'secret.txt'), '.env', 'server.pem', 'credentials.json', 'notes.db', 'id_rsa', 'prod.env', 'api_token.txt'):
            for use in (lambda: self.agent.workspace_read('site', file), lambda: self.write(file, 'x')):
                with self.assertRaises(ValueError, msg=file):
                    use()
        with self.assertRaisesRegex(ValueError, 'password or key'):
            self.write('config.py', 'password = "hunter2hunter2"\n')

    def test_links_lead_nowhere(self):
        (self.root/'outside').mkdir()
        try:
            os.symlink(self.root/'outside', self.folder/'link', target_is_directory=True)
        except OSError:
            self.skipTest('this account cannot make links')
        with self.assertRaisesRegex(ValueError, 'leads out'):
            self.write('link/x.txt', 'x')
        self.assertEqual(len(self.spaces.files('site')['files']), 1)

    def test_which_folders(self):
        for folder in (Path(self.root.anchor), Path.home(), Path.home().parent):
            with self.assertRaisesRegex(ValueError, 'more than one project'):
                self.spaces.add('all', folder)
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            with MemoryService(project/'memory', workspaces=True) as service:  # a project that keeps its memory inside, as PoI itself does
                service.projects.workspaces.add('poi', project)
                (project/'memory/note.txt').write_text('x')
                (project/'a.txt').write_text('x')
                self.assertEqual(service.workspace_files('poi'), {'files': [{'file': 'a.txt', 'bytes': 1}]})
                with self.assertRaisesRegex(ValueError, 'keeps memory'):
                    service.workspace_read('poi', 'memory/note.txt')
                with self.assertRaisesRegex(ValueError, 'keeps memory'):
                    service.projects.workspaces.add('memory', project/'memory')
        with self.assertRaisesRegex(ValueError, 'not empty'):
            self.spaces.add('again', self.folder, {'b': ''})


class McpTests(Case):
    def ask(self, server, method, modern=True, **params):
        meta = {'_meta': {META + 'protocolVersion': '2026-07-28', META + 'clientCapabilities': {}}} if modern else {}
        return server.handle({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': {**params, **meta}})

    def test_resources(self):
        service = self.service(agent='maker')
        ref = self.double(service)
        server = McpServer(service)
        self.assertIn('resources', self.ask(server, 'server/discover')['result']['capabilities'])
        with patch('poi_node.mcp_server.PAGE', 20):
            seen, cursor = [], None
            while True:
                page = self.ask(server, 'resources/list', **({'cursor': cursor} if cursor else {}))['result']
                self.assertEqual((page['ttlMs'], page['cacheScope']), (0, 'private'))
                seen += [item['uri'] for item in page['resources']]
                cursor = page.get('nextCursor')
                if cursor is None:
                    break
        self.assertEqual(len(seen), len(set(seen)))
        for uri in ('poi://algorithm/task-order', 'poi://gate/h', 'poi://agent/project-manager', 'poi://workflow/full-stack-app', 'poi://framework/full-stack-python', 'poi://framework/cirq'):
            self.assertIn(uri, seen)
        self.assertNotIn('poi://algorithm/double', seen)  # nobody has shown that it works
        for uri in seen:
            content = self.ask(server, 'resources/read', uri=uri)['result']['contents'][0]
            self.assertEqual((content['uri'], content['mimeType']), (uri, 'application/json'))
            self.assertTrue(json.loads(content['text'])['content'])
        self.assertEqual(json.loads(self.ask(server, 'resources/read', uri='poi://' + ref.replace(':', '/'))['result']['contents'][0]['text'])['trust'], 'unverified')
        self.assertEqual(self.ask(server, 'resources/templates/list')['result']['resourceTemplates'][0]['uriTemplate'], 'poi://{kind}/{name}')
        for params in ({'uri': 'poi://gate/none'}, {'uri': 'file:///etc/passwd'}, {'uri': 5}, {}):
            error = self.ask(server, 'resources/read', **params)['error']
            self.assertEqual((error['code'], error['data']), (-32602, {'uri': params.get('uri')}))
        self.assertEqual(self.ask(server, 'resources/list', cursor='x')['error']['code'], -32602)
        self.assertNotIn('ttlMs', self.ask(server, 'resources/list', modern=False)['result'])

    def test_read_only_and_tool_arguments(self):
        reader = self.service(read_only=True, tools=True, workspaces=True)
        self.assertFalse({'workshop_publish', 'project_create', 'project_add', 'project_update', 'workspace_write', 'tool_run'} & {spec['name'] for spec in reader.specs()})
        with self.assertRaisesRegex(ValueError, 'kind must be one of'):
            reader.call('workshop_search', {'kind': 'secret'})
        allowed = {spec['name'] for spec in self.service(tools=True, workspaces=True).specs()}
        self.assertLessEqual({'tool_run', 'workspace_files', 'workspace_read', 'workspace_write'}, allowed)


class StackTests(Temporary):
    def build(self, asked):
        if asked.get('format'):
            return json.dumps({'tasks': [{'title': 'Design', 'agent': 'software-architect', 'task': 'Describe the program', 'needs': [], 'language': 'none'},
                                         {'title': 'Doubling.', 'agent': 'backend-developer', 'task': 'Write double', 'needs': [1], 'language': 'python'}]})
        text = ' '.join(message['content'] for message in asked['messages'])
        self.seen.append(text)
        return f'```python\n{DOUBLE}```' if 'Write double' in text and 'Your task is number 2' in text else 'One program reads n and prints twice its value.'

    def setUp(self):
        super().setUp()
        self.seen = []
        self.fake = self.serve(worker={'reply': self.build})
        self.assign(self.fake, default='worker')

    def test_plan_work_test_accept(self):
        folder, tests = self.state.parent/'site', self.state.parent/'double.toml'
        tests.write_text(TESTS, 'utf-8')
        folder.mkdir()
        dev = lambda *arguments: self.dev(self.fake, *arguments)
        self.assertEqual(dev('workspace', 'add', 'site', str(folder))[0], 0)
        self.assertEqual(dev('project', 'new', 'Double it', '--goal', 'A program that doubles', '--workspace', 'site')[0], 0)
        board = dev('project', 'plan', 'double-it')[1]
        self.assertEqual([(task['agent'], task.get('language'), list(task['gates'])) for task in board['tasks']], [('software-architect', None, ['result']), ('backend-developer', 'python', ['compiles', 'secure'])])
        dev('project', 'tests', 'double-it', '2', str(tests))
        code, shown, _ = dev('project', 'work', 'double-it', '--run-tests')
        self.assertEqual((code, [done['state'] for done in shown['done']]), (0, ['submitted'] * 2), shown)
        self.assertEqual(shown['tasks'][1]['gates'], {'compiles': 'passed', 'secure': 'passed', 'tests': 'passed'})
        self.assertTrue(any('One program reads n' in text and 'Write double' in text for text in self.seen))  # the earlier result reached the developer
        self.assertEqual(dev('workshop', 'list', 'doubling')[1]['results'][0]['evidence'], '1 of 1 tests passed here')
        code, shown, _ = dev('project', 'accept', 'double-it', '1', '2', '--reviewer', 'Owner', '--why', 'read both')
        self.assertEqual((code, [task['state'] for task in shown['tasks']]), (0, ['accepted'] * 2))
        self.assertEqual((folder/'doubling.py').read_text('utf-8'), DOUBLE)  # the plan named no file, so PoI did
        self.assertEqual(dev('project', 'close', 'double-it', '--reviewer', 'Owner', '--why', 'done')[1]['state'], 'done')

    def test_without_the_flag_nothing_is_started(self):
        self.dev(self.fake, 'project', 'new', 'Double it', '--goal', 'x')
        self.dev(self.fake, 'project', 'plan', 'double-it')
        tests = self.state.parent/'double.toml'
        tests.write_text(TESTS, 'utf-8')
        self.dev(self.fake, 'project', 'tests', 'double-it', '2', str(tests))
        with patch('poi_node.intent.test', side_effect=AssertionError('started')):
            board = self.dev(self.fake, 'project', 'work', 'double-it')[1]
        self.assertRegex(board['tasks'][1]['gates']['tests'], '^waiting')

    def test_a_program_that_fails_waits_for_the_owner(self):
        self.fake.models['worker:latest']['reply'] = lambda asked: '```python\nprint(\n```'
        self.dev(self.fake, 'project', 'new', 'Broken', '--goal', 'x')
        self.dev(self.fake, 'project', 'task', 'broken', 'Code', '--agent', 'backend-developer', '--do', 'Write it', '--language', 'python')
        code, shown, _ = self.dev(self.fake, 'project', 'work', 'broken')
        self.assertEqual((code, shown['done'][0]['state'], shown['for_the_owner']), (1, 'blocked', [1]))
        self.assertIn('compiles failed', shown['done'][0]['note'])

    def test_a_stopped_run_gives_the_task_back(self):
        with MemoryService(self.state, agent='user') as service:
            service.project_create('Stop', 'x')
            service.project_add('stop', 'Code', 'engineer', 'x')
            with patch.object(stack, 'converse', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                stack.work(service, Team(self.state, self.fake.url), 'stop')
            self.assertEqual(service.project_status('stop')['ready'], [1])

    def test_a_bad_plan_is_refused(self):
        bad = json.dumps({'tasks': [{'title': 'a', 'agent': 'nobody', 'task': 'b', 'needs': [], 'language': 'none'}]})
        self.fake.models['worker:latest']['reply'] = lambda asked: bad
        self.dev(self.fake, 'project', 'new', 'Bad', '--goal', 'x')
        code, _, error = self.dev(self.fake, 'project', 'plan', 'bad')
        self.assertNotEqual(code, 0)
        self.assertEqual(self.dev(self.fake, 'project', 'show', 'bad')[1]['tasks'], [], error)

    def test_only_the_manager_gets_project_tools(self):
        offered = {}
        for agent in ('project-manager', 'engineer'):
            def reply(asked, agent=agent):
                offered[agent] = {tool['function']['name'] for tool in asked.get('tools', [])}
                return 'Done.'
            self.fake.models['worker:latest']['reply'] = reply
            with MemoryService(self.state, agent='user') as service:
                converse(service, Team(self.state, self.fake.url).of(agent)[0], 'worker:latest', service.personas.get(agent), [], 'Hello')
        self.assertEqual(offered['project-manager'] - offered['engineer'], {'project_create', 'project_status', 'project_add', 'workshop_search'})

    def test_stack_and_build(self):
        shown = self.dev(self.fake, 'stack', '--setup')[1]
        self.assertEqual(shown['groups']['plan']['project-manager']['model'], 'worker:latest')
        self.assertEqual((len(shown['made']), self.dev(self.fake, 'stack', '--setup')[1]['made']), (len(personas.STACK), []))
        tests = self.state.parent/'double.toml'
        tests.write_text(TESTS, 'utf-8')
        self.fake.models['worker:latest']['reply'] = lambda asked: f'```python\n{DOUBLE}```'
        self.assertNotIn('workshop', str(self.dev(self.fake, 'build', str(tests), '--language', 'python')[1]))
        self.assertIn('algorithm:double-in-python@1', str(self.dev(self.fake, 'build', str(tests), '--language', 'python', '--run-tests')[1]))
        out = self.state.parent/'copy.py'
        self.assertEqual(self.dev(self.fake, 'workshop', 'show', 'algorithm:double-in-python', '--out', str(out))[0], 0)
        self.assertEqual(out.read_text('utf-8'), DOUBLE)


if __name__ == '__main__':
    unittest.main()
