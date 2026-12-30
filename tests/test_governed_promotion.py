import base64
import contextlib
import hashlib
import io
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from poi_node import governance_cli
from poi_node.adaptive_cycle import AdaptiveLearningCycle
from poi_node.dual_memory import DualMemory
from poi_node.forged_memory import ForgedMemoryLedger
from poi_node.governed_promotion import PromotionService, attestation_message, experiment_digest, request_digest
from poi_node.runtime_v2 import GovernanceRuntime
from poi_node.trust import ArtifactVault, EvaluatorRegistry, canonical, checkpoint_matches_ledger, sign_checkpoint


def public(key):
    return base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def signed(key, message):
    return base64.b64encode(key.sign(message)).decode()


class Crash(BaseException):
    """Simulated process death: not caught by any handler in the code under test."""


class GovernedCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.keys = {name: Ed25519PrivateKey.generate() for name in ('owner', 'eval-a', 'eval-b')}
        self.registry = EvaluatorRegistry(self.root/'identities.db')
        self.addCleanup(self.registry.close)
        for name, key in self.keys.items():
            self.registry.enroll(name, name, public(key), 'owner' if name == 'owner' else 'evaluator')
        self.runtime = GovernanceRuntime(self.root/'runtime.db', self.registry)
        self.addCleanup(self.runtime.close)
        self.memory = DualMemory(self.root/'working.db', self.root/'forged.db')
        self.addCleanup(self.memory.close)
        self.vault = ArtifactVault(self.root/'vault')
        self.service = PromotionService(self.memory, self.runtime, self.vault)
        (self.root/'evidence.txt').write_text('measured result')
        self.artifact = self.vault.preserve(self.root/'evidence.txt')['sha256']

    def make_request(self, subject='topic', content='claim'):
        return self.service.request(self.memory.remember_short('genesis', 's', subject, content), [self.artifact])

    def attest(self, request, *names):
        return [{'evaluator_id': n, 'decision': 'supported', 'signature': signed(self.keys[n], attestation_message(request, n))} for n in names]

    def approve(self, digest, name='approval', signer='owner'):
        payload = self.runtime.approval_payload(name, digest, signer, int(time.time()) + 600)
        self.runtime.register_approval(payload, signed(self.keys[signer], canonical(payload)))
        return name

    def ready(self, **kwargs):
        request = self.make_request(**kwargs)
        return request, self.attest(request, 'eval-a', 'eval-b'), self.approve(request_digest(request))

    def pending_approvals(self):
        return self.runtime.telemetry()['pending_approvals']


class PromotionTests(GovernedCase):
    def test_promotes_once_with_provenance(self):
        request, attestations, approval = self.ready()
        result = self.service.promote(request, attestations, approval)
        self.assertEqual(result['state'], 'committed')
        self.assertEqual(self.service.promote(request, attestations, approval), result)
        event = self.memory.recall_long('genesis', 'topic')
        self.assertEqual((event['claim'], event['reviewer']), ('claim', 'owner'))
        self.assertEqual(json.loads(event['evidence']), {'artifacts': [self.artifact], 'approval_id': approval, 'evaluators': ['eval-a', 'eval-b']})
        self.assertEqual(self.memory.verify_long()['entries'], 1)
        self.assertTrue(self.service.audit()['ok'])
        self.assertEqual(self.runtime.telemetry()['promotions'], {'committed': 1})
        self.assertEqual(self.runtime.db.execute('SELECT content FROM promotions').fetchone()[0], '')

    def test_quorum_failures_do_not_use_the_approval(self):
        request, attestations, approval = self.ready()
        other = self.make_request('other')
        for bad in ([], attestations[:1], attestations[:1] * 2, self.attest(other, 'eval-a', 'eval-b'),
                    attestations[:1] + [{'evaluator_id': 'eval-b', 'decision': 'supported'}, None]):
            with self.subTest(bad=bad), self.assertRaises(PermissionError):
                self.service.promote(request, bad, approval)
        self.assertEqual(self.pending_approvals(), 1)
        self.assertEqual(self.service.promote(request, attestations, approval)['state'], 'committed')

    def test_owner_cannot_count_towards_quorum(self):
        request, _, approval = self.ready()
        with self.assertRaises(PermissionError):
            self.service.promote(request, self.attest(request, 'eval-a', 'owner'), approval)

    def test_approval_for_another_request_is_refused(self):
        request, attestations, _ = self.ready()
        approval = self.approve(request_digest(self.make_request('other')), 'approval-2')
        with self.assertRaises(PermissionError):
            self.service.promote(request, attestations, approval)

    def test_altered_request_or_evidence_is_refused(self):
        request, attestations, approval = self.ready()
        with self.assertRaises(ValueError):
            self.service.promote({**request, 'content_sha256': '0' * 64}, attestations, approval)
        with self.assertRaises(ValueError):
            self.service.request(request['working_id'], ['f' * 64])
        (self.vault.root/self.artifact).write_text('edited')
        with self.assertRaises(ValueError):
            self.service.promote(request, attestations, approval)
        self.assertEqual(self.pending_approvals(), 1)

    def test_existing_long_term_memory_is_not_overwritten(self):
        self.memory.permanent.forge('genesis', 'topic', 'earlier', 'reviewer')
        with self.assertRaises(ValueError):
            self.service.promote(*self.ready())
        self.assertEqual(self.pending_approvals(), 1)

    def test_audit_detects_lost_evidence(self):
        self.service.promote(*self.ready())
        (self.vault.root/self.artifact).unlink()
        audit = self.service.audit()
        self.assertFalse(audit['ok'])
        self.assertEqual(audit['failures'][0]['artifact'], self.artifact)


