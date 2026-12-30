import tempfile
import unittest
from pathlib import Path
from poi_node.dual_memory import DualMemory

class DualMemoryTests(unittest.TestCase):
    def test_short_to_long_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            w=Path(d)/'working.db'; p=Path(d)/'permanent.db'
            with DualMemory(w,p) as memory:
                mid=memory.remember_short('genesis','session-1','claim','reviewed observation')
                self.assertEqual(len(memory.recall_short('genesis','session-1')),1)
                with self.assertRaises(PermissionError):
                    memory.consolidate(mid,'reviewer','evidence')
                event=memory.consolidate(mid,'reviewer','evidence',approved=True)
                self.assertEqual(memory.consolidate(mid,'reviewer','evidence',approved=True),event)
                self.assertTrue(memory.verify_long()['ok'])
            with DualMemory(w,p) as memory:
                self.assertEqual(memory.recall_long('genesis','claim')['id'],event)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            with DualMemory(Path(d)/'w.db',Path(d)/'p.db') as memory:
                a=memory.remember_short('n','s','topic','first')
                memory.consolidate(a,'owner','source',approved=True)
                b=memory.remember_short('n','s','topic','second')
                with self.assertRaises(ValueError):
                    memory.consolidate(b,'owner','source',approved=True)

if __name__=='__main__':
    unittest.main()
