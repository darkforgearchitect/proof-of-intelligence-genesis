import sqlite3,unittest
from poi_node.mind import init,queue,next_task,finish,decide
class MindTests(unittest.TestCase):
 def setUp(self):self.c=sqlite3.connect(':memory:',isolation_level=None);self.addCleanup(self.c.close);init(self.c)
 def test_lifecycle(self):
  tid=queue(self.c,'research','claim-1');task=next_task(self.c)
  self.assertEqual(task['task_id'],tid);finish(self.c,tid,'Reviewed evidence')
  self.assertIsNone(next_task(self.c))
 def test_review(self):
  result=decide(self.c,'claim-1','approved','human-reviewer','Source evidence checked')
  self.assertEqual(result['decision'],'approved')
 def test_bounds(self):
  with self.assertRaises(ValueError):queue(self.c,'research','x',priority=99)
if __name__=='__main__':unittest.main()
