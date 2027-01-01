import io
import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
from poi_node import dev, documents, market, stack
from poi_node.mcp_server import McpServer
from poi_node.memory_service import TOOLS as SERVICE_TOOLS
from poi_node.security_scan import refuse_personal
from poi_node.stations import choose
from poi_node.toolbox import STACKS, TOOLS, blueprint
from tests.test_workshop import Case

KNOWN_FAKE = '078-05-1120'  # printed on sample cards in 1938 and never valid since
STATION_TOOLS = {'station_options', 'station_create', 'station_show', 'station_change'}


class StationCase(Case):
    def maker(self, **options):
        return self.service(**{'agent': 'maker', 'stations': self.root/'places', **options})

    def call(self, service, tool, **given):
        return service.call(tool, given)


class StationTests(StationCase):
    def test_lists_are_changed_or_replaced(self):
        self.assertEqual(choose(['go', 'html'], '+rust, -html'), ['go', 'rust'])
        self.assertEqual(choose(['go', 'html'], 'python'), ['python'])
        self.assertEqual(choose(['go'], 'none'), [])
        for asked, message in (('+go html', 'mixes two forms'), ('-rust', 'not in the list')):
            with self.assertRaisesRegex(ValueError, message):
                choose(['go'], asked)

    def test_every_stack_can_be_made_with_a_plan(self):
        service = self.maker()
        for name in STACKS:
            with self.subTest(name):
                made = self.call(service, 'station_create', name=f'my-{name}', stack=name, goal='Something useful')
                self.assertEqual(made['based_on'], f'stack:{name}')
                self.assertTrue((self.root/'places'/f'my-{name}'/'AGENTS.md').is_file())
                self.assertEqual((self.root/'places'/f'my-{name}'/'CLAUDE.md').read_text('utf-8'), '@AGENTS.md\n')
                if STACKS[name].get('workflow'):
                    self.assertEqual(made['project']['ready'][:1], [1])
        self.assertEqual(len(self.call(service, 'station_show')['workstations']), len(STACKS))

    def test_an_agent_chooses_and_changes_its_stack(self):
        service = self.maker()
        made = self.call(service, 'station_create', name='shop', stack='go-service', languages='+python', tools='+ruff', agents='+#business -developer', packages='requests', workflow='none', starter='none')
        self.assertEqual((made['languages'][-1], made['tools'][-1]['name'], 'project' in made), ('python', 'ruff', False))
        self.assertIn('legal-drafter', made['agents'])
        self.assertNotIn('developer', made['agents'])
        self.assertEqual(made['python_packages']['names'], ['ruff', 'requests'])
        self.assertIn('go test ./...', (self.root/'places'/'shop'/'AGENTS.md').read_text('utf-8'))
        changed = self.call(service, 'station_change', name='shop', tools='node', packages='none')
        self.assertEqual(([tool['name'] for tool in changed['tools']], list(changed['commands'])), (['node'], ['node-test']))
        for given, message in (({}, 'say what to change'), ({'tools': '+hammer'}, 'no tool'), ({'agents': '+wizard'}, 'no agent named'), ({'agents': '+#wizards'}, 'no group'), ({'languages': '+klingon'}, 'klingon'),
                               ({'packages': '--index-url=http://x'}, 'mixes|not in the list'), ({'packages': 'git+https://x/y'}, 'not a package name'), ({'packages': './here'}, 'not a package name')):
            with self.subTest(given), self.assertRaisesRegex(ValueError, message):
                self.call(service, 'station_change', name='shop', **given)
        self.assertEqual(self.call(service, 'station_show', name='shop')['tools'][0]['name'], 'node')

    def test_a_failed_start_leaves_nothing(self):
        service = self.maker()
        for given, message in (({'name': '../out'}, 'small letters'), ({'name': 'a', 'stack': 'nothing'}, 'nothing'), ({'name': 'a', 'goal': 'x', 'workflow': 'unheard-of'}, 'unheard-of'), ({'name': 'a', 'starter': 'no-such'}, 'no framework:no-such'),
                               ({'name': 'a', 'goal': f'Use {KNOWN_FAKE}'}, 'Social Security')):
            with self.subTest(given), self.assertRaisesRegex(ValueError, message):
                self.call(service, 'station_create', **given)
        self.assertEqual((self.call(service, 'station_show'), service.projects.workspaces.all(), service.projects.all()), ({'workstations': []}, [], []))
        self.assertFalse((self.root/'places'/'a').exists() or (self.root/'out').exists())
        (self.root/'places'/'mine').mkdir(parents=True)
        (self.root/'places'/'mine'/'work.txt').write_text('keep', 'utf-8')
        with self.assertRaisesRegex(ValueError, 'not empty'):
            self.call(service, 'station_create', name='mine')
        self.assertEqual((self.root/'places'/'mine'/'work.txt').read_text('utf-8'), 'keep')
        empty = self.root/'places'/'empty'
        empty.mkdir()
        with mock.patch.object(service.projects, 'create', side_effect=ValueError('no')), self.assertRaises(ValueError):
            self.call(service, 'station_create', name='empty', goal='x')
        self.assertTrue(empty.is_dir())  # it was there before, so it stays

    def test_closing_keeps_the_files(self):
        service = self.maker()
        self.call(service, 'station_create', name='shop', goal='Sell tea')
        folder = self.root/'places'/'shop'
        self.assertEqual(service.stations.remove('shop')['files_stay_in'], str(folder.resolve()))
        self.assertTrue((folder/'AGENTS.md').is_file())
        self.assertEqual(service.project_status('shop')['name'], 'shop')
        with self.assertRaisesRegex(ValueError, 'no workstation'):
            service.stations.show('shop')

    def test_a_stack_with_commands_needs_a_person(self):
        service = self.maker()
        details = json.dumps({'tools': ['git'], 'commands': {'hello': [sys.executable, '-c', 'print(40 + 2)']}})
        ref = self.call(service, 'workshop_publish', kind='stack', title='Own', summary='Says hello', details=details)['ref']
        with self.assertRaisesRegex(ValueError, 'a person must read and accept it'):
            self.call(service, 'station_create', name='own', stack=ref)
        service.workshop.accept(ref, 'owner', 'read it', service.personas)
        self.call(service, 'station_create', name='own', stack=ref)
        self.assertEqual(service.stations.run('own', 'hello', 'owner')['output'], '42')
        plain = self.call(service, 'workshop_publish', kind='stack', title='Plain', summary='Only known tools', details='{"tools": ["python"]}')['ref']
        self.assertEqual(self.call(service, 'station_create', name='plain', stack=plain)['tools'][0]['name'], 'python')
        for wrong in ('{"tools": ["hammer"]}', '{"commands": {"x": "rm -r ."}}', '{"shell": true}', '[]'):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.call(service, 'workshop_publish', kind='stack', title='Wrong', summary='Wrong', details=wrong)

    def test_commands_report_what_happened(self):
        service = self.maker(commands=True)
        self.call(service, 'station_create', name='shop', stack='full-stack-python')
        done = self.call(service, 'station_run', name='shop', command='python-test')
        self.assertEqual((done['state'], done['exit_code']), ('passed', 0), done['output'])
        broken = 'import unittest\n\n\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(1, 2)\n'
        self.call(service, 'workspace_write', workspace='shop', file='tests/test_broken.py', text=broken)
        done = self.call(service, 'station_run', name='shop', command='python-test')
        self.assertEqual((done['state'], '1 != 2' in done['output'], str(self.root) in done['output']), ('failed', True, False))
        self.assertEqual([run['code'] for run in self.call(service, 'station_show', name='shop')['last_runs']], [1, 0])
        with self.assertRaisesRegex(ValueError, 'no command'):
            self.call(service, 'station_run', name='shop', command='python -c pass')
        with mock.patch.dict(TOOLS['python'], commands={'test': ['no-such-program']}):
            self.assertIn('not installed', self.call(service, 'station_run', name='shop', command='python-test')['output'])
        with mock.patch.dict(TOOLS['python'], commands={'test': ['{python}', '-c', 'import time; time.sleep(30)']}):
            self.assertIn('stopped after 1', service.stations.run('shop', 'python-test', 'owner', 1)['state'])

    def test_starters_pass_their_own_tests(self):
        service = self.maker(commands=True)
        for name, program, command in (('node-service', 'node', 'node-test'), ('go-service', 'go', 'go-test'), ('rust-tool', 'cargo', 'rust-test'), ('token-and-nft', 'forge', 'foundry-test')):
            with self.subTest(name):
                if shutil.which(program) is None:
                    self.skipTest(f'{program} is not installed')
                if program == 'node' and int(subprocess.run(['node', '--version'], capture_output=True, text=True).stdout[1:].split('.')[0]) < 20:
                    self.skipTest('the starter needs Node.js 20')
                self.call(service, 'station_create', name=name, stack=name)
                done = self.call(service, 'station_run', name=name, command=command)
                self.assertEqual(done['state'], 'passed', done['output'])

    def test_installing_is_shown_first(self):
        service = self.maker()
        self.call(service, 'station_create', name='shop', tools='ruff', packages='requests==2.32.5')
        with mock.patch('poi_node.stations.start', return_value=(0, '', '')) as start:
            self.assertIn('nothing installed yet', service.stations.setup('shop')['state'])
            start.assert_not_called()
            service.stations.setup('shop', install=True)
        self.assertEqual(start.call_args.args[0][-4:], ['--only-binary', ':all:', 'ruff', 'requests==2.32.5'])
        self.assertFalse([name for name in SERVICE_TOOLS if 'setup' in name or 'install' in name])  # no tool installs

    def test_tools_appear_only_when_allowed(self):
        def names(**options):
            return {tool['name'] for tool in self.service(agent='maker', **options).specs()}
        new = STATION_TOOLS | {'station_run', 'package_fill', 'market_snapshot'}
        self.assertFalse(names() & new)
        self.assertEqual(names(stations=self.root/'places') & new, STATION_TOOLS | {'package_fill'})
        self.assertEqual(names(commands=True) & new, set())
        self.assertEqual(names(stations=self.root/'places', commands=True, market=True) & new, new)
        self.assertEqual(names(stations=self.root/'places', read_only=True) & new, {'station_options', 'station_show'})
        reply = io.BytesIO()
        McpServer(self.service(agent='maker')).serve(io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'station_create', 'arguments': {'name': 'x'}}}).encode() + b'\n'), reply)
        self.assertIn(b'error', reply.getvalue().lower())
        self.assertFalse((self.root/'x').exists())

    def test_other_folders_stay_closed(self):
        owner = self.service(agent='owner')
        owner.projects.workspaces.add('private', self.root/'private', {'plan.md': 'secret'})
        service = self.maker()
        self.call(service, 'station_create', name='shop')
        self.assertEqual([item['name'] for item in self.call(service, 'workspace_files')['workspaces']], ['shop'])
        for tool, given in (('workspace_files', {}), ('workspace_read', {'file': 'plan.md'}), ('workspace_write', {'file': 'new.md', 'text': 'x'}), ('package_fill', {'package': 'business-plan', 'facts': '{}', 'folder': 'x', 'blanks': True})):
            for name in ('private', 'workspace:private'):
                with self.subTest(tool, name=name), self.assertRaisesRegex(ValueError, 'closed'):
                    self.call(service, tool, workspace=name, **given)
        self.assertIn('secret', json.dumps(self.maker(workspaces=True).call('workspace_read', {'workspace': 'private', 'file': 'plan.md'})))

    def test_two_sessions_cannot_make_the_same(self):
        one, two = self.maker(), self.maker(agent='other')
        self.call(one, 'station_create', name='shop')
        with self.assertRaisesRegex(ValueError, 'already'):
            self.call(two, 'station_create', name='shop')
        with mock.patch('poi_node.stations.MOST', 1), self.assertRaisesRegex(ValueError, 'already 1'):
            self.call(two, 'station_create', name='more')
        self.assertTrue((self.root/'places'/'shop'/'AGENTS.md').is_file())


