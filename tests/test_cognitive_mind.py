import tempfile
import unittest
from pathlib import Path
from poi_node.cognitive_mind import CognitiveMind
class CognitiveMindTests(unittest.TestCase):
 def test_episode_calibration_and_governance(self):
  with tempfile.TemporaryDirectory() as d:
   with CognitiveMind(Path(d)/'cognition.db') as mind:
    mind.episode('genesis','session','research','inconclusive')
    self.assertEqual(len(mind.recall_episodes('genesis')),1)
    mind.evaluate_prediction('genesis','research',0.8,1)
    self.assertAlmostEqual(mind.calibration('genesis','research')['brier_score'],0.04)
    self.assertFalse(mind.conscience_check('genesis','deploy worker','external impact',True)['may_execute'])
if __name__=='__main__':unittest.main()
