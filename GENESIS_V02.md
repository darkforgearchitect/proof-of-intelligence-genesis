# Proof of Intelligence Genesis Node v0.2

New capabilities:

- Re-hash stored local evidence files and report missing or modified artifacts.
- Export ledger head checkpoints using exclusive file creation to prevent overwrites.
- Verify checkpoint against the current ledger state.
- Optional **loopback-only**, read-only HTTP endpoints `/health` and `/audit`.
- Unit tests for evidence mutation detection and checkpoint verification.

## Windows PowerShell

```powershell
python -m unittest discover -s tests -v
python -m poi_node.admin audit --db poi.db
python -m poi_node.admin checkpoint --db poi.db --file checkpoint-001.json
python -m poi_node.admin check-checkpoint --db poi.db --file checkpoint-001.json
python -m poi_node.admin serve --db poi.db --port 8766
```

Browse [local health](http://<scrubbed-url-domain>/health) while the optional server runs.

## Trust boundaries

- The API binds only to 127.0.0.1. Do not expose it publicly without authentication, TLS and rate limiting.
- The checkpoint is **not signed** and not independently anchored. It is only an integrity snapshot.
- Artifact paths are local; the audit does not independently validate the scientific claims in the artifacts.
- No remote discovery, autonomous deployment or self-replication.
- Production integration requires authenticated reviewer identities, signed attestations, encryption, tenant isolation and external checkpoints.
