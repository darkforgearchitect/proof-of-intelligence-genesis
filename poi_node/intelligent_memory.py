"""Evidence-aware memory retrieval and governed learning recommendations."""
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class MemoryHit:
    id: int
    subject: str
    content: str
    score: float
    status: str
    digest: str


class IntelligentMemory:
    """Read-only retrieval over the reviewed MemoryStore interface."""
    def __init__(self, store):
        self.store = store

    def retrieve(self, namespace: str, question: str, limit: int = 5) -> list[MemoryHit]:
        limit = max(1,min(int(limit),25))
        # Confidence can move a hit by up to 10%, so rank a few more than are returned.
        rows = self.store.search(namespace, question, limit=limit*4)
        hits = [MemoryHit(row['id'],row['subject'],row['content'],row['score']*(1+0.1*row['confidence']),row['status'],row['digest']) for row in rows]
        return sorted(hits,key=lambda hit:(-hit.score,hit.id))[:limit]


class LearningPlanner:
    """Generates bounded proposals; never runs tools, trains models, or deploys agents."""
    ALLOWED = frozenset({'verify_claim','recheck_source','benchmark','review_conflict'})

    def __init__(self, store):
        self.store = store

    def propose(self, namespace: str, subject: str, objective: str, kind: str = 'verify_claim') -> dict:
        if kind not in self.ALLOWED:
            raise ValueError('unsupported learning action')
        if not all(isinstance(v,str) and v.strip() for v in (namespace,subject,objective)):
            raise ValueError('namespace, subject and objective required')
        if len(objective)>2000:
            raise ValueError('objective too long')
        return {'namespace':namespace,'subject':subject,'kind':kind,'objective':objective,'state':'awaiting_owner_approval'}

    def approve_and_queue(self, proposal: dict, owner_approved: bool = False):
        if owner_approved is not True or proposal.get('state') != 'awaiting_owner_approval':
            raise PermissionError('explicit owner approval required')
        if proposal.get('kind') not in self.ALLOWED:
            raise ValueError('invalid action')
        reason = proposal['kind'] + ': ' + proposal['objective']
        self.store.queue_learning(proposal['namespace'],proposal['subject'],reason)
        return {'state':'queued','namespace':proposal['namespace'],'subject':proposal['subject']}
