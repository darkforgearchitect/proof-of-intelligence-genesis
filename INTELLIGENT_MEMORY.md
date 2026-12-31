# Intelligent Memory and Governed Learning

This layer adds ranked full-text retrieval over **supported** current memory records and a bounded learning-task proposal interface. No external services, code execution, agent spawning or automatic model training are performed.

```python
from poi_node.persistent_memory import MemoryStore
from poi_node.intelligent_memory import IntelligentMemory, LearningPlanner
with MemoryStore('genesis-memory.db') as store:
    hits = IntelligentMemory(store).retrieve('genesis','research evidence')
    proposal = LearningPlanner(store).propose('genesis','research','independently verify claim')
    # Approval must be issued by an authenticated owner in the host application.
    # LearningPlanner(store).approve_and_queue(proposal, owner_approved=True)
```

## Search

`MemoryStore.search` and `ForgedMemoryLedger.search` rank with BM25 over an SQLite FTS5 index: rarer words count more, and a match in the subject counts twice. English word endings are ignored, so "measuring" finds "measured". Retracted and invalidated entries are never returned. The newest reviewed version of a subject is, even when an unreviewed one follows it.

- The index is built when an existing database is first opened for writing, and then updated with each insert.
- `score` only orders the hits of one search. Its scale changed from v0.4, so do not compare it with a stored threshold.
- It matches words, not meaning. For meaning, use the [memory service](MEMORY_SERVICE.md). Languages written without spaces match poorly.
- From the command line, search the signed ledger with `python -m poi_node.governance_cli search --question "retrieval recall"`.

## Next engineering milestones

1. Integrate the immutable forged-memory ledger as the canonical write path; current retrieval uses the existing reviewed memory database.
2. Add authenticated owner approvals and signed evaluator decisions, not caller-supplied booleans.
3. Add conflict resolution and citation spans.
4. Connect benchmark outcomes to learning proposals with held-out regression tests.
5. Introduce constrained research workers with budgets, rate limits and human-reviewed tool permissions.
6. Add signed external checkpoint anchoring and distributed verification.

This is a learning **planning and retrieval** component, not autonomous intelligence or proof that stored claims are true.
