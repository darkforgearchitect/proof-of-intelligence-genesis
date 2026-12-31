import sqlite3,unittest
from poi_node.learning import learn_claim,observe,assess,update_skill,competence
class LearningTests(unittest.TestCase):
 def setUp(self):self.c=sqlite3.connect(':memory:');self.addCleanup(self.c.close)
 def test_claim_redundancy_and_contestation(self):
  x=learn_claim(self.c,'An independently testable research statement')
  self.assertEqual(assess(self.c,x)['status'],'unverified')
  observe(self.c,x,'google','src1','https://<scrubbed-url-domain>/1','supports','evidence one')
  observe(self.c,x,'crossref','src2','https://<scrubbed-url-domain>/2','supports','evidence two')
  self.assertEqual(assess(self.c,x)['status'],'supported')
  observe(self.c,x,'reviewer','src3','https://<scrubbed-url-domain>/3','contradicts','counterexample')
  self.assertEqual(assess(self.c,x)['status'],'contested')
 def test_competence(self):
  update_skill(self.c,'genesis','coding','v1',True);update_skill(self.c,'genesis','coding','v1',False)
  self.assertEqual(competence(self.c,'genesis','coding','v1')['posterior_mean'],0.5)
if __name__=='__main__':unittest.main()
