import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from poi_node import library, memory_cli
from poi_node.memory_service import MemoryService

TOPIC = {'title': 'T', 'reviewed': '2026-12-31', 'areas': [
    {'id': 'a', 'title': 'Area A', 'queries': ['q'], 'terms': ['qubit'], 'gaps': ['Nobody has built it.'],
     'papers': [{'source': '10.1/x', 'title': 'Known', 'year': 2020, 'venue': 'J', 'evidence': 'demonstrated', 'finding': 'It worked.'}]},
    {'id': 'b', 'title': 'Area B'}]}


def work(doi, title='A qubit paper', source='journal', venue='J', abstract='We measured a qubit'):
    return {'doi': f'https://doi.org/{doi}', 'display_name': title, 'publication_year': 2024, 'type': 'article',
            'primary_location': {'source': {'type': source, 'display_name': venue}},
            'abstract_inverted_index': {word: [place] for place, word in enumerate(abstract.split())}}


def answer(*works):
    return lambda url, timeout: io.BytesIO(json.dumps({'results': works}).encode())


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = MemoryService(self.root/'state', 'lab')
        self.addCleanup(self.service.close)

    def test_built_in_topics_are_complete(self):
        for name in library.names():
            seen = set()
            for area in library.load(name)['areas']:
                self.assertTrue(area.get('papers') or area.get('gaps'))
                for paper in area['papers']:
                    self.assertIn(paper['evidence'], (*library.EVIDENCE, 'company statement', 'incident report', 'guidance'))
                    self.assertRegex(paper['source'], r'^(10\.\d{4,}/\S+|https://\S+)$')
                    self.assertNotIn(paper['source'], seen)
                    seen.add(paper['source'])

    def test_learning_is_sourced_unverified_and_repeatable(self):
        self.assertEqual(library.learn(self.service, TOPIC), {'a': {'added': 2, 'fetched': 0}, 'b': {'added': 0, 'fetched': 0}})
        self.assertEqual(library.learn(self.service, TOPIC)['a']['added'], 0)
        note = self.service.recall('a: 10.1/x')['notes'][0]
        self.assertEqual((note['text'], note['trust']), ('Evidence: DEMONSTRATED. It worked. Source: Known (2020, J) https://doi.org/10.1/x', 'unverified'))

    def test_a_correction_is_not_overwritten(self):
        library.learn(self.service, TOPIC)
        self.service.remember('a: 10.1/x', 'My correction')
        self.assertEqual(library.learn(self.service, TOPIC)['a']['added'], 0)
        self.assertEqual(self.service.recall('a: 10.1/x')['notes'][0]['text'], 'My correction')

    def test_fetch_keeps_relevant_moderated_sources(self):
        works = [work('10.1/a'), work('10.1/b', source='repository', venue='Zenodo'), work('10.1/c', source='repository', venue='arXiv (Cornell University)'),
                 work('10.1/d', title='Bread', abstract='Flour and water'), {**work('10.1/e'), 'doi': None}, work('10.1/f', title='<i>Qubit</i> &amp; more')]
        found = library.fetch('q', ['Qubit'], answer(*works))
        self.assertEqual([paper['source'] for paper in found], ['10.1/a', '10.1/c', '10.1/f'])
        self.assertEqual((found[0]['abstract'], found[2]['title']), ('We measured a qubit', 'Qubit & more'))

    def test_fetch_failures(self):
        def fails(error):
            return mock.Mock(side_effect=error)
        limited = urllib.error.HTTPError('u', 429, 'm', {}, None)
        self.addCleanup(limited.close)
        for opener, text in ((fails(limited), 'later'), (fails(OSError('down')), 'down'), (lambda *_, **__: io.BytesIO(b'<html>'), 'could not')):
            with self.assertRaisesRegex(library.LibraryError, text):
                library.fetch('q', [], opener)

    def test_fetched_papers_are_labelled_and_limited(self):
        def find(query, terms):
            return library.fetch(query, terms, answer(work('10.1/x'), *(work(f'10.1/{n}') for n in range(5))))
        self.assertEqual(library.learn(self.service, TOPIC, 'a', 2, find=find)['a'], {'added': 2, 'fetched': 2})
        self.assertIn('Evidence: NOT CLASSIFIED', self.service.recall('a: 10.1/0')['notes'][0]['text'])
        ollama = mock.Mock(**{'post.return_value': {'message': {'content': '{"evidence":"simulated"}'}}})
        library.learn(self.service, TOPIC, 'a', 1, ollama, 'm', find)
        self.assertIn('SIMULATED (judged from the abstract by m, may be wrong)', self.service.recall('a: 10.1/2')['notes'][0]['text'])
        self.assertEqual(ollama.post.call_count, 1)  # known papers are not judged again

    def test_topic_files(self):
        path = self.root/'mine.json'
        path.write_text(json.dumps(TOPIC), encoding='utf-8')
        self.assertEqual(library.load(str(path)), TOPIC)
        for broken in ('{', '[]', '{"areas":[{"id":"A B","title":"x"}]}', '{"areas":[{"id":"a","title":"x","papers":[{}]}]}', '{"areas":[{"id":"a","title":"x","terms":"qubit"}]}'):
            path.write_text(broken, encoding='utf-8')
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                library.load(str(path))
        for missing in ('nothing', '../quantum'):
            with self.assertRaises(ValueError):
                library.load(missing)
        with self.assertRaises(ValueError):
            library.learn(self.service, TOPIC, 'zzz')

    def test_command(self):
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            for args in (['learn'], ['learn', 'quantum', '--area', 'neglectons'], ['search', 'neglecton']):
                self.assertEqual(memory_cli.main(['--state', str(self.root/'state'), '--namespace', 'q', *args]), 0)
        self.assertIn('has been observed', out.getvalue())
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertEqual(memory_cli.main(['--state', str(self.root/'state'), 'learn', 'quantum', '--papers', '51']), 1)


if __name__ == '__main__':
    unittest.main()
