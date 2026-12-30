# PoI Universal Integration SDK v0.4

**Scope:** Portable evidence memory and evaluation middleware, not a universal intelligence model. It can be embedded in compatible Python applications and bridged to other runtimes over a local JSON API. Framework-specific adapters and production authentication are future work.

## Install (Windows PowerShell)

```powershell
python -m pip install -e .
python -m unittest discover -s tests -v
python examples/host_integration.py
python -m poi_node.adapter_http
```

## API contract

- `PoIBridge.context(Interaction)`: consent-aware context envelope; no automatic conversation retention.
- `PoIBridge.propose_knowledge(statement,consent=True)`: store an **unverified** claim.
- `PoIBridge.add_reviewed_evidence(...)`: record manually reviewed source observations.
- `PoIBridge.record_feedback(...)`: update benchmark-specific competence estimate.
- Local JSON endpoint: `POST /v1/context`, `GET /v1/health` on loopback port 8767.

## Target integrations

- Python: direct SDK import (implemented).
- JavaScript, TypeScript, Rust, Go, desktop/mobile: JSON bridge contract (local prototype; SDKs not yet provided).
- MCP clients and Ollama tool calling: use the [memory service](MEMORY_SERVICE.md), which is the recommended integration.
- LangChain, AutoGen, CrewAI, Semantic Kernel: host-side wrappers can call the SDK; no vendor-specific integration is claimed yet.

## Human intelligence integration

Humans provide consent, corrections, benchmark feedback and evidence review. The bridge never treats a human statement or AI answer as proven truth without evidence. It does not capture private conversations automatically.

## Production gates

Add authenticated users, per-tenant authorization, encryption, consent revocation and deletion, audit trails, rate limits, and signed evidence provenance before remote exposure. The local HTTP server is **not authenticated** and must not be bound publicly.
