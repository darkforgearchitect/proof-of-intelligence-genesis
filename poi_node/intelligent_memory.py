"""Evidence-aware memory retrieval and governed learning recommendations."""
from __future__ import annotations
import math
import re
from dataclasses import dataclass

TOKEN = re.compile(r'[a-z0-9]{2,}', re.I)


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.casefold()))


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
        if not question.strip():
            return []
        query = tokens(question)
        if not query:
            return []
        # Bounded scan; only reviewed, current memories are eligible.
        rows = self.store.recall(namespace, '', limit=100, supported_only=True)
        results = []
        for row in rows:
            subject = tokens(row['subject'])
            content = tokens(row['content'])
            intersection = len(query & (subject | content))
            if not intersection:
                continue
            score = (2 * len(query & subject) + len(query & content)) / max(1, len(query))
            score *= 1 + 0.1 * min(1.0, max(0.0, float(row['confidence'])))
            results.append(MemoryHit(row['id'],row['subject'],row['content'],round(score,4),row['status'],row['digest']))
        return sorted(results,key=lambda x:(-x.score,x.id))[:max(1,min(int(limit),25))]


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
