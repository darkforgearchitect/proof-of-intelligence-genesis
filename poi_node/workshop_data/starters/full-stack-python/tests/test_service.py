"""Starts the service on a free port with a database of its own."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service import make_server  # noqa: E402


class ServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = make_server(str(Path(folder.name)/'tasks.db'))
        thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), thread.join(), self.server.server_close()))

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            data = body if isinstance(body, (str, type(None))) else json.dumps(body)
            connection.request(method, path, data, {**({'Content-Type': 'application/json'} if body is not None else {}), **{name.replace('_', '-'): value for name, value in headers.items()}})
            response = connection.getresponse()
            text = response.read().decode('utf-8')
            return response.status, json.loads(text) if response.getheader('Content-Type') == 'application/json' else text
        finally:
            connection.close()

    def test_a_task_from_start_to_end(self):
        status, task = self.ask('POST', '/api/tasks', {'title': '  Write   the "guide" '})
        self.assertEqual((status, task['title'], task['state'], task['version']), (201, 'Write the "guide"', 'todo', 1))
        status, moved = self.ask('PATCH', f'/api/tasks/{task["id"]}', {'state': 'doing', 'version': 1})
        self.assertEqual((status, moved['state'], moved['version']), (200, 'doing', 2))
        self.assertEqual(self.ask('GET', '/api/tasks?state=doing')[1]['tasks'], [moved])
        self.assertEqual(self.ask('GET', '/api/tasks?state=todo')[1]['tasks'], [])
        self.assertEqual(self.ask('DELETE', f'/api/tasks/{task["id"]}', {'version': 1})[0], 409)
        self.assertEqual(self.ask('DELETE', f'/api/tasks/{task["id"]}', {'version': 2})[0], 200)
        self.assertEqual(self.ask('GET', '/api/tasks')[1]['tasks'], [])

    def test_wrong_requests_change_nothing(self):
        self.ask('POST', '/api/tasks', {'title': 'Keep'})
        for expected, method, path, body in ((400, 'POST', '/api/tasks', {'title': ' '}), (400, 'POST', '/api/tasks', {'title': 'x' * 201}), (400, 'POST', '/api/tasks', {'title': 7}), (400, 'POST', '/api/tasks', '{'),
                                             (400, 'POST', '/api/tasks', []), (400, 'PATCH', '/api/tasks/1', {'state': 'gone', 'version': 1}), (400, 'PATCH', '/api/tasks/1', {'state': 'done'}),
                                             (400, 'PATCH', '/api/tasks/1', {'version': 1}), (404, 'PATCH', '/api/tasks/99', {'state': 'done', 'version': 1}), (413, 'POST', '/api/tasks', {'title': 'x' * 20_000}),
                                             (405, 'DELETE', '/api/tasks', {}), (404, 'GET', '/../service.py', None), (400, 'GET', '/api/tasks?state=gone', None)):
            with self.subTest(path=path, body=str(body)[:40]):
                status, answer = self.ask(method, path, body)
                self.assertEqual(status, expected)
                self.assertTrue(answer['error'])
        self.assertEqual([(task['title'], task['state']) for task in self.ask('GET', '/api/tasks')[1]['tasks']], [('Keep', 'todo')])

    def test_other_sites_cannot_use_it(self):
        self.assertEqual(self.ask('GET', '/api/tasks', Host='evil.example')[0], 403)
        self.assertEqual(self.ask('POST', '/api/tasks', {'title': 'x'}, Origin='http://evil.example')[0], 403)
        self.assertEqual(self.ask('POST', '/api/tasks', 'title=x', Content_Type='application/x-www-form-urlencoded')[0], 415)
        self.assertEqual(self.ask('GET', '/api/tasks')[1]['tasks'], [])

    def test_changes_are_limited(self):
        self.server.limit.most = 2
        self.assertEqual([self.ask('POST', '/api/tasks', {'title': 'x'})[0] for _ in range(3)], [201, 201, 429])
        self.assertEqual(self.ask('GET', '/api/tasks')[0], 200)

    def test_the_page_is_served(self):
        for path, part in (('/', '<title>Task board</title>'), ('/app.js', "'use strict'"), ('/style.css', ':root')):
            status, text = self.ask('GET', path)
            self.assertEqual(status, 200)
            self.assertIn(part, text)


if __name__ == '__main__':
    unittest.main()
