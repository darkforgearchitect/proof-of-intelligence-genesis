import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from poi_node.__main__ import connect,record
from poi_node.advanced import audit_artifacts,export_checkpoint,verify_checkpoint
class AdvancedTests(unittest.TestCase):
 def test_audit_and_checkpoint(self):
  with tempfile.TemporaryDirectory() as d:
   artifact=Path(d)/'result.json';artifact.write_text('{"passed":true}')
   c=connect(':memory:');self.addCleanup(c.close);record(c,SimpleNamespace(agent='genesis',benchmark='test',version='v1',artifact=str(artifact),evaluator='reviewer',metric='pass_rate',value=1.0,unit='ratio',samples=1,passed=True))
   self.assertTrue(audit_artifacts(c)['valid'])
   checkpoint=Path(d)/'checkpoint.json';export_checkpoint(c,checkpoint);self.assertTrue(verify_checkpoint(c,checkpoint))
   artifact.write_text('changed');self.assertFalse(audit_artifacts(c)['valid'])
 def test_empty_checkpoint(self):
  with tempfile.TemporaryDirectory() as d:
   c=connect(':memory:');self.addCleanup(c.close);p=Path(d)/'head.json';export_checkpoint(c,p);self.assertTrue(verify_checkpoint(c,p))
if __name__=='__main__':unittest.main()
