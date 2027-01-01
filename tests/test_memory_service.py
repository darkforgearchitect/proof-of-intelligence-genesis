import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from poi_node import memory_cli
from poi_node.cognitive_mind import CognitiveMind
from poi_node.mcp_server import LEGACY, META, McpServer
from poi_node.memory_service import MemoryService
from poi_node.observer import Observer
from poi_node.regression_supervisor import RegressionSupervisor
from poi_node.ollama import OllamaError
from poi_node.semantic_index import OllamaEmbedder, SemanticIndex, _unit


class FakeEmbedder:
    """Maps words with one meaning onto one axis, so meaning can be tested without a model."""
    AXES = (('car', 'vehicle', 'automobile'), ('money', 'cost', 'price'), ('other',))
    model = 'fake'

    def __init__(self):
        self.embedded, self.broken = [], False

    def _vector(self, text):
        if self.broken:
            raise OllamaError('model stopped')
        words = text.lower().replace(':', ' ').split()
        return _unit([sum(word in axis for word in words) + .01 for axis in self.AXES])

    def query(self, text):
        return self._vector(text)

    def documents(self, texts):
        self.embedded += texts
        return [self._vector(text) for text in texts]


class ServiceCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def service(self, **options):
        service = MemoryService(self.root, **options)
        self.addCleanup(service.close)
        return service

    def support(self, service, note_id):
        service.notes.attach_evidence(note_id, 'source', 'text', 'supports')
        service.notes.review(note_id, 'person', 'supported', 'checked')

    def number(self, saved):
        return int(saved['ref'].partition(':')[2])


class MemoryTests(ServiceCase):
    def test_notes_persist_and_stay_unverified(self):
        with MemoryService(self.root, agent='one') as first:
            first.remember('db choice', 'We chose PostgreSQL 16')
        service = self.service(agent='two')
        hit = service.search('which PostgreSQL version')['results'][0]
        self.assertEqual((hit['subject'], hit['trust'], hit['matched']), ('db choice', 'unverified', ['words']))
        self.assertTrue(service.remember('db choice', 'We chose PostgreSQL 16')['already_known'])
        self.assertEqual(service.remember('db choice', 'We chose PostgreSQL 17')['version'], 2)
        self.assertEqual([note['text'][-2:] for note in service.recall('db choice')['notes']], ['17', '16'])

    def test_unreviewed_note_cannot_hide_reviewed_knowledge(self):
        service = self.service()
        self.support(service, self.number(service.remember('limit', 'The timeout limit is 300')))
        service.remember('limit', 'The timeout limit is 5')
        self.assertEqual({(hit['text'][-3:], hit['trust']) for hit in service.search('timeout limit')['results']}, {('300', 'reviewed'), ('s 5', 'unverified')})
        self.assertEqual([row['content'][-3:] for row in service.notes.search('default', 'timeout')], ['300'])

    def test_long_term_claims_and_retractions(self):
        service = self.service()
        service.memory.permanent.forge('default', 'speed', 'measured speed is 10', 'local')
        self.assertEqual(service.remember('speed', 'measured speed is 12')['differs_from']['text'], 'measured speed is 10')
        self.assertEqual([hit['ref'] for hit in service.search('measured speed')['results']], ['claim:1', 'note:1'])
        service.notes.review(1, 'person', 'retracted', 'wrong')
        self.assertEqual([hit['ref'] for hit in service.search('measured speed')['results']], ['claim:1'])
        with self.assertRaises(ValueError):
            service.propose(1)

    def test_namespaces_are_separate(self):
        secret = self.service(namespace='private')
        note = self.number(secret.remember('plan', 'launch in May'))
        secret.send('all', 'hello')
        other = self.service(namespace='public', agent='other')
        self.assertEqual(other.search('launch plan')['results'], [])
        self.assertEqual((other.recall('plan')['notes'], other.inbox()['messages'], other.report()['findings']), ([], [], []))
        with self.assertRaises(ValueError):
            other.propose(note)

    def test_proposal_reaches_the_signing_workflow_once(self):
        service = self.service()
        note = self.number(service.remember('topic', 'claim text'))
        first = service.propose(note)
        self.assertEqual(service.propose(note)['working_id'], first['working_id'])
        self.assertEqual(service.memory.working_memory(first['working_id'])['content'], 'claim text')
        self.assertIsNone(service.recall('topic')['long_term'])

    def test_bad_arguments_and_names(self):
        service = self.service()
        for name, arguments in (('memory_search', {}), ('memory_search', {'question': ' '}), ('memory_search', {'question': 'x', 'limit': 0}), ('memory_search', {'question': 'x', 'limit': True}),
                                ('memory_search', {'question': 'x', 'namespace': 'private'}), ('memory_search', {'question': 'x' * 1001}), ('memory_remember', {'subject': 's', 'text': 5}), ('memory_search', [])):
            with self.subTest(arguments=str(arguments)[:40]), self.assertRaises(ValueError):
                service.call(name, arguments)
        for name in ('all', '', 'a b', '../x', 'x' * 65):
            with self.assertRaises(ValueError):
                MemoryService(self.root, agent=name)
        reader = self.service(read_only=True)
        self.assertEqual([spec['name'] for spec in reader.specs()], ['memory_search', 'memory_recall', 'lounge_read', 'language_guide', 'workshop_search', 'workshop_get', 'project_status', 'observer_report'])
        with self.assertRaises(KeyError):
            reader.call('memory_remember', {'subject': 's', 'text': 't'})


