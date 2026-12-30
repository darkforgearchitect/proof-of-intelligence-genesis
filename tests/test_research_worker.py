import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from poi_node.research_worker import ResearchWorker

class ResearchWorkerTests(unittest.TestCase):
    def test_approval_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'research.db'
            with ResearchWorker(path) as worker:
                with self.assertRaises(PermissionError):
                    worker.run('research')
                with patch('poi_node.research_worker.google_grounding',return_value=[{'provider':'google_grounding','url':'https://<scrubbed-url-domain>/article','title':'Study'}]):
                    report=worker.run('research',approved=True)
                self.assertEqual(report['verified_claims'],0)
                self.assertEqual(report['candidate_count'],1)
            with ResearchWorker(path) as worker:
                self.assertEqual(len(worker.candidates(report['run_id'])),1)

if __name__=='__main__':
    unittest.main()
