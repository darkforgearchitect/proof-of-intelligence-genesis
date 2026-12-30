import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from poi_node.dashboard_http import DashboardServer, load_assets
from poi_node.dashboard_state import SOURCES, IntegrityMonitor, StateReader
from poi_node.forged_memory import ForgedMemoryLedger
from poi_node.governed_promotion import request_digest
from poi_node.memory_service import MemoryService
from poi_node.regression_supervisor import RegressionSupervisor
from test_governed_promotion import Crash, GovernedCase


class DashboardStateTests(GovernedCase):
    def setUp(self):
        super().setUp()
        (self.root/'vault').rename(self.root/'private-artifacts')
        self.vault.root = self.root/'private-artifacts'
        self.monitor = IntegrityMonitor(self.root)
        self.reader = StateReader(self.root, self.monitor)

    def titles(self):
        self.monitor.check()
        return [alert['title'] for alert in self.reader.snapshot()['alerts']]

    def test_reports_signed_changes(self):
        request, attestations, approval = self.ready()
        self.service.apply(request, attestations, approval)
        self.memory.permanent.forge('lab', 'other', 'x' * 900, 'local')
        self.monitor.check()
        state = json.loads(json.dumps(self.reader.snapshot(days=7)))
        self.assertEqual((state['integrity']['state'], state['alerts']), ('ok', []))
        self.assertEqual((state['ledger']['active_claims'], state['ledger']['namespaces']), (2, ['genesis', 'lab']))
        self.assertEqual([day['forge'] for day in state['ledger']['activity']], [0] * 6 + [2])
        local, signed = state['ledger']['events']
        self.assertEqual((signed['governed'], signed['evaluators'], signed['artifacts'], signed['reason']), (True, ['eval-a', 'eval-b'], 1, ''))
        self.assertEqual((local['governed'], len(local['claim']), local['truncated']), (False, 500, True))
        shown = state['governance']['requests'][0]
        self.assertEqual((shown['digest'], shown['kind'], shown['state'], shown['owner']), (request_digest(request), 'promotion', 'committed', 'owner'))
        self.assertEqual([e['subject'] for e in self.reader.snapshot(namespace='lab')['ledger']['events']], ['other'])
        self.assertNotIn('public_key', json.dumps(state))

    def test_integrity_alerts(self):
        self.service.apply(*self.ready())
        self.assertEqual(self.titles(), [])
        (self.vault.root/self.artifact).write_text('edited')
        self.assertEqual(self.titles(), ['1 applied change fails its audit'])
        self.memory.permanent.db.execute('DROP TRIGGER forged_no_update')
        self.memory.permanent.db.execute("UPDATE forged_events SET claim='tampered'")
        self.assertIn('Ledger hash chain is broken at event 1', self.titles())

    def test_governance_alerts(self):
        with mock.patch.object(ForgedMemoryLedger, 'forge', side_effect=Crash), self.assertRaises(Crash):
            self.service.apply(*self.ready())
        self.assertEqual(self.titles(), [])  # still within the normal time to finish
        self.runtime.db.execute('UPDATE promotions SET updated_at=updated_at-120')
        self.registry.revoke('owner', 'rotation')
        self.registry.revoke('eval-a', 'rotation')
        with RegressionSupervisor(self.root/'regressions.db') as supervisor:
            for revision, score in (('v1', .9), ('v2', .5)):
                for benchmark in 'abc':
                    supervisor.record('genesis', 'reasoning', revision, benchmark, score, 'ref')
            supervisor.propose_recovery('genesis', 'reasoning', 'v1', 'v2')
        self.assertEqual(self.titles(), ['1 authorized request was interrupted', '1 regression is waiting for review', 'No active owner', 'Fewer than two active evaluators'])
        self.assertIn('genesis reasoning (v1 to v2).', [a['action'] for a in self.reader.snapshot()['alerts']])


    def test_observer_findings_are_shown(self):
        self.assertIsNone(self.reader.snapshot()['observer'])
        with MemoryService(self.root) as service:
            note = service.notes.remember('default', 'topic', 'claim')
            service.notes.attach_evidence(note['id'], 'a', 'yes', 'supports')
            service.notes.attach_evidence(note['id'], 'b', 'no', 'contradicts')
            service.notes.review(note['id'], 'person', 'supported', 'ok')
            service.report()
        self.assertEqual(self.titles(), ['1 serious observer finding'])
        self.assertEqual(self.reader.snapshot()['observer']['findings'][0]['kind'], 'contradiction')


