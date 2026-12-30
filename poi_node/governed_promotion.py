"""Signature-gated promotion of working memory into the forged ledger.

Promotion touches three SQLite databases that cannot commit together, so it runs as a saga:

1. `promotions` row and approval use commit together in the runtime database (intent).
2. The event is appended to the forged ledger, idempotent on the request digest.
3. The working memory is marked, and the intent becomes `committed`.

A crash after step 1 leaves an `authorized` row; `recover()` completes it exactly once.
Signatures are checked again before the append, so an identity revoked in between, or an
edited intent row, blocks the write.
"""
from __future__ import annotations
import hashlib
import json
import time
from .forged_memory import ActiveMemoryError
from .trust import canonical, transaction

REQUEST_FIELDS = {'format', 'working_id', 'namespace', 'subject', 'content_sha256', 'evidence_sha256'}


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def request_digest(request):
    """The digest an owner approval must name as its subject_hash."""
    return _sha256(canonical(request))


def experiment_digest(proposal):
    """The subject_hash for approving one learning proposal."""
    return _sha256(canonical({'format': 'poi-experiment-v1', 'proposal': proposal}))


def attestation_message(request, evaluator_id):
    """The bytes an evaluator signs to support a promotion request."""
    return canonical({'payload': request, 'decision': 'supported', 'evaluator_id': evaluator_id})


