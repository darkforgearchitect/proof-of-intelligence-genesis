# Durable Cognitive Journal

`CognitiveJournal` extends PoI's cooperative workspace with durable SQLite event persistence, idempotency keys, immutable event rows, per-consumer replay cursors, and SHA-256 payload checks. Events are informational only. It does not automatically execute agents or promote claims to verified memory.

```python
from poi_node.cognitive_journal import CognitiveJournal
with CognitiveJournal('cognitive-events.db') as journal:
    eid=journal.publish('mission-001-observation','genesis','research','observation',{'status':'unverified'})
    print(journal.pending('analyst','genesis'))
    journal.acknowledge('analyst','genesis',eid)
```

**Semantics:** at-least-once replay until acknowledged. Consumers must be idempotent; acknowledgements must follow successful processing. Cursors are monotonic but out-of-order acknowledgements can skip earlier messages, so process in ascending order. Idempotency keys must be globally unique. The journal is local, not distributed consensus, and digest checks alone do not prevent privileged database replacement. Never place sensitive research artifacts, credentials or private conversations in event payloads. Use encrypted storage and authenticated service boundaries for production. Run `python -m unittest discover -s tests -v`.
