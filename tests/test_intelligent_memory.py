import tempfile
import unittest
from pathlib import Path
from poi_node.persistent_memory import MemoryStore
from poi_node.intelligent_memory import IntelligentMemory,LearningPlanner

class IntelligenceMemoryTests(unittest.TestCase):
    def test_reviewed_retrieval_and_approval(self):
        with tempfile.TemporaryDirectory() as d:
            with MemoryStore(Path(d)/'mind.db') as store:
                item=store.remember('genesis','quantum material','Measured lattice property',0.8)
                store.attach_evidence(item['id'],'lab','measured value','supports')
                self.assertEqual(IntelligentMemory(store).retrieve('genesis','quantum lattice'),[])
                store.review(item['id'],'reviewer','supported','Reviewed')
                hits=IntelligentMemory(store).retrieve('genesis','quantum lattice')
                self.assertEqual(len(hits),1)
                planner=LearningPlanner(store)
                p=planner.propose('genesis','quantum material','repeat measurement','benchmark')
                with self.assertRaises(PermissionError):
                    planner.approve_and_queue(p)
                self.assertEqual(planner.approve_and_queue(p,owner_approved=True)['state'],'queued')

if __name__=='__main__':
    unittest.main()
