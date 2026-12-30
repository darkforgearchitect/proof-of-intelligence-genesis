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
from poi_node.forged_memory import ForgedMemoryLedger, LedgerConflict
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
        return self.service.request_promotion(self.memory.remember_short('genesis', 's', subject, content), [self.artifact])

    def attest(self, request, *names):
        return [{'evaluator_id': n, 'decision': 'supported', 'signature': signed(self.keys[n], attestation_message(request, n))} for n in names]

    def approve(self, digest, name='approval', signer='owner'):
        payload = self.runtime.approval_payload(name, digest, signer, int(time.time()) + 600)
        self.runtime.register_approval(payload, signed(self.keys[signer], canonical(payload)))
        return name

    def ready(self, name='approval', **kwargs):
        request = self.make_request(**kwargs)
        return request, self.attest(request, 'eval-a', 'eval-b'), self.approve(request_digest(request), name)

    def pending_approvals(self):
        return self.runtime.telemetry()['pending_approvals']


class PromotionTests(GovernedCase):
    def test_promotes_once_with_provenance(self):
        request, attestations, approval = self.ready()
        result = self.service.apply(request, attestations, approval)
        self.assertEqual(result['state'], 'committed')
        self.assertEqual(self.service.apply(request, attestations, approval), result)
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
                self.service.apply(request, bad, approval)
        self.assertEqual(self.pending_approvals(), 1)
        self.assertEqual(self.service.apply(request, attestations, approval)['state'], 'committed')

    def test_owner_cannot_count_towards_quorum(self):
        request, _, approval = self.ready()
        with self.assertRaises(PermissionError):
            self.service.apply(request, self.attest(request, 'eval-a', 'owner'), approval)

    def test_approval_for_another_request_is_refused(self):
        request, attestations, _ = self.ready()
        approval = self.approve(request_digest(self.make_request('other')), 'approval-2')
        with self.assertRaises(PermissionError):
            self.service.apply(request, attestations, approval)

    def test_altered_request_or_evidence_is_refused(self):
        request, attestations, approval = self.ready()
        with self.assertRaises(ValueError):
            self.service.apply({**request, 'content_sha256': '0' * 64}, attestations, approval)
        with self.assertRaises(ValueError):
            self.service.request_promotion(request['working_id'], ['f' * 64])
        (self.vault.root/self.artifact).write_text('edited')
        with self.assertRaises(ValueError):
            self.service.apply(request, attestations, approval)
        self.assertEqual(self.pending_approvals(), 1)

    def test_existing_long_term_memory_is_not_overwritten(self):
        args = self.ready()
        self.memory.permanent.forge('genesis', 'topic', 'earlier', 'reviewer')
        with self.assertRaises(LedgerConflict):
            self.service.apply(*args)
        with self.assertRaises(LedgerConflict):
            self.make_request()
        self.assertEqual(self.pending_approvals(), 1)

    def test_audit_detects_lost_evidence(self):
        self.service.apply(*self.ready())
        (self.vault.root/self.artifact).unlink()
        audit = self.service.audit()
        self.assertFalse(audit['ok'])
        self.assertEqual(audit['failures'][0]['artifact'], self.artifact)


class RecoveryTests(GovernedCase):
    def crash_at(self, target, method):
        args = self.ready()
        with mock.patch.object(target, method, side_effect=Crash), self.assertRaises(Crash):
            self.service.apply(*args)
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
                    self.service.apply(*args)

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


