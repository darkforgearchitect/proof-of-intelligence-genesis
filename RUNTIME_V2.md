# PoI Cognitive Runtime v2.0: Trust and Evaluation Foundation

Implemented components:
1. Ed25519 signed, expiring, one-use approval records bound to a SHA-256 subject digest and an enrolled public key.
2. Bounded deterministic exact-match benchmark scoring for **caller-supplied** expected/actual values (no arbitrary code execution).
3. Independent multi-key attestation verification with a configurable quorum >=2.
4. Existing `DualMemory` + `ForgedMemoryLedger` can receive separately reviewed knowledge; automatic promotion is deliberately not enabled. See [GOVERNED_PROMOTION.md](GOVERNED_PROMOTION.md) for signature-gated promotion.
5. Persistent schedule registration and due-task polling; this does **not** start a background service or execute tasks.
6. Local read-only JSON telemetry at `127.0.0.1:8772/telemetry`, consumable by React.

## Setup

`python -m pip install -e '.[trust]'`

`python -m poi_node.runtime_v2_http`

`python -m unittest discover -s tests -v`

## Signed approval contract

Use `GovernanceRuntime.approval_payload` to construct canonical payload, sign `canonical(payload)` with the owner's Ed25519 private key stored outside Git, and call `register_approval`. The owner's public key must be enrolled in the `EvaluatorRegistry` with `role='owner'` by a trusted administrator. Attestations count only from the `evaluator` role. The benchmark subject digest is `SHA256(canonical({'suite':suite,'revision':revision,'cases':cases}))`. Approvals are one-use and expire.

## Security limitations

Enrolled evaluators are not automatically proven human or independent organizations. Key custody, independent evidence content review, and external checkpoint anchoring require further engineering. Exact-match benchmark cases are deterministic verification examples, not a general AI capability benchmark. The runtime does not train models, execute arbitrary generated code, or automatically promote memory. Never commit keys, research artifacts, or personal information. The telemetry endpoint is local-only and unauthenticated; do not expose it publicly.