class MessageTests(ServiceCase):
    def test_delivery(self):
        a, b, c = (self.service(agent=name) for name in ('a', 'b', 'c'))
        sent = a.send('b', 'can you check this?')['message_id']
        a.send('all', 'to everyone')
        got = b.inbox()['messages']
        self.assertEqual([(m['from'], m['text']) for m in got], [('a', 'can you check this?'), ('a', 'to everyone')])
        self.assertEqual(b.inbox()['messages'], [])
        self.assertEqual(len(b.inbox(include_read=True)['messages']), 2)
        self.assertEqual([m['text'] for m in c.inbox()['messages']], ['to everyone'])
        self.assertEqual(a.inbox()['messages'], [])
        b.send('a', 'done', reply_to=sent)
        self.assertEqual(a.inbox()['messages'][0]['reply_to'], sent)

    def test_long_inbox_is_paged_in_order(self):
        a, b = self.service(agent='a'), self.service(agent='b')
        for number in range(45):
            a.send('b', str(number))
            a.remember(f's{number}', 'unrelated journal event')
        pages = [b.inbox() for _ in range(4)]
        self.assertEqual([len(page['messages']) for page in pages], [20, 20, 5, 0])
        self.assertEqual([page['more'] for page in pages], [True, True, False, False])
        self.assertEqual([m['text'] for page in pages for m in page['messages']], [str(n) for n in range(45)])


