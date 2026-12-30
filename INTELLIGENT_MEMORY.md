# Intelligent Memory and Governed Learning

This experimental layer adds keyword-ranked retrieval over **supported** current memory records and a bounded learning-task proposal interface. No external services, code execution, agent spawning or automatic model training are performed.

```python
from poi_node.persistent_memory import MemoryStore
from poi_node.intelligent_memory import IntelligentMemory, LearningPlanner
with MemoryStore('genesis-memory.db') as store:
    hits = IntelligentMemory(store).retrieve('genesis','research evidence')
    proposal = LearningPlanner(store).propose('genesis','research','independently verify claim')
    # Approval must be issued by an authenticated owner in the host application.
    # LearningPlanner(store).approve_and_queue(proposal, owner_approved=True)
```

## Next engineering milestones

1. Integrate the immutable forged-memory ledger as the canonical write path; current retrieval uses the existing reviewed memory database.
2. Add authenticated owner approvals and signed evaluator decisions, not caller-supplied booleans.
3. Add hybrid semantic/keyword retrieval, conflict resolution and citation spans.
4. Connect benchmark outcomes to learning proposals with held-out regression tests.
5. Introduce constrained research workers with budgets, rate limits and human-reviewed tool permissions.
6. Add secure backup, signed external checkpoint anchoring and distributed verification.

This is a learning **planning and retrieval** component, not autonomous intelligence or proof that stored claims are true. The 100-record scan is a bounded prototype; it requires pagination/indexing for large deployments.
