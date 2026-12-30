import base64
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from poi_node.runtime_v2 import GovernanceRuntime
from poi_node.trust import EvaluatorRegistry,canonical

class RuntimeV2Tests(unittest.TestCase):
 def test_signed_approval_and_benchmark(self):
  with tempfile.TemporaryDirectory() as d:
   registry=EvaluatorRegistry(Path(d)/'registry.db')
   key=Ed25519PrivateKey.generate()
   pub=base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
   registry.enroll('owner','Owner',pub,role='owner')
   runtime=GovernanceRuntime(Path(d)/'runtime.db',registry)
   try:
    cases=[{'id':'a','expected':'pass','actual':'pass'}]
    digest=hashlib.sha256(canonical({'suite':'suite','revision':'v1','cases':cases})).hexdigest()
    payload=runtime.approval_payload('approval-1',digest,'owner',int(time.time())+600)
    sig=base64.b64encode(key.sign(canonical(payload))).decode()
    runtime.register_approval(payload,sig)
    self.assertEqual(runtime.benchmark('suite','v1',cases,'approval-1')['accuracy'],1.0)
    with self.assertRaises(PermissionError):runtime.benchmark('suite','v1',cases,'approval-1')
    self.assertEqual(runtime.telemetry()['evaluations'][0]['samples'],1)
   finally:runtime.close();registry.close()
if __name__=='__main__':unittest.main()