class AmendmentTests(GovernedCase):
    def setUp(self):
        super().setUp()
        self.original = self.memory.permanent.forge('genesis', 'topic', 'wrong', 'reviewer')

    def correction(self, content='right'):
        mid = self.memory.remember_short('genesis', 's', 'topic', content)
        return self.service.request_correction(mid, [self.artifact], 'contradicted by measurement')

    def invalidation(self):
        return self.service.request_invalidation('genesis', 'topic', [self.artifact], 'source retracted')

    def authorized(self, request):
        digest = request_digest(request)
        return request, self.attest(request, 'eval-a', 'eval-b'), self.approve(digest, 'approval-' + digest)

    def test_correction_replaces_claim_and_keeps_history(self):
        args = self.authorized(self.correction())
        result = self.service.apply(*args)
        self.assertEqual(self.service.apply(*args), result)
        history = self.memory.permanent.history('genesis', 'topic')
        self.assertEqual([(e['action'], e['claim'], e['target_id']) for e in history],
                         [('forge', 'wrong', None), ('invalidate', 'wrong', self.original), ('correct', 'right', history[1]['id'])])
        self.assertTrue(all(e['reason'].endswith(' contradicted by measurement') and e['reviewer'] == 'owner' for e in history[1:]))
        self.assertEqual(json.loads(history[2]['evidence'])['evaluators'], ['eval-a', 'eval-b'])
        self.assertEqual(self.memory.recall_long('genesis', 'topic')['id'], result['event_id'])
        self.assertTrue(self.service.audit()['ok'])

    def test_corrections_chain(self):
        for claim in ('right', 'more precise'):
            self.assertEqual(self.service.apply(*self.authorized(self.correction(claim)))['state'], 'committed')
        self.assertEqual(self.memory.recall_long('genesis', 'topic')['claim'], 'more precise')
        self.assertTrue(self.service.audit()['ok'])

    def test_invalidation_retires_claim_and_subject_can_be_promoted_again(self):
        self.service.apply(*self.authorized(self.invalidation()))
        self.assertIsNone(self.memory.recall_long('genesis', 'topic'))
        with self.assertRaises(LedgerConflict):
            self.invalidation()
        self.assertEqual(self.service.apply(*self.authorized(self.make_request()))['state'], 'committed')
        self.assertTrue(self.service.audit()['ok'])

    def test_request_is_bound_to_the_claim_it_targets(self):
        stale = self.authorized(self.invalidation())
        self.service.apply(*self.authorized(self.correction()))
        with self.assertRaises(LedgerConflict):
            self.service.apply(*stale)
        self.assertEqual(self.pending_approvals(), 1)
        self.assertEqual(self.memory.recall_long('genesis', 'topic')['claim'], 'right')

    def test_unauthorized_or_altered_amendments_change_nothing(self):
        request, attestations, approval = self.authorized(self.correction())
        for bad in ({**request, 'reason': 'other'}, {**request, 'target_hash': '0' * 64}, {**request, 'extra': 1},
                    {**request, 'format': 'poi-promotion-v1'}, {**request, 'reason': ' '}):
            with self.subTest(bad=bad), self.assertRaises((ValueError, PermissionError)):
                self.service.apply(bad, attestations, approval)
        with self.assertRaises(PermissionError):
            self.service.apply(request, attestations[:1], approval)
        with self.assertRaises(ValueError):
            self.correction('wrong')  # repeats the current claim
        self.assertEqual((self.memory.verify_long()['entries'], self.pending_approvals()), (1, 1))

    def test_recovers_amendments_from_a_crash_at_each_write(self):
        for build, entries in ((self.correction, 3), (self.invalidation, 2)):
            for target, method in ((ForgedMemoryLedger, 'amend'), (PromotionService, '_close')):
                with self.subTest(build=build.__name__, method=method):
                    self.setUp()
                    args = self.authorized(build())
                    with mock.patch.object(target, method, side_effect=Crash), self.assertRaises(Crash):
                        self.service.apply(*args)
                    self.assertEqual([r['state'] for r in self.service.recover()], ['committed'])
                    self.assertEqual(self.memory.verify_long()['entries'], entries)
                    self.assertTrue(self.service.audit()['ok'])

    def test_correction_is_atomic(self):
        args = self.authorized(self.correction())
        append = ForgedMemoryLedger._append
        def crash_on_correct(ledger, namespace, subject, action, *rest):
            if action == 'correct':
                raise Crash
            return append(ledger, namespace, subject, action, *rest)
        with mock.patch.object(ForgedMemoryLedger, '_append', crash_on_correct), self.assertRaises(Crash):
            self.service.apply(*args)
        self.assertEqual(self.memory.recall_long('genesis', 'topic')['claim'], 'wrong')
        self.assertEqual(self.service.recover()[0]['state'], 'committed')

    def test_recovery_rejects_target_changed_meanwhile(self):
        args = self.authorized(self.correction())
        with mock.patch.object(ForgedMemoryLedger, 'amend', side_effect=Crash), self.assertRaises(Crash):
            self.service.apply(*args)
        self.memory.permanent.invalidate(self.original, 'other', 'other', 'reviewer')
        self.assertEqual(self.service.recover()[0]['state'], 'rejected')
        self.assertEqual(self.memory.verify_long()['entries'], 2)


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
            request = service.request_promotion(observed['working_id'], [self.artifact])
            result = service.apply(request, self.attest(request, 'eval-a', 'eval-b'), self.approve(request_digest(request)))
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
            self.run_cli('apply', '--request', root/'request.json', '--approval', root/'expiring.json', *both[:2], code=1)
            with contextlib.closing(sqlite3.connect(root/'state'/'runtime.db')) as db, db:
                db.execute('UPDATE approvals SET expires_at=1')
            self.run_cli('apply', '--request', root/'request.json', '--approval', root/'expiring.json', *both, code=1)
            promote = ['apply', '--request', root/'request.json', '--approval', root/'approval.json', '--attestation', root/'eval-a.json']
            self.assertEqual(self.run_cli(*promote, code=1)['type'], 'PermissionError')
            self.assertEqual(self.run_cli(*promote, '--attestation', root/'eval-b.json')['state'], 'committed')
            fix = self.run_cli('observe', '--namespace', 'genesis', '--session', 's', '--subject', 'topic', '--content', 'better claim')['working_id']
            self.run_cli('request-correction', '--working-id', fix, '--evidence', artifact, '--reason', 'new data', '--out', root/'fix.json')
            for name in ('eval-a', 'eval-b'):
                self.run_cli('attest', '--request', root/'fix.json', '--id', name, '--key', root/f'{name}.pem', '--out', root/f'fix-{name}.json')
            self.run_cli('approve', '--request', root/'fix.json', '--id', 'owner', '--key', root/'owner.pem', '--out', root/'fix-approval.json')
            self.run_cli('apply', '--request', root/'fix.json', '--approval', root/'fix-approval.json', '--attestation', root/'fix-eval-a.json', '--attestation', root/'fix-eval-b.json')
            self.assertEqual([e['action'] for e in self.run_cli('history', '--namespace', 'genesis', '--subject', 'topic')], ['forge', 'invalidate', 'correct'])
            self.run_cli('request-invalidation', '--namespace', 'genesis', '--subject', 'topic', '--evidence', artifact, '--reason', 'withdrawn', '--out', root/'retire.json')
            self.assertTrue(self.run_cli('audit')['ok'])
            self.assertEqual(self.run_cli('recover'), [])
            self.run_cli('checkpoint', '--id', 'eval-a', '--key', root/'eval-a.pem', '--node', 'node', '--out', root/'checkpoint.json')
            self.assertTrue(self.run_cli('check', '--file', root/'checkpoint.json')['ok'])
            self.run_cli('checkpoint', '--id', 'eval-a', '--key', root/'eval-b.pem', '--node', 'node', '--out', root/'bad.json', code=1)
            self.run_cli('revoke', '--id', 'eval-a', '--reason', 'rotation')
            self.assertFalse(self.run_cli('check', '--file', root/'checkpoint.json', code=1)['signature_valid'])


if __name__ == '__main__':
    unittest.main()