class SemanticTests(ServiceCase):
    def test_finds_by_meaning_and_ranks_both_first(self):
        service = self.service(embedder=FakeEmbedder())
        service.remember('garage', 'the automobile is red')
        service.remember('budget', 'price was high')
        found = service.search('vehicle')['results']
        self.assertEqual((found[0]['subject'], found[0]['matched']), ('garage', ['meaning']))
        self.assertGreater(found[0]['similarity'], .9)
        self.assertEqual(service.search('automobile')['results'][0]['matched'], ['words', 'meaning'])

    def test_each_text_is_embedded_once(self):
        embedder = FakeEmbedder()
        service = self.service(embedder=embedder)
        for number in range(5):
            service.remember(f's{number}', f'car {number}')
        with mock.patch.object(service.semantic, 'rank', wraps=lambda q, t, build=2: SemanticIndex.rank(service.semantic, q, t, build)):
            self.assertEqual([service.search('vehicle').get('not_yet_indexed') for _ in range(4)], [3, 1, None, None])
        self.assertEqual((service.build_index(), len(embedder.embedded)), ({'indexed': 5}, 5))

    def test_words_still_work_when_the_model_fails(self):
        embedder = FakeEmbedder()
        service = self.service(embedder=embedder)
        service.remember('garage', 'the automobile is red')
        embedder.broken = True
        result = service.search('automobile')
        self.assertEqual(result['results'][0]['subject'], 'garage')
        self.assertIn('model stopped', result['meaning_search'])

    def test_ollama_client(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, body))
                status, reply = (404, b'{"error":"model not found"}') if body['model'] == 'gone' else (200, json.dumps({'embeddings': [[3, 4]] * len(body['input'])}).encode())
                self.send_response(status)
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *_):
                pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            with mock.patch.dict('os.environ', {'http_proxy': 'http://127.0.0.1:1'}):
                self.assertEqual([round(x, 3) for x in OllamaEmbedder('nomic-embed-text:latest', url).query('q')], [.6, .8])
            self.assertEqual(requests[0], ('/api/embed', {'model': 'nomic-embed-text:latest', 'input': ['search_query: q'], 'truncate': True}))
            with self.assertRaisesRegex(OllamaError, 'model not found'):
                OllamaEmbedder('gone', url).query('q')
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
        with self.assertRaises(OllamaError):
            OllamaEmbedder('m', url).query('q')
        for remote in ('http://example.com', 'https://127.0.0.1', 'http://127.0.0.1.example.com'):
            with self.assertRaises(ValueError):
                OllamaEmbedder('m', remote)


class ObserverTests(ServiceCase):
    def kinds(self, service):
        return [item['kind'] for item in service.report()['findings']]

    def test_note_against_claim_and_dismissal(self):
        service = self.service()
        service.memory.permanent.forge('default', 'speed', 'speed is 10', 'local')
        service.remember('speed', 'speed is 12')
        finding = service.report()['findings'][0]
        self.assertEqual((finding['kind'], finding['subject']), ('differs', 'speed'))
        service.observer.dismiss(finding['id'], 'rounding')
        self.assertEqual(self.kinds(service), [])
        service.remember('speed', 'speed is 99')  # new fact, so it is raised again
        self.assertEqual(self.kinds(service), ['differs'])
        service.remember('speed', 'speed is 10')
        self.assertEqual(self.kinds(service), [])

    def test_reviews_and_evidence(self):
        service = self.service()
        note = self.number(service.remember('a', 'first'))
        self.support(service, note)
        self.assertEqual(self.kinds(service), [])
        service.notes.attach_evidence(note, 'paper', 'it is false', 'contradicts')
        self.assertEqual(self.kinds(service), ['contradiction'])
        service.remember('a', 'second')
        self.assertEqual(self.kinds(service), ['unreviewed-change'])

    def test_repeated_unanswered_questions(self):
        service = self.service()
        service.search('What is the Frobnicator setting?')
        self.assertEqual(self.kinds(service), [])
        service.search('what is the frobnicator  setting?')
        self.assertEqual(self.kinds(service), ['gap'])
        service.remember('frobnicator', 'set to 3')
        self.assertEqual(self.kinds(service), [])

    def test_regression_against_the_best_earlier_revision(self):
        with RegressionSupervisor(self.root/'regressions.db') as supervisor:
            for revision, score in (('v1', .7), ('v2', .9), ('v3', .72)):
                for benchmark in 'abc':
                    supervisor.record('default', 'reasoning', revision, benchmark, score, 'ref')
        finding = self.service().report()['findings'][0]
        self.assertEqual((finding['kind'], finding['level']), ('regression', 'serious'))
        self.assertIn('v3 scores 0.180 lower than v2', finding['detail'])

    def test_calibration_and_expiring_proposals(self):
        with CognitiveMind(self.root/'cognition.db') as mind:
            for number in range(10):
                mind.evaluate_prediction('default', 'coding', .9, 0)
                mind.evaluate_prediction('default', 'maths', .9, 1)
        service = self.service()
        service.propose(self.number(service.remember('topic', 'claim')))
        self.assertEqual([(f['kind'], f['level'], f['subject']) for f in service.report()['findings']], [('calibration', 'warning', 'coding'), ('proposal', 'info', 'topic')])
        service.memory.working.execute('UPDATE working_memories SET expires_at=created_at+3600')
        self.assertIn(('proposal', 'warning'), [(f['kind'], f['level']) for f in service.report()['findings']])

    def test_never_writes_other_databases_and_survives_a_bad_one(self):
        with Observer(self.root) as observer:
            self.assertEqual(observer.scan(), {'new': 0, 'resolved': 0, 'errors': []})
            self.assertEqual({path.name.partition('.db')[0] for path in self.root.iterdir()}, {'observer'})
            service = self.service()
            service.memory.permanent.forge('default', 's', 'one', 'local')
            service.remember('s', 'two')
            observer.scan()
            (self.root/'regressions.db').write_bytes(b'junk' * 500)
            def unreadable(_):
                raise ValueError('unreadable')
            with mock.patch.object(Observer, '_notes', unreadable):
                scan = observer.scan()
            self.assertEqual((len(scan['errors']), scan['resolved']), (2, 0))
            self.assertEqual(len(observer.findings()), 1)


