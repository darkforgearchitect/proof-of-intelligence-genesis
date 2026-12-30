# PoI Dual-Tier Memory

`poi_node.dual_memory.DualMemory` adds an isolated short-term SQLite working database and a separate append-only long-term `ForgedMemoryLedger` database.

- **Short-term:** session-scoped, bounded TTL (1 second to 7 days), recall, expiry cleanup.
- **Long-term:** reviewed promotion into the existing hash-chained forged ledger; no overwrite or deletion of forged history.
- **Consolidation:** requires explicit approval, reviewer label, and evidence reference. The `approved=True` flag is a local prototype, not authenticated identity. The evidence reference is required but currently **not** independently verified or stored in the long-term event.
- **Correction:** invalidate an incorrect forged memory with documented evidence, then append a correction through the existing ledger API.

```python
from poi_node.dual_memory import DualMemory
with DualMemory('working.db','permanent.db') as memory:
    item=memory.remember_short('genesis','session-001','research-topic','Preliminary observation')
    print(memory.recall_short('genesis','session-001'))
    # After independent evidence review and authenticated owner approval:
    # memory.consolidate(item,'reviewer-id','evidence-reference',approved=True)
```

Run: `python -m unittest discover -s tests -v`.

**Operational boundaries:** Both stores are local SQLite. Short-term cleanup removes expired working records, not permanent records. Long-term event history remains append-only. This does not create neural memory or independently prove factual truth. A production deployment needs authenticated approval, evidence-bound signed attestations, durable cross-database promotion recovery, privacy retention controls, encrypted backups and distributed replication. Never store credentials or sensitive research artifacts in these databases without access controls and encryption.
