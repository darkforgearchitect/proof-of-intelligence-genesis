import tempfile
import unittest
from pathlib import Path
from poi_node.regression_supervisor import RegressionSupervisor
class SupervisorTests(unittest.TestCase):
 def test_regression_and_insufficient_data(self):
  with tempfile.TemporaryDirectory() as d:
   with RegressionSupervisor(Path(d)/'metrics.db') as s:
    self.assertEqual(s.compare('a','coding','v1','v2')['status'],'insufficient_data')
    for i in range(3):
     s.record('a','coding','v1',f'b{i}',0.9,f'evidence-base-{i}')
     s.record('a','coding','v2',f'b{i}',0.6,f'evidence-new-{i}')
    s.change('a','v2','new prompt routing')
    result=s.propose_recovery('a','coding','v1','v2')
    self.assertTrue(result['created'])
    self.assertFalse(result['analysis']['causality_proven'])
    self.assertEqual(result['state'],'review_required')
if __name__=='__main__':unittest.main()