class McpTests(ServiceCase):
    MODERN = {META + 'protocolVersion': '2026-07-28', META + 'clientCapabilities': {}}

    def exchange(self, *messages, **options):
        lines = b''.join(m if isinstance(m, bytes) else json.dumps(m).encode() + b'\n' for m in messages)
        out = io.BytesIO()
        McpServer(self.service(**options)).serve(io.BytesIO(lines), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def request(self, number, method, params=None):
        return {'jsonrpc': '2.0', 'id': number, 'method': method, **({'params': params} if params is not None else {})}

    def test_handshake_clients(self):
        call = {'name': 'memory_remember', 'arguments': {'subject': 'größe', 'text': '量子 ok'}}
        start, tools, saved, pong = self.exchange(self.request(1, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'x', 'version': '1'}}),
                                                 {'jsonrpc': '2.0', 'method': 'notifications/initialized'}, self.request(2, 'tools/list'), self.request('c', 'tools/call', call), self.request(4, 'ping'))
        self.assertEqual((start['result']['protocolVersion'], pong['result']), ('2025-06-18', {}))
        self.assertEqual(len(tools['result']['tools']), 17)
        self.assertNotIn('resultType', tools['result'])
        self.assertEqual((saved['id'], json.loads(saved['result']['content'][0]['text'])['trust']), ('c', 'unverified'))
        self.assertEqual(self.service().recall('größe')['notes'][0]['text'], '量子 ok')
        self.assertEqual(self.exchange(self.request(1, 'initialize', {'protocolVersion': '1999-01-01'}))[0]['result']['protocolVersion'], LEGACY[0])

    def test_stateless_clients(self):
        found, tools, called, gone, wrong, bare = self.exchange(
            self.request(1, 'server/discover', {'_meta': self.MODERN}), self.request(2, 'tools/list', {'_meta': self.MODERN}),
            self.request(3, 'tools/call', {'_meta': self.MODERN, 'name': 'memory_search', 'arguments': {'question': 'x'}}), self.request(4, 'ping', {'_meta': self.MODERN}),
            self.request(5, 'tools/list', {'_meta': {**self.MODERN, META + 'protocolVersion': '2099-01-01'}}), self.request(6, 'tools/list', {'_meta': {META + 'protocolVersion': '2026-07-28'}}))
        for reply in (found, tools, called):
            self.assertEqual((reply['result']['resultType'], reply['result']['_meta'][META + 'serverInfo']['name']), ('complete', 'poi-memory'))
        self.assertIn('2026-07-28', found['result']['supportedVersions'])
        self.assertIn('ttlMs', tools['result'])
        self.assertEqual([reply['error']['code'] for reply in (gone, wrong, bare)], [-32601, -32022, -32602])
        self.assertEqual(wrong['error']['data']['requested'], '2099-01-01')

    def test_bad_input_never_ends_the_session(self):
        replies = self.exchange(b'{nope\n', b'[]\n', b'\n', b'\xff\xfe\n', b'[' * 200_000 + b'\n', b'"' + b'x' * 2_000_000 + b'"\n', {'jsonrpc': '2.0', 'id': 1}, {'jsonrpc': '2.0', 'id': 9, 'result': {}},
                                self.request(2, 'nope'), self.request(3, 'tools/call', {'name': 'nope'}), self.request(4, 'tools/call', {'name': 'memory_search', 'arguments': {}}), self.request(5, 'tools/list', []), self.request(6, 'ping'))
        self.assertEqual([reply.get('error', {}).get('code') for reply in replies], [-32700, -32600, -32700, -32700, -32600, -32600, -32601, -32602, None, -32602, None])
        self.assertTrue(replies[8]['result']['isError'])
        self.assertIn('needs: question', replies[8]['result']['content'][0]['text'])

    def test_unexpected_failure_is_reported_without_details(self):
        with mock.patch.object(MemoryService, 'search', side_effect=RuntimeError('C:/secret')), mock.patch('sys.stderr', new_callable=io.StringIO) as log:
            reply = self.exchange(self.request(1, 'tools/call', {'name': 'memory_search', 'arguments': {'question': 'x'}}))[0]
        self.assertEqual(reply['error'], {'code': -32603, 'message': 'internal error'})
        self.assertIn('C:/secret', log.getvalue())

    def test_as_a_process(self):
        done = subprocess.run([sys.executable, '-m', 'poi_node.memory_cli', '--state', str(self.root/'new'), 'serve', '--read-only'], input=json.dumps(self.request(1, 'tools/list')).encode() + b'\n',
                              capture_output=True, timeout=30, cwd=Path(__file__).parent.parent)
        self.assertEqual((done.returncode, done.stderr, len(json.loads(done.stdout)['result']['tools'])), (0, b'', 8))


