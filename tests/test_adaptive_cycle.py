import tempfile
import unittest
from poi_node.adaptive_cycle import AdaptiveLearningCycle
class AdaptiveTests(unittest.TestCase):
 def test_regression_to_reviewed_proposal(self):
  with tempfile.TemporaryDirectory() as d:
   with AdaptiveLearningCycle(d) as system:
    for i in range(3):
     system.benchmark('genesis','coding','v1',f'case{i}',0.9,f'baseline{i}')
     system.benchmark('genesis','coding','v2',f'case{i}',0.5,f'candidate{i}')
    report=system.analyze_and_plan('genesis','coding','v1','v2')
    self.assertTrue(report['recovery']['created'])
    self.assertEqual(report['proposal']['state'],'awaiting_owner_approval')
    with self.assertRaises(PermissionError):system.queue_reviewed_experiment(report['proposal'])
    self.assertTrue(system.cycle.journal.verify()['ok'])
if __name__=='__main__':unittest.main()