class RecoveryTests(GovernedCase):
    def crash_at(self, target, method):
        args = self.ready()
        with mock.patch.object(target, method, side_effect=Crash), self.assertRaises(Crash):
            self.service.promote(*args)
        return args

    def test_recovers_from_a_crash_at_each_write(self):
        for target, method in ((ForgedMemoryLedger, 'forge'), (DualMemory, 'mark_promoted'), (PromotionService, '_close')):
            with self.subTest(method=method):
                self.setUp()
                request, _, _ = self.crash_at(target, method)
                self.assertEqual([r['state'] for r in self.service.recover()], ['committed'])
                self.assertEqual(self.service.recover(), [])
                self.assertEqual(self.memory.verify_long()['entries'], 1)
                self.assertIsNotNone(self.memory.working_memory(request['working_id'])['promoted_event_id'])
                self.assertTrue(self.service.audit()['ok'])

    def test_recovery_survives_working_memory_expiry(self):
        self.crash_at(ForgedMemoryLedger, 'forge')
        self.memory.working.execute('DELETE FROM working_memories')
        self.assertEqual(self.service.recover()[0]['state'], 'committed')

    def test_recovery_rejects_revoked_signers(self):
        for name in ('owner', 'eval-a'):
            with self.subTest(name=name):
                self.setUp()
                args = self.crash_at(ForgedMemoryLedger, 'forge')
                self.registry.revoke(name, 'key compromised')
                self.assertEqual(self.service.recover()[0]['state'], 'rejected')
                self.assertIsNone(self.memory.recall_long('genesis', 'topic'))
                with self.assertRaises(PermissionError):
                    self.service.promote(*args)

    def test_recovery_rejects_edited_intent(self):
        self.crash_at(ForgedMemoryLedger, 'forge')
        self.runtime.db.execute("UPDATE promotions SET content='poisoned'")
        self.assertEqual(self.service.recover()[0]['state'], 'rejected')
        self.assertEqual(self.memory.verify_long()['entries'], 0)

    def test_recovery_rejects_subject_claimed_meanwhile(self):
        self.crash_at(ForgedMemoryLedger, 'forge')
        self.memory.permanent.forge('genesis', 'topic', 'other', 'reviewer')
        self.assertEqual(self.service.recover()[0]['state'], 'rejected')

    def test_local_consolidation_retry_after_crash(self):
        mid = self.memory.remember_short('genesis', 's', 'topic', 'claim')
        with mock.patch.object(DualMemory, 'mark_promoted', side_effect=Crash), self.assertRaises(Crash):
            self.memory.consolidate(mid, 'reviewer', 'source-1', approved=True)
        event = self.memory.consolidate(mid, 'reviewer', 'source-1', approved=True)
        self.assertEqual(self.memory.recall_long('genesis', 'topic')['evidence'], 'source-1')
        self.assertEqual((event, self.memory.verify_long()['entries']), (1, 1))


