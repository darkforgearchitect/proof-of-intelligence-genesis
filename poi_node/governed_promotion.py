"""Signature-gated changes to the forged ledger: promotion, correction and invalidation.

A change touches three SQLite databases that cannot commit together, so it runs as a saga:

1. `promotions` row and approval use commit together in the runtime database (intent).
2. The ledger events are appended in one transaction, idempotent on the request digest.
3. The working memory is marked, and the intent becomes `committed`.

A crash after step 1 leaves an `authorized` row; `recover()` completes it exactly once.
Signatures are checked again before the append, so an identity revoked in between, or an
edited intent row, blocks the write.
"""
from __future__ import annotations
import hashlib
import json
import time
from .forged_memory import ActiveMemoryError, LedgerConflict
from .trust import canonical, transaction

_COMMON = {'format', 'namespace', 'subject', 'evidence_sha256'}
_CLAIM = {'working_id', 'content_sha256'}
_TARGET = {'target_id', 'target_hash', 'reason'}
# Request format -> (exact fields, ledger action whose event completes it)
FORMATS = {
    'poi-promotion-v1': (_COMMON | _CLAIM, 'forge'),
    'poi-correction-v1': (_COMMON | _CLAIM | _TARGET, 'correct'),
    'poi-invalidation-v1': (_COMMON | _TARGET, 'invalidate'),
}
MAX_REASON = 2000


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def request_digest(request):
    """The digest an owner approval must name as its subject_hash."""
    return _sha256(canonical(request))


def experiment_digest(proposal):
    """The subject_hash for approving one learning proposal."""
    return _sha256(canonical({'format': 'poi-experiment-v1', 'proposal': proposal}))


def attestation_message(request, evaluator_id):
    """The bytes an evaluator signs to support a request."""
    return canonical({'payload': request, 'decision': 'supported', 'evaluator_id': evaluator_id})


def _ledger_agrees(ledger, row, request):
    event = ledger.find_promotion(row['digest'], FORMATS[request['format']][1])
    if event is None or event['id'] != row['event_id']:
        return False
    if 'content_sha256' in request and _sha256(event['claim'].encode()) != request['content_sha256']:
        return False
    if 'target_id' in request:
        invalidation = ledger.event(event['target_id']) if event['action'] == 'correct' else event
        target = ledger.event(request['target_id'])
        return bool(invalidation and target and invalidation['target_id'] == request['target_id'] and target['event_hash'] == request['target_hash'])
    return True


def audit_changes(runtime_db, ledger, vault):
    """Read-only check of every committed change, its ledger events and its evidence files."""
    failures = []
    rows = runtime_db.execute("SELECT * FROM promotions WHERE state='committed' ORDER BY event_id").fetchall()
    for row in rows:
        request = json.loads(row['request'])
        if request_digest(request) != row['digest']:
            failures.append({'digest': row['digest'], 'reason': 'request altered'})
        elif not _ledger_agrees(ledger, row, request):
            failures.append({'digest': row['digest'], 'reason': 'ledger event missing or different'})
        failures += [{'digest': row['digest'], 'reason': 'evidence missing or altered', 'artifact': artifact}
                     for artifact in request['evidence_sha256'] if not vault.verify(artifact)]
    state = ledger.verify()
    return {'ok': state['ok'] and not failures, 'ledger': state, 'changes': len(rows), 'failures': failures}