class PromotionService:
    def __init__(self, memory, runtime, vault, minimum_quorum=2):
        if minimum_quorum < 2:
            raise ValueError('minimum independent quorum is two')
        self.memory = memory
        self.runtime = runtime
        self.vault = vault
        self.minimum_quorum = minimum_quorum

    def request(self, working_id, evidence_sha256):
        """Build the exact document that evaluators attest to and the owner approves."""
        row = self.memory.working_memory(working_id)
        if row is None:
            raise ValueError('working memory missing or expired')
        request = {'format': 'poi-promotion-v1', 'working_id': working_id,
                   'namespace': row['namespace'], 'subject': row['subject'],
                   'content_sha256': _sha256(row['content'].encode()),
                   'evidence_sha256': sorted(set(evidence_sha256))}
        self._check_evidence(request)
        return request

    def promote(self, request, attestations, approval_id):
        """Verify everything, then promote. Safe to repeat with the same request."""
        if not isinstance(request, dict) or set(request) != REQUEST_FIELDS or request['format'] != 'poi-promotion-v1':
            raise ValueError('invalid promotion request')
        digest = request_digest(request)
        known = self._row(digest)
        if known is not None:
            return self._finish(known)
        row = self.memory.working_memory(request['working_id'])
        if row is None:
            raise ValueError('working memory missing or expired')
        if row['promoted_event_id'] is not None:
            raise ValueError('working memory already promoted')
        if (row['namespace'], row['subject'], _sha256(row['content'].encode())) != (request['namespace'], request['subject'], request['content_sha256']):
            raise ValueError('request does not match working memory')
        self._check_evidence(request)
        if self.memory.recall_long(request['namespace'], request['subject']) is not None:
            raise ActiveMemoryError('active memory exists; invalidate with evidence before correction')
        self._authorize(request, attestations, approval_id)
        now = int(time.time())
        with transaction(self.runtime.db):
            # A concurrent caller may have recorded this request since the check above.
            if self._row(digest) is None:
                self.runtime._consume(approval_id, digest)
                self.runtime.db.execute(
                    "INSERT INTO promotions(digest,approval_id,request,content,attestations,state,created_at,updated_at) VALUES(?,?,?,?,?,'authorized',?,?)",
                    (digest, approval_id, canonical(request).decode(), row['content'], canonical(attestations).decode(), now, now))
        return self._finish(self._row(digest))

    def recover(self):
        """Complete every promotion interrupted after authorization."""
        rows = self.runtime.db.execute("SELECT * FROM promotions WHERE state='authorized' ORDER BY created_at,digest").fetchall()
        return [self._finish(row) for row in rows]

    def audit(self):
        """Re-check committed promotions against the ledger and the evidence vault."""
        failures = []
        rows = self.runtime.db.execute("SELECT * FROM promotions WHERE state='committed' ORDER BY event_id").fetchall()
        for row in rows:
            request = json.loads(row['request'])
            event = self.memory.permanent.find_promotion(row['digest'])
            if request_digest(request) != row['digest']:
                failures.append({'digest': row['digest'], 'reason': 'request altered'})
            elif event is None or event['id'] != row['event_id'] or _sha256(event['claim'].encode()) != request['content_sha256']:
                failures.append({'digest': row['digest'], 'reason': 'ledger event missing or different'})
            failures += [{'digest': row['digest'], 'reason': 'evidence missing or altered', 'artifact': artifact}
                         for artifact in request['evidence_sha256'] if not self.vault.verify(artifact)]
        ledger = self.memory.verify_long()
        return {'ok': ledger['ok'] and not failures, 'ledger': ledger, 'promotions': len(rows), 'failures': failures}

    def queue_experiment(self, planner, proposal, approval_id):
        """Queue one learning proposal under a single-use owner approval bound to it."""
        if proposal.get('state') != 'awaiting_owner_approval' or proposal.get('kind') not in planner.ALLOWED:
            raise ValueError('invalid proposal')
        self.runtime.consume_approval(approval_id, experiment_digest(proposal))
        return planner.approve_and_queue(proposal, owner_approved=True)

    def _row(self, digest):
        return self.runtime.db.execute('SELECT * FROM promotions WHERE digest=?', (digest,)).fetchone()

    def _check_evidence(self, request):
        artifacts = request['evidence_sha256']
        if not isinstance(artifacts, list) or not 1 <= len(artifacts) <= 100:
            raise ValueError('between 1 and 100 evidence artifacts required')
        for artifact in artifacts:
            if not isinstance(artifact, str) or not self.vault.verify(artifact):
                raise ValueError(f'evidence missing from vault or altered: {artifact}')

    def _authorize(self, request, attestations, approval_id):
        owner = self.runtime.approval_owner(approval_id, request_digest(request))
        quorum = self.runtime.independent_quorum(request, attestations, self.minimum_quorum)
        if not quorum['qualified']:
            raise PermissionError(f"evaluator quorum not met: {quorum['independent_signers']} of {self.minimum_quorum}")
        return owner, quorum['signers']

    def _finish(self, row):
        if row['state'] == 'rejected':
            raise PermissionError('promotion rejected: ' + row['detail'])
        if row['state'] == 'committed':
            return {'state': 'committed', 'digest': row['digest'], 'event_id': row['event_id']}
        request = json.loads(row['request'])
        event = self.memory.permanent.find_promotion(row['digest'])
        if event is not None:
            event_id = event['id']
        else:
            try:
                if request_digest(request) != row['digest'] or _sha256(row['content'].encode()) != request['content_sha256']:
                    raise PermissionError('stored promotion was altered')
                owner, signers = self._authorize(request, json.loads(row['attestations']), row['approval_id'])
                evidence = canonical({'artifacts': request['evidence_sha256'], 'approval_id': row['approval_id'], 'evaluators': signers}).decode()
                event_id = self.memory.permanent.forge(request['namespace'], request['subject'], row['content'], owner.id, evidence, row['digest'])
            except (PermissionError, ActiveMemoryError) as error:
                self._close(row['digest'], 'rejected', None, str(error))
                return {'state': 'rejected', 'digest': row['digest'], 'reason': str(error)}
        self.memory.mark_promoted(request['working_id'], request['namespace'], request['subject'], event_id)
        self._close(row['digest'], 'committed', event_id)
        return {'state': 'committed', 'digest': row['digest'], 'event_id': event_id}

    def _close(self, digest, state, event_id, detail=''):
        # The claim now lives in the ledger (or was refused), so drop this copy of it.
        self.runtime.db.execute("UPDATE promotions SET state=?,event_id=?,detail=?,content='',updated_at=? WHERE digest=? AND state='authorized'",
                                (state, event_id, detail, int(time.time()), digest))