class DashboardIsolationTests(unittest.TestCase):
    def test_viewing_an_empty_directory_creates_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            reader = StateReader(temp)
            reader.integrity.check()
            state = reader.snapshot()
            self.assertEqual({source['state'] for source in state['sources'].values()}, {'missing'})
            self.assertEqual((state['integrity']['state'], state['alerts'], list(Path(temp).iterdir())), ('missing', [], []))

    def test_bad_databases_do_not_hide_good_ones(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with ForgedMemoryLedger(root/SOURCES['ledger']) as ledger:
                ledger.forge('n', 's', 'claim', 'r')
            (root/SOURCES['working']).write_bytes(b'not a database' * 100)
            with closing(sqlite3.connect(root/SOURCES['identities'])) as db:  # v0.4 schema, not migrated by viewing
                db.execute('CREATE TABLE evaluators (id TEXT PRIMARY KEY, label TEXT, public_key TEXT, enabled INTEGER)')
            state = StateReader(root).snapshot()
            self.assertEqual(state['ledger']['entries'], 1)
            self.assertEqual([a['title'] for a in state['alerts']], ['identities.db could not be read', 'working.db could not be read'])


class DashboardHttpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        web = Path(temp.name)/'web'
        (web/'assets').mkdir(parents=True)
        (web/'index.html').write_text('<!doctype html>')
        (web/'assets'/'app.js').write_text('1')
        (Path(temp.name)/'secret.html').write_text('secret')
        self.server = DashboardServer(StateReader(temp.name), load_assets(web), port=0, token='right')
        thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        quiet = mock.patch('poi_node.dashboard_http.Handler.log_message')
        quiet.start()
        self.addCleanup(quiet.stop)

    def get(self, path, method='GET', **headers):
        with closing(http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as connection:
            connection.request(method, path, headers={name.replace('_', '-'): value for name, value in headers.items()})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def test_state_requires_the_token(self):
        for headers in ({}, {'Authorization': 'Bearer wrong'}, {'Authorization': 'Basic right'}, {'Authorization': 'Bearer r\u00efght'.encode('latin-1')}):
            self.assertEqual(self.get('/api/v1/state', **headers)[0], 401)
        self.assertEqual(self.get('/api/v1/state?token=right')[0], 401)
        status, headers, body = self.get('/api/v1/state', Authorization='Bearer right')
        self.assertEqual((status, json.loads(body)['version'], headers['Cache-Control']), (200, 1, 'no-store'))
        self.assertEqual(self.get('/api/v1/state', Authorization='Bearer right', If_None_Match=headers['ETag'])[0], 304)

    def test_refuses_other_hosts_methods_and_files(self):
        self.assertEqual(self.get('/', Host='attacker.example')[0], 403)
        self.assertEqual(self.get('/api/v1/state', Host='attacker.example', Authorization='Bearer right')[0], 403)
        self.assertEqual(self.get('/api/v1/state', method='POST', Authorization='Bearer right')[0], 501)
        for path in ('/../secret.html', '/%2e%2e/secret.html', '/assets/../../secret.html'):
            self.assertEqual(self.get(path)[0], 404)

    def test_rejects_bad_filters(self):
        for query in ('days=5', 'days=x', 'days=99999999999'):
            self.assertEqual(self.get('/api/v1/state?' + query, Authorization='Bearer right')[0], 400)

    def test_serves_the_app_with_a_strict_policy(self):
        status, headers, _ = self.get('/')
        self.assertEqual((status, headers['Content-Type']), (200, 'text/html; charset=utf-8'))
        self.assertIn("script-src 'self'", headers['Content-Security-Policy'])
        self.assertEqual(self.get('/assets/app.js')[1]['Content-Type'], 'text/javascript; charset=utf-8')


if __name__ == '__main__':
    unittest.main()