class IdentityTests(GovernedCase):
    def test_roles_and_revocation(self):
        with self.assertRaises(PermissionError):
            self.approve('0' * 64, signer='eval-a')
        self.approve('0' * 64)
        self.registry.revoke('owner', 'rotation')
        with self.assertRaises(PermissionError):
            self.runtime.consume_approval('approval', '0' * 64)
        self.assertIsNone(self.registry.active('owner'))
        with self.assertRaises(KeyError):
            self.registry.revoke('owner', 'again')

    def test_key_cannot_be_enrolled_twice(self):
        self.registry.revoke('eval-a', 'compromised')
        for name in ('eval-a', 'eval-b'):
            with self.assertRaises(ValueError):
                self.registry.enroll('alias', 'Alias', public(self.keys[name]))

    def test_quorum_counts_keys_and_ignores_bad_signatures(self):
        # A v0.4 registry could already hold one key under two ids.
        self.registry.db.execute("INSERT INTO evaluators(id,label,public_key) VALUES('alias','Alias',?)", (public(self.keys['eval-a']),))
        self.keys['alias'] = self.keys['eval-a']
        request = {'x': 1}
        self.assertFalse(self.runtime.independent_quorum(request, self.attest(request, 'eval-a', 'alias'))['qualified'])
        forged = {**self.attest(request, 'alias')[0], 'signature': signed(Ed25519PrivateKey.generate(), b'x')}
        self.assertTrue(self.runtime.independent_quorum(request, [forged, *self.attest(request, 'eval-a', 'eval-b')])['qualified'])

    def test_old_registry_migrates_to_evaluators(self):
        path = self.root/'old.db'
        key = Ed25519PrivateKey.generate()
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE evaluators (id TEXT PRIMARY KEY, label TEXT NOT NULL, public_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)')
        db.execute("INSERT INTO evaluators(id,label,public_key) VALUES('old','Old',?)", (public(key),))
        db.commit()
        db.close()
        registry = EvaluatorRegistry(path)
        self.addCleanup(registry.close)
        self.assertIsNone(registry.active('old', 'owner'))
        registry.set_role('old', 'owner')
        self.assertEqual(registry.active('old', 'owner').id, 'old')

    def test_invalid_benchmark_keeps_approval_and_writes_nothing(self):
        case = {'id': 'a', 'expected': 'x', 'actual': 'x'}
        digest = hashlib.sha256(canonical({'suite': 's', 'revision': 'v', 'cases': [case, case]})).hexdigest()
        self.approve(digest)
        with self.assertRaises(ValueError):
            self.runtime.benchmark('s', 'v', [case, case], 'approval')
        self.assertEqual((self.pending_approvals(), self.runtime.telemetry()['evaluations']), (1, []))

    def test_checkpoint_allows_growth_but_not_rewriting(self):
        ledger = self.memory.permanent
        ledger.forge('n', 'one', 'claim', 'r')
        document = sign_checkpoint(ledger, self.keys['eval-a'], 'node', 'eval-a', 'eval-a')
        ledger.forge('n', 'two', 'claim', 'r')
        self.assertTrue(checkpoint_matches_ledger(document, ledger))
        with ForgedMemoryLedger(self.root/'rewritten.db') as rewritten:
            self.assertFalse(checkpoint_matches_ledger(document, rewritten))
            rewritten.forge('n', 'one', 'different', 'r')
            self.assertTrue(rewritten.verify()['ok'])  # self-consistent, so only the checkpoint catches it
            self.assertFalse(checkpoint_matches_ledger(document, rewritten))


