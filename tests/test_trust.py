import tempfile
import unittest
from pathlib import Path
from poi_node.forged_memory import ForgedMemoryLedger
from poi_node.trust import create_signing_key,load_private_key,sign_checkpoint,verify_checkpoint,EvaluatorRegistry,ArtifactVault

class TrustTests(unittest.TestCase):
    def test_signed_checkpoint_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            pub=create_signing_key(root/'private.key')
            with ForgedMemoryLedger(root/'ledger.db') as ledger:
                ledger.forge('genesis','topic','claim','reviewer')
                doc=sign_checkpoint(ledger,load_private_key(root/'private.key'),'genesis','eval-1','Lead Evaluator')
            registry=EvaluatorRegistry(root/'identities.db')
            try:
                registry.enroll('eval-1','Lead Evaluator',pub)
                self.assertTrue(registry.verify(doc))
                doc['payload']['entries']=999
                self.assertFalse(registry.verify(doc))
            finally:
                registry.close()

    def test_private_artifact_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            file=root/'research.txt'
            file.write_text('research artifact')
            vault=ArtifactVault(root/'private-artifacts')
            result=vault.preserve(file)
            self.assertTrue(vault.verify(result['sha256']))

if __name__=='__main__':
    unittest.main()
