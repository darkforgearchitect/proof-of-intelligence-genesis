import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from poi_node import text_index
from poi_node.forged_memory import DDL, ForgedMemoryLedger
from poi_node.intelligent_memory import IntelligentMemory
from poi_node.persistent_memory import MemoryStore


class TextIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'state.db'

    def ledger(self):
        ledger = ForgedMemoryLedger(self.path)
        self.addCleanup(ledger.close)
        return ledger

    def store(self):
        store = MemoryStore(self.path)
        self.addCleanup(store.close)
        return store

    def supported(self, store, subject, content, confidence=0.5, namespace='n'):
        item = store.remember(namespace, subject, content, confidence)
        store.attach_evidence(item['id'], 'source', 'text', 'supports')
        store.review(item['id'], 'reviewer', 'supported', 'ok')
        return item['id']

    def subjects(self, rows):
        return [row['subject'] for row in rows]

    def test_finds_old_memories_among_many(self):
        store = self.store()
        self.supported(store, 'needle', 'superconducting threshold')
        for i in range(150):
            self.supported(store, f'filler {i}', 'ordinary threshold note')
        hits = IntelligentMemory(store).retrieve('n', 'superconducting threshold')
        self.assertEqual((hits[0].subject, len(hits)), ('needle', 5))
        self.assertGreater(hits[0].score, hits[1].score)

    def test_only_current_supported_memories_in_the_namespace(self):
        store = self.store()
        self.supported(store, 'versioned', 'lattice old')
        self.supported(store, 'versioned', 'lattice new')
        store.review(self.supported(store, 'withdrawn', 'lattice'), 'reviewer', 'retracted', 'wrong')
        self.supported(store, 'elsewhere', 'lattice', namespace='other')
        store.remember('n', 'unreviewed', 'lattice')
        self.assertEqual([row['content'] for row in store.search('n', 'lattice')], ['lattice new'])
        self.assertEqual(self.subjects(store.search('n', 'lattice', supported_only=False)), ['unreviewed', 'withdrawn', 'versioned'])

    def test_ranking_stemming_and_unicode(self):
        store = self.store()
        self.supported(store, 'other', 'mentions calibration once')
        self.supported(store, 'calibration', 'something else here')
        self.supported(store, 'Überwachung', 'Zuverlässigkeit größer; 量子')
        self.assertEqual(self.subjects(store.search('n', 'calibrated')), ['calibration', 'other'])
        for word in ('größer', 'überwachung', 'ÜBERWACHUNG', 'zuverlassigkeit', '量子'):
            self.assertEqual(self.subjects(store.search('n', word)), ['Überwachung'], word)

    def test_questions_are_never_query_syntax(self):
        store = self.store()
        self.supported(store, 'topic', 'plain words')
        for question in ('"', 'words" OR "x', 'subject:words*', 'NEAR(words)', "words'); DROP TABLE memories;--", 'words ' * 5000):
            self.assertEqual(self.subjects(store.search('n', question)), ['topic'] if 'words' in question else [])
        self.assertEqual(store.search('n', ' ?! '), [])

    def test_ledger_search_returns_only_active_claims(self):
        ledger = self.ledger()
        first = ledger.forge('n', 'recall', 'measured wrong value', 'r')
        ledger.correct(ledger.invalidate(first, 'reason', 'evidence', 'r'), 'measured right value', 'r')
        ledger.invalidate(ledger.forge('n', 'gone', 'measured', 'r'), 'reason', 'evidence', 'r')
        ledger.forge('other', 'far', 'measured', 'r')
        self.assertEqual([row['claim'] for row in ledger.search('measuring', 'n')], ['measured right value'])
        self.assertEqual(sorted(self.subjects(ledger.search('measuring'))), ['far', 'recall'])
        self.assertTrue(ledger.verify()['ok'])

    def test_existing_ledger_is_indexed_on_open(self):
        with mock.patch('poi_node.forged_memory.ensure_index'):
            with ForgedMemoryLedger(self.path) as old:
                old.forge('n', 'before', 'legacy claim', 'r')
                head = old.verify()['head']
        ledger = self.ledger()
        ledger.forge('n', 'after', 'legacy too', 'r')
        self.assertEqual(sorted(self.subjects(ledger.search('legacy'))), ['after', 'before'])
        self.assertEqual(ledger.head_at(1), head)
        with ForgedMemoryLedger(self.path, read_only=True) as reader:
            self.assertEqual(len(reader.search('legacy')), 2)

    def test_failed_append_leaves_no_index_entry(self):
        ledger = self.ledger()
        with self.assertRaises(RuntimeError), ledger._locked():
            ledger._append('n', 's', 'forge', 'phantom', None, '', '', 'r')
            raise RuntimeError
        self.assertEqual(ledger.search('phantom'), [])

    def test_storage_works_without_fts5(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.executescript(DDL)
            class NoFts:
                in_transaction = property(lambda self: db.in_transaction)
                def execute(self, sql, *args):
                    if 'fts5' in sql:
                        raise sqlite3.OperationalError('no such module: fts5')
                    return db.execute(sql, *args)
            text_index.ensure_index(NoFts(), 'forged_events', 'claim')
            self.assertFalse(db.in_transaction)


if __name__ == '__main__':
    unittest.main()
