# Proof of Intelligence | Genesis Node

Standalone, local-first Proof of Intelligence (PoI) development seed for D4RKF0RGE / DeepML.

**PoI means verifiable evidence of benchmark performance. It is not proof of consciousness, AGI, or correctness of research claims.**

## Windows PowerShell quickstart

```powershell
python -m unittest discover -s tests -v
python -m poi_node init --db poi.db
python -m poi_node verify --db poi.db
```

Submit real, independently collected evidence:

```powershell
python -m poi_node record --db poi.db --agent genesis --benchmark unit-suite --version v1 --artifact .\results.json --evaluator human-reviewer --metric pass_rate --value 0.95 --unit ratio --samples 20 --passed
python -m poi_node verify --db poi.db
python -m poi_node report --db poi.db --agent genesis
```

The `record` command hashes the actual artifact bytes. No synthetic evaluation data is generated. The node does not execute arbitrary AI code, discover devices, install agents, or publish evidence automatically.

## Architecture

- SQLite append-only hash chain, serialized writes, evidence SHA-256
- Local CLI to initialize, record, verify, and report
- GitHub Actions validation on pull requests and manual dispatch
- Future: signed checkpoints, authenticated reviewers, Firebase/Cloudflare/Fly adapters, genetic-memory evidence gates

## Limitations

This is a single-node development implementation. Local database administrators can replace the entire database; independent anchoring/signatures are required for stronger tamper evidence. Evaluator names are labels, not authenticated identities. Preserve artifact files securely and never commit sensitive research data, credentials or EINs.
