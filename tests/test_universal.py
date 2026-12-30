import unittest
from poi_node.universal import PoIBridge,Interaction
class UniversalTests(unittest.TestCase):
 def setUp(self):self.b=PoIBridge(':memory:')
 def tearDown(self):self.b.close()
 def test_consent(self):
  x=Interaction('a','question','answer','task')
  self.assertEqual(self.b.context(x)['status'],'consent_required')
  with self.assertRaises(PermissionError):self.b.propose_knowledge('A valid claim awaiting evidence',False)
 def test_feedback_and_claim(self):
  cid=self.b.propose_knowledge('A claim with no verified sources yet',True)
  self.assertEqual(self.b.knowledge_status(cid)['status'],'unverified')
  result=self.b.record_feedback('a','reasoning','v1',True)
  self.assertEqual(result['successes'],1)
if __name__=='__main__':unittest.main()
