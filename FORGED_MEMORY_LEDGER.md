# Forged Memory Ledger

`poi_node.forged_memory.ForgedMemoryLedger` is an append-only, hash-chained record for PoI Genesis.

- Forged records cannot be updated or deleted through ordinary SQL DML (SQLite triggers).
- A false or invalid memory is *not erased*: an evidence-backed `invalidate` event retires it.
- `correct` appends a replacement linked to the invalidation. Every previous version remains in the ledger.
- `current` excludes invalidated memories. `verify` checks hash-chain integrity.

```python
from poi_node.forged_memory import ForgedMemoryLedger
with ForgedMemoryLedger('poi-ledger.db') as ledger:
    first = ledger.forge('genesis','example','Claim awaiting challenge','owner')
    invalid = ledger.invalidate(first,'Independent evidence refutes claim','source:review-123','owner')
    ledger.correct(invalid,'Corrected claim','owner')
    print(ledger.verify())
```

Run `python -m unittest discover -s tests -v`.

## Trust boundaries

This is **tamper-evident**, not tamper-proof: administrators with file access can replace the entire database and hashes. External signed checkpoints, protected backups, reviewer authentication, and independently validated evidence are required for stronger assurances. Reviewer names and evidence passed directly to this class are caller-supplied and not authenticated; [GOVERNED_PROMOTION.md](GOVERNED_PROMOTION.md) adds signatures and verified evidence. Truth cannot be determined automatically from a hash or a citation. The legacy `persistent_memory.py` tables are not retroactively protected by these new triggers; migrate vetted memories deliberately after review. State checks and appends share one write lock, so of several concurrent changes to a claim only the first succeeds.
