import hashlib,sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from poi_node.__main__ import connect,record,verify,report
class GenesisTests(unittest.TestCase):
 def test_bootstrap_and_integrity(self):
  with tempfile.TemporaryDirectory() as d:
   c=connect(':memory:');self.addCleanup(c.close);artifact=Path(d)/'real.txt';artifact.write_text('actual test output')
   a=SimpleNamespace(agent='genesis',benchmark='unit',version='v1',artifact=str(artifact),evaluator='reviewer',metric='pass_rate',value=1.0,unit='ratio',samples=1,passed=True)
   record(c,a);self.assertTrue(verify(c)['valid']);self.assertEqual(report(c,'genesis')[0]['evaluations'],1)
   with self.assertRaises(sqlite3.DatabaseError):c.execute('DELETE FROM entries')
 def test_empty_ledger(self):
  c=connect(':memory:');self.addCleanup(c.close)
  self.assertEqual(verify(c)['checked'],0)
if __name__=='__main__':unittest.main()