class CommandTests(ServiceCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch('sys.stdout', out), mock.patch('sys.stderr', out):
            code = memory_cli.main(['--state', str(self.root), *args])
        return code, json.loads(out.getvalue())

    def test_note_review_and_observe(self):
        self.assertEqual(self.run_cli('remember', 'topic', 'fact')[1]['ref'], 'note:1')
        self.assertEqual(self.run_cli('review', '1', 'supported', '--reviewer', 'me', '--why', 'read it')[0], 1)  # no source
        self.assertEqual(self.run_cli('review', '1', 'supported', '--reviewer', 'me', '--why', 'read it', '--source', 'paper')[1]['status'], 'supported')
        self.assertEqual(self.run_cli('search', 'fact')[1]['results'][0]['trust'], 'reviewed')
        self.run_cli('remember', 'topic', 'changed')
        finding = self.run_cli('observe')[1]['findings'][0]
        self.assertEqual(self.run_cli('dismiss', str(finding['id']), '--reason', 'fine')[0], 0)
        self.assertEqual(self.run_cli('observe')[1]['findings'], [])
        self.assertEqual(self.run_cli('index')[1]['type'], 'ValueError')
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertEqual(memory_cli.main(['--state', str(self.root/'typo'), 'observe']), 1)
        self.assertFalse((self.root/'typo').exists())


if __name__ == '__main__':
    unittest.main()