class PromotionService:
    def __init__(self, memory, runtime, vault, minimum_quorum=2):
        if minimum_quorum < 2:
            raise ValueError('minimum independent quorum is two')
        self.memory = memory
        self.ledger = memory.permanent
        self.runtime = runtime
        self.vault = vault
        self.minimum_quorum = minimum_quorum

    # Each builder returns the exact document that evaluators attest to and the owner approves.

    def request_promotion(self, working_id, evidence_sha256):
        """Ask to store a working memory as the long-term claim for its subject."""
        return self._checked({'format': 'poi-promotion-v1', **self._claim(working_id)}, evidence_sha256)

    def request_correction(self, working_id, evidence_sha256, reason):
        """Ask to replace the active long-term claim for a working memory's subject."""
        claim = self._claim(working_id)
        return self._checked({'format': 'poi-correction-v1', **claim, **self._target(claim['namespace'], claim['subject'], reason)}, evidence_sha256)

    def request_invalidation(self, namespace, subject, evidence_sha256, reason):
        """Ask to retire the active long-term claim without replacing it."""
        return self._checked({'format': 'poi-invalidation-v1', 'namespace': namespace, 'subject': subject,
                              **self._target(namespace, subject, reason)}, evidence_sha256)

    def apply(self, request, attestations, approval_id):
        """Verify everything, then change the ledger. Safe to repeat with the same request."""
        self._check_shape(request)
        digest = request_digest(request)
        if self._row(digest) is not None:
            return self._finish(digest)
        content = self._preflight(request)
        self._authorize(request, attestations, approval_id)
        now = int(time.time())
        with transaction(self.runtime.db):
            # A concurrent caller may have recorded this request since the check above.
            if self._row(digest) is None:
                self.runtime._consume(approval_id, digest)
                self.runtime.db.execute(
                    "INSERT INTO promotions(digest,approval_id,request,content,attestations,state,created_at,updated_at) VALUES(?,?,?,?,?,'authorized',?,?)",
                    (digest, approval_id, canonical(request).decode(), content, canonical(attestations).decode(), now, now))
        return self._finish(digest)

    def recover(self):
        """Complete every change interrupted after authorization."""
        rows = self.runtime.db.execute("SELECT digest FROM promotions WHERE state='authorized' ORDER BY created_at,digest").fetchall()
        return [self._finish(row['digest']) for row in rows]

    def audit(self):
        """Re-check committed changes against the ledger and the evidence vault."""
        return audit_changes(self.runtime.db, self.ledger, self.vault)

    def queue_experiment(self, planner, proposal, approval_id):
        """Queue one learning proposal under a single-use owner approval bound to it."""
        if proposal.get('state') != 'awaiting_owner_approval' or proposal.get('kind') not in planner.ALLOWED:
            raise ValueError('invalid proposal')
        self.runtime.consume_approval(approval_id, experiment_digest(proposal))
        return planner.approve_and_queue(proposal, owner_approved=True)

    def _claim(self, working_id):
        row = self.memory.working_memory(working_id)
        if row is None:
            raise ValueError('working memory missing or expired')
        return {'working_id': working_id, 'namespace': row['namespace'], 'subject': row['subject'], 'content_sha256': _sha256(row['content'].encode())}

    def _target(self, namespace, subject, reason):
        active = self.ledger.current(namespace, subject)
        if active is None:
            raise LedgerConflict('subject has no active long-term memory')
        return {'target_id': active['id'], 'target_hash': active['event_hash'], 'reason': reason}

    def _checked(self, request, evidence_sha256):
        request['evidence_sha256'] = sorted(set(evidence_sha256))
        self._check_shape(request)
        self._preflight(request)
        return request

    def _row(self, digest):
        return self.runtime.db.execute('SELECT * FROM promotions WHERE digest=?', (digest,)).fetchone()

    @staticmethod
    def _check_shape(request):
        fields, _ = FORMATS.get(request.get('format'), (None, None)) if isinstance(request, dict) else (None, None)
        if fields is None or set(request) != fields:
            raise ValueError('invalid request')
        if 'reason' in fields and not (isinstance(request['reason'], str) and request['reason'].strip() and len(request['reason']) <= MAX_REASON):
            raise ValueError(f'a reason of at most {MAX_REASON} characters is required')
        artifacts = request['evidence_sha256']
        if not isinstance(artifacts, list) or not 1 <= len(artifacts) <= 100 or not all(isinstance(a, str) for a in artifacts):
            raise ValueError('between 1 and 100 evidence artifacts required')

    def _preflight(self, request):
        """Check the request against current state; return the claim text it introduces."""
        content = ''
        if 'working_id' in request:
            row = self.memory.working_memory(request['working_id'])
            if row is None:
                raise ValueError('working memory missing or expired')
            if row['promoted_event_id'] is not None:
                raise ValueError('working memory already promoted')
            content = row['content']
            if (row['namespace'], row['subject'], _sha256(content.encode())) != (request['namespace'], request['subject'], request['content_sha256']):
                raise ValueError('request does not match working memory')
        for artifact in request['evidence_sha256']:
            if not self.vault.verify(artifact):
                raise ValueError(f'evidence missing from vault or altered: {artifact}')
        if 'target_id' in request:
            if self._check_target(request)['claim'] == content:
                raise ValueError('correction repeats the current claim')
        elif self.ledger.current(request['namespace'], request['subject']) is not None:
            raise ActiveMemoryError('active memory exists; request a correction instead')
        return content

    def _check_target(self, request):
        active = self.ledger.current(request['namespace'], request['subject'])
        if active is None or (active['id'], active['event_hash']) != (request['target_id'], request['target_hash']):
            raise LedgerConflict('target is no longer the active long-term memory')
        return active

    def _authorize(self, request, attestations, approval_id):
        owner = self.runtime.approval_owner(approval_id, request_digest(request))
        quorum = self.runtime.independent_quorum(request, attestations, self.minimum_quorum)
        if not quorum['qualified']:
            raise PermissionError(f"evaluator quorum not met: {quorum['independent_signers']} of {self.minimum_quorum}")
        return owner, quorum['signers']

    def _finish(self, digest):
        # Held across the ledger write so one process settles a request at a time: otherwise
        # one could reject it (say, on a revocation) while another was appending it.
        # Lock order is always runtime, then ledger, then working.
        with transaction(self.runtime.db):
            row = self._row(digest)
            if row['state'] == 'rejected':
                raise PermissionError('request rejected: ' + row['detail'])
            if row['state'] == 'committed':
                return {'state': 'committed', 'digest': digest, 'event_id': row['event_id']}
            request = json.loads(row['request'])
            event = self.ledger.find_promotion(digest, FORMATS[request['format']][1])
            try:
                event_id = event['id'] if event else self._write_ledger(row, request)
            except (PermissionError, LedgerConflict) as error:
                self._close(digest, 'rejected', None, str(error))
                return {'state': 'rejected', 'digest': digest, 'reason': str(error)}
            if 'working_id' in request:
                self.memory.mark_promoted(request['working_id'], request['namespace'], request['subject'], event_id)
            self._close(digest, 'committed', event_id)
            return {'state': 'committed', 'digest': digest, 'event_id': event_id}

    def _write_ledger(self, row, request):
        has_claim = 'content_sha256' in request
        if request_digest(request) != row['digest'] or (has_claim and _sha256(row['content'].encode()) != request['content_sha256']):
            raise PermissionError('stored request was altered')
        owner, signers = self._authorize(request, json.loads(row['attestations']), row['approval_id'])
        evidence = canonical({'artifacts': request['evidence_sha256'], 'approval_id': row['approval_id'], 'evaluators': signers}).decode()
        if 'target_id' not in request:
            return self.ledger.forge(request['namespace'], request['subject'], row['content'], owner.id, evidence, row['digest'])
        return self.ledger.amend(request['target_id'], request['target_hash'], request['reason'], evidence, owner.id, row['digest'], row['content'] if has_claim else None)

    def _close(self, digest, state, event_id, detail=''):
        # The claim now lives in the ledger (or was refused), so drop this copy of it.
        self.runtime.db.execute("UPDATE promotions SET state=?,event_id=?,detail=?,content='',updated_at=? WHERE digest=?",
                                (state, event_id, detail, int(time.time()), digest))
