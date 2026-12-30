import tempfile
import unittest
from pathlib import Path
from poi_node.persistent_memory import MemoryStore

class PersistentMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'memory.db'
        self.store = MemoryStore(self.path)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_versions_and_restart(self):
        first = self.store.remember('genesis','claim','one')
        second = self.store.remember('genesis','claim','two')
        self.assertEqual((first['version'],second['version']),(1,2))
        self.store.attach_evidence(second['id'],'reference','independent record','supports')
        self.store.review(second['id'],'human-reviewer','supported','Reviewed source')
        self.store.close()
        self.store = MemoryStore(self.path)
        self.assertEqual(self.store.recall('genesis','claim')[0]['content'],'two')
        self.assertTrue(self.store.verify()['ok'])

    def test_unverified_excluded(self):
        self.store.remember('genesis','hypothesis','not checked')
        self.assertEqual(self.store.recall('genesis'),[])
        self.assertEqual(len(self.store.recall('genesis',supported_only=False)),1)

    def test_evidence_required(self):
        item = self.store.remember('genesis','claim','test')
        with self.assertRaises(ValueError):
            self.store.review(item['id'],'reviewer','supported','No evidence')

    def test_queue(self):
        self.store.queue_learning('genesis','subject','recheck')
        task = self.store.lease_task()
        self.assertIsNotNone(task)
        self.assertIsNone(self.store.lease_task())
        self.store.finish_task(task['id'])
        self.assertIsNone(self.store.lease_task())

if __name__ == '__main__':
    unittest.main()
