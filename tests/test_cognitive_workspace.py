import unittest
from poi_node.cognitive_workspace import CognitiveWorkspace,Thought,EvidenceGate
class WorkspaceTests(unittest.TestCase):
 def test_exchange_bounded(self):
  ws=CognitiveWorkspace(capacity=4,max_rounds=2)
  ws.register('evidence-gate',EvidenceGate())
  ws.publish(Thought('research','claim','candidate',5))
  output=ws.cycle()
  self.assertTrue(any(t.source=='evidence-gate' for t in output))
  self.assertLessEqual(len(ws.history),8)
 def test_capacity(self):
  ws=CognitiveWorkspace(capacity=1)
  ws.publish(Thought('a','b','c'))
  with self.assertRaises(OverflowError):ws.publish(Thought('a','b','d'))
if __name__=='__main__':unittest.main()