class LearningCycleTests(GovernedCase):
    def test_governance_replaces_boolean_approval(self):
        with AdaptiveLearningCycle(self.root/'state') as adaptive:
            service = adaptive.cycle.enable_governance(self.runtime, self.vault)
            observed = adaptive.observe('genesis', 's', 'topic', 'claim')
            with self.assertRaises(PermissionError):
                adaptive.preserve_reviewed_improvement(observed['working_id'], 'r', 'e', authenticated_owner=True)
            proposal = observed['proposal']
            with self.assertRaises(PermissionError):
                adaptive.queue_reviewed_experiment(proposal, authenticated_owner=True)
            approval = self.approve(experiment_digest(proposal), 'experiment')
            with self.assertRaises(PermissionError):
                adaptive.queue_reviewed_experiment({**proposal, 'objective': 'something else'}, approval_id=approval)
            self.assertEqual(adaptive.queue_reviewed_experiment(proposal, approval_id=approval)['state'], 'queued')
            request = service.request(observed['working_id'], [self.artifact])
            result = service.promote(request, self.attest(request, 'eval-a', 'eval-b'), self.approve(request_digest(request)))
            self.assertEqual(result['state'], 'committed')


class CliTests(unittest.TestCase):
    def run_cli(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = governance_cli.main(['--state', str(self.root/'state'), *map(str, args)])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue() or err.getvalue())

    def test_full_workflow(self):
        with tempfile.TemporaryDirectory() as temp:
            self.root = root = Path(temp)
            for name in ('owner', 'eval-a', 'eval-b'):
                key = self.run_cli('keygen', '--key', root/f'{name}.pem')['public_key']
                self.run_cli('enroll', '--id', name, '--label', name, '--public-key', key, '--role', 'owner' if name == 'owner' else 'evaluator')
            (root/'evidence.txt').write_text('measured result')
            artifact = self.run_cli('preserve', '--file', root/'evidence.txt')['sha256']
            working = self.run_cli('observe', '--namespace', 'genesis', '--session', 's', '--subject', 'topic', '--content', 'claim')['working_id']
            self.run_cli('request', '--working-id', working, '--evidence', artifact, '--out', root/'request.json')
            for name in ('eval-a', 'eval-b'):
                self.run_cli('attest', '--request', root/'request.json', '--id', name, '--key', root/f'{name}.pem', '--out', root/f'{name}.json')
            self.run_cli('approve', '--request', root/'request.json', '--id', 'owner', '--key', root/'owner.pem', '--out', root/'approval.json')
            # An unused approval that expires must not block a fresh one for the same request.
            self.run_cli('approve', '--request', root/'request.json', '--id', 'owner', '--key', root/'owner.pem', '--out', root/'expiring.json', '--ttl', '60')
            both = ['--attestation', root/'eval-a.json', '--attestation', root/'eval-b.json']
            self.run_cli('promote', '--request', root/'request.json', '--approval', root/'expiring.json', *both[:2], code=1)
            with contextlib.closing(sqlite3.connect(root/'state'/'runtime.db')) as db, db:
                db.execute('UPDATE approvals SET expires_at=1')
            self.run_cli('promote', '--request', root/'request.json', '--approval', root/'expiring.json', *both, code=1)
            promote = ['promote', '--request', root/'request.json', '--approval', root/'approval.json', '--attestation', root/'eval-a.json']
            self.assertEqual(self.run_cli(*promote, code=1)['type'], 'PermissionError')
            self.assertEqual(self.run_cli(*promote, '--attestation', root/'eval-b.json')['state'], 'committed')
            self.assertTrue(self.run_cli('audit')['ok'])
            self.assertEqual(self.run_cli('recover'), [])
            self.run_cli('checkpoint', '--id', 'eval-a', '--key', root/'eval-a.pem', '--node', 'node', '--out', root/'checkpoint.json')
            self.assertTrue(self.run_cli('check', '--file', root/'checkpoint.json')['ok'])
            self.run_cli('checkpoint', '--id', 'eval-a', '--key', root/'eval-b.pem', '--node', 'node', '--out', root/'bad.json', code=1)
            self.run_cli('revoke', '--id', 'eval-a', '--reason', 'rotation')
            self.assertFalse(self.run_cli('check', '--file', root/'checkpoint.json', code=1)['signature_valid'])


if __name__ == '__main__':
    unittest.main()
