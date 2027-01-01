import sqlite3,unittest
from poi_node.intelligence_metrics import add,report
class MetricsTests(unittest.TestCase):
 def setUp(self):self.c=sqlite3.connect(':memory:');self.addCleanup(self.c.close)
 def entry(self,domain,i,score=0.8,contamination='cleared'):
  add(self.c,entry_id=str(i),agent_id='genesis',domain=domain,benchmark_id='test-'+domain,benchmark_version='v1',split='held_out',score=score,sample_count=30,evidence_hash=format(i,'064x'),reviewer_id='human',contamination_status=contamination)
 def test_domain_coverage(self):
  self.entry('reasoning',1);self.entry('coding',2);self.entry('research',3)
  self.assertIsNone(report(self.c,'genesis')['index_0_100'])
  self.entry('planning',4);self.assertEqual(report(self.c,'genesis')['index_0_100'],80.0)
 def test_contamination_excluded(self):
  self.entry('reasoning',1,contamination='suspected')
  self.assertEqual(report(self.c,'genesis')['covered_domains'],0)
 def test_invalid_score(self):
  with self.assertRaises(ValueError):self.entry('coding',1,score=1.5)
if __name__=='__main__':unittest.main()