class PackageTests(StationCase):
    def facts(self, package):
        sample = {'text': 'Example', 'number': '1,000', 'date': '2027-03-01'}
        return {name: sample[field['kind']] for name, field in package['fields'].items()}

    def test_every_package_can_be_filled(self):
        for name, package in documents.built_in().items():
            with self.subTest(name):
                made = documents.fill(package, self.facts(package), as_html=True)
                self.assertEqual(made['blank'], [])
                for file, text in made['files'].items():
                    self.assertNotIn('{{', text)
                    if file.endswith('.md'):
                        self.assertIn('**Draft, ', text[:20])
                        self.assertIn(package['review'], text)
                        self.assertIn('<blockquote><strong>Draft', made['files'][file.removesuffix('.md') + '.html'])
                self.assertNotRegex(json.dumps(made['files']), r'(?i)guaranteed (?:profit|return)')

    def test_missing_facts_are_asked_and_never_invented(self):
        package = documents.built_in()['business-plan']
        facts = self.facts(package)
        first = next(iter(facts))
        del facts[first]
        with self.assertRaisesRegex(ValueError, f'missing: {first} .*never invent'):
            documents.fill(package, facts)
        made = documents.fill(package, facts, blanks=True)
        self.assertEqual(made['blank'], [first])
        self.assertIn(f'[BLANK: {package["fields"][first]["ask"]}]', ''.join(made['files'].values()))

    def test_wrong_facts_are_refused(self):
        package = documents.checked({'review': 'A lawyer checks it.', 'fields': {'who': {'ask': 'Who?'}, 'sum': {'ask': 'How much?', 'kind': 'number'}, 'day': {'ask': 'When?', 'kind': 'date'}}, 'files': {'a.md': '# For {{who}}\n\n{{sum}} on {{day}}'}})
        good = {'who': '<script>x</script>', 'sum': 1000, 'day': '2027-03-01'}
        made = documents.fill(package, good, as_html=True)['files']
        self.assertIn('1000 on March 1, 2027', made['a.md'])
        self.assertNotIn('<script>', made['a.html'])
        for change, message in (({'sum': '$5'}, 'must be a number'), ({'day': '1 March'}, 'must be a date'), ({'who': '{{sum}}'}, 'marks a blank'), ({'other': 'x'}, 'no field'), ({'who': KNOWN_FAKE}, 'Social Security'), ({'who': ['x']}, 'must be text')):
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                documents.fill(package, {**good, **change})
        for wrong in ({'files': {'../a.md': '{{who}}{{sum}}{{day}}'}}, {'files': {'a.md': '{{nobody}}'}}, {'files': {'a.md': '{{who}}'}}, {'review': ''}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                documents.checked({**package, **wrong})

    def test_tables_lists_and_links_become_pages(self):
        shown = documents.page('# Title & more\n\n| a | b |\n| - | - |\n| 1 | **2** |\n\n- one\n- two\n\n[site](https://example.com) [bad](javascript:x)')
        for part in ('<title>Title &amp; more</title>', '<th>a</th>', '<td><strong>2</strong></td>', '<li>two</li>', '<a href="https://example.com">site</a>', '[bad](javascript:x)'):
            self.assertIn(part, shown)

    def test_an_agent_fills_a_package_once(self):
        service = self.maker()
        self.call(service, 'station_create', name='firm', stack='business-documents')
        facts = self.facts(documents.built_in()['business-plan'])
        given = {'package': 'business-plan', 'workspace': 'firm', 'facts': json.dumps(facts), 'folder': 'plan'}
        made = self.call(service, 'package_fill', **given, html=True)
        self.assertTrue(all((self.root/'places'/'firm'/file).is_file() for file in made['written']))
        self.assertIn('review', made)
        with self.assertRaisesRegex(ValueError, 'exists'):
            self.call(service, 'package_fill', **given)
        for change, message in (({'facts': '{'}, 'JSON object'), ({'package': 'workflow:feature'}, 'not a package'), ({'folder': '../x'}, 'not a usable file name')):
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                self.call(service, 'package_fill', **{**given, 'folder': 'other', **change})
        self.assertFalse((self.root/'places'/'firm'/'other').exists())


class PersonalTests(StationCase):
    def test_identity_numbers_are_kept_nowhere(self):
        service = self.maker()
        self.call(service, 'station_create', name='firm', goal='Found a company')
        for tool, given in (('memory_remember', {'subject': 'Owner', 'text': KNOWN_FAKE}), ('message_send', {'to': 'all', 'text': f'My SSN is {KNOWN_FAKE.replace("-", " ")}'}), ('workspace_write', {'workspace': 'firm', 'file': 'a.md', 'text': KNOWN_FAKE}),
                            ('project_create', {'title': 'x', 'goal': KNOWN_FAKE}), ('project_add', {'project': 'firm', 'title': 'x', 'agent': 'developer', 'task': KNOWN_FAKE}), ('project_update', {'project': 'firm', 'task': 1, 'state': 'todo', 'note': KNOWN_FAKE}),
                            ('workshop_publish', {'kind': 'agent', 'title': 'x', 'summary': 'y', 'details': KNOWN_FAKE})):
            with self.subTest(tool), self.assertRaisesRegex(ValueError, 'Social Security') as refused:
                self.call(service, tool, **given)
            self.assertNotIn('1120', str(refused.exception))
        for file in (self.root/'state').rglob('*'):
            if file.is_file():
                self.assertNotIn(KNOWN_FAKE.encode(), file.read_bytes(), file)

    def test_other_numbers_are_fine(self):
        refuse_personal('000-00-0000', '2027-01-01', '619-555-0100', 'order 1234-56-78901', '0x078051120', 'EIN 12-3456789', None)


class MarketTests(unittest.TestCase):
    def test_numbers_come_with_source_time_and_limits(self):
        coin = {'name': 'Coin', 'symbol': 'C', 'market_cap_rank': 1, 'current_price': 2.5, 'market_cap': 10, 'total_volume': 5, 'price_change_percentage_24h_in_currency': -1.0}
        with mock.patch('poi_node.market.urllib.request.OpenerDirector.open', side_effect=AssertionError('not used')), mock.patch('poi_node.market._get', return_value=[coin]):
            shown = market.snapshot('largest')
        self.assertEqual((shown['coins'][0]['name'], shown['coins'][0]['price_usd']), ('Coin', 2.5))
        self.assertIn('CoinGecko', shown['source'])
        self.assertTrue(shown['at'] and shown['limits'])
        with self.assertRaisesRegex(ValueError, 'trending'):
            market.snapshot('moon')


class CommandTests(StationCase):
    def dev(self, *command, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(dev.main(['--state', str(self.root/'state'), *map(str, command)]), code, out.getvalue())
        return json.loads(out.getvalue() or '{}')

    def test_from_station_to_documents(self):
        self.assertIn('token-and-nft', [item['name'] for item in self.dev('station', 'options')['stacks']])
        made = self.dev('station', 'new', 'firm', self.root/'firm', '--stack', 'business-documents', '--goal', 'Found a company', '--agents=+developer')
        self.assertIn('developer', made['agents'])
        self.assertEqual(self.dev('station', 'list')['workstations'][0]['name'], 'firm')
        self.assertEqual(self.dev('station', 'change', 'firm', '--tools=python')['tools'][0]['name'], 'python')
        self.assertEqual(self.dev('station', 'run', 'firm', 'python-test', code=1)['state'], 'failed')  # there are no tests yet
        file = self.root/'facts.json'
        self.dev('package', 'facts', 'business-plan', '--out', file)
        asked = json.loads(file.read_text('utf-8'))
        self.assertEqual(set(asked) - {'_read_me', '_questions'}, set(documents.built_in()['business-plan']['fields']))
        before = file.read_text('utf-8')
        with redirect_stderr(io.StringIO()) as errors:
            self.dev('package', 'facts', 'business-plan', '--out', file, code=1)
            self.dev('package', 'fill', 'business-plan', file, '--workspace', 'firm', code=1)
        self.assertIn('may hold your answers', errors.getvalue())
        self.assertIn('facts are missing', errors.getvalue())
        self.assertEqual(file.read_text('utf-8'), before)
        self.assertTrue(self.dev('package', 'fill', 'business-plan', file, '--workspace', 'firm', '--blanks')['blank'])
        self.assertEqual(self.dev('station', 'remove', 'firm')['closed'], 'firm')

    def test_planning_uses_the_team_of_the_workstation(self):
        service = self.maker()
        self.call(service, 'station_create', name='shop', goal='Sell tea', workflow='none', languages='go', agents='project-manager developer', tools='go')
        planned = {'tasks': [{'title': 'Shop', 'agent': 'developer', 'task': 'Write it', 'needs': [], 'language': 'go', 'file': 'shop.go'}]}
        ollama = mock.Mock(context=4096, **{'post.return_value': {'message': {'content': json.dumps(planned)}}})
        board = stack.plan(service, mock.Mock(**{'of.return_value': (ollama, 'model')}), 'shop')
        self.assertEqual(board['tasks'][0]['agent'], 'developer')
        asked = ollama.post.call_args.args[1]
        fields = asked['format']['properties']['tasks']['items']['properties']
        self.assertEqual((fields['agent']['enum'], fields['language']['enum']), (['project-manager', 'developer'], ['none', 'go']))
        self.assertIn('Tools: go', asked['messages'][1]['content'])


if __name__ == '__main__':
    unittest.main()
