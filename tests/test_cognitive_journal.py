import tempfile
import unittest
from pathlib import Path
from poi_node.cognitive_journal import CognitiveJournal
class JournalTests(unittest.TestCase):
 def test_replay_and_idempotency(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'events.db'
   with CognitiveJournal(path) as journal:
    event=journal.publish('key1','genesis','research','finding',{'status':'unverified'})
    self.assertEqual(event,journal.publish('key1','genesis','research','finding',{'status':'unverified'}))
    with self.assertRaises(ValueError):journal.publish('key1','genesis','research','finding',{'status':'supported'})
    self.assertEqual(len(journal.pending('analyst','genesis')),1)
    journal.acknowledge('analyst','genesis',event)
   with CognitiveJournal(path) as journal:
    self.assertEqual(journal.pending('analyst','genesis'),[])
    self.assertTrue(journal.verify()['ok'])
if __name__=='__main__':unittest.main()
