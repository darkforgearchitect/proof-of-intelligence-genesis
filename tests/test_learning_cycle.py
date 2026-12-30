import tempfile
import unittest
from poi_node.learning_cycle import LearningCycle
class LearningCycleTests(unittest.TestCase):
 def test_observation_feedback_and_persistence(self):
  with tempfile.TemporaryDirectory() as d:
   with LearningCycle(d) as cycle:
    result=cycle.observe('genesis','s1','topic','preliminary finding')
    self.assertTrue(result['knowledge_gap'])
    self.assertEqual(result['evidence_status'],'unverified')
    with self.assertRaises(PermissionError):cycle.request_consolidation(result['working_id'],'reviewer','source')
    cycle.record_evidence_review('genesis','topic','source','reviewer','supported')
    self.assertEqual(cycle.evaluate('genesis','research',0.8,1)['samples'],1)
   with LearningCycle(d) as cycle:
    self.assertTrue(cycle.journal.verify()['ok'])
    self.assertEqual(cycle.cognition.calibration('genesis','research')['samples'],1)
if __name__=='__main__':unittest.main()
