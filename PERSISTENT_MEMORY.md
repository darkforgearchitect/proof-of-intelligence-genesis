# PoI Genesis Persistent Memory Engine

`poi_node.persistent_memory.MemoryStore` provides a local, durable SQLite knowledge store with WAL, versioned memories, evidence references, human review, safe retrieval defaults, integrity checks, and a crash-recoverable learning queue. Python standard library only.

## Quick start

```python
from poi_node.persistent_memory import MemoryStore
with MemoryStore('genesis-memory.db') as memory:
    claim = memory.remember('genesis', 'material-property', 'Research hypothesis')
    memory.attach_evidence(claim['id'], 'doi:example', 'Source excerpt captured for review', 'supports')
    # Only an authorized reviewer should call review after validating source content.
    memory.queue_learning('genesis', 'material-property', 'independent replication')
    print(memory.recall('genesis'))  # [] until supported by review
```

Run: `python -m unittest discover -s tests -v`.

## Continuous learning integration

An authorized scheduler calls `lease_task`, performs source research and evaluation outside this module, records versioned claims and evidence, requests human review, then calls `finish_task`. A crashed worker's lease expires for retry. This module **does not** autonomously research, train a model, or prove truth. Evidence digests protect recorded references, but the source itself must be independently checked. SQLite WAL is local persistence, not distributed consensus. Back up the database with SQLite's backup API and protect it with filesystem permissions. Avoid storing secrets or private user data without consent.
