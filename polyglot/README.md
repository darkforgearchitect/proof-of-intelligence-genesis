# PoI Polyglot Stack

**Contract:** a memory receipt is `{namespace, subject, content_sha256}`. Raw research content and secrets stay outside source control. The implementations here are independent reference components, not yet a distributed production system.

- Python: existing `poi_node` memory, ledger, learning and research services; `quantum/cirq_demo.py` simulation.
- Rust: `rust/` deterministic SHA-256 receipt CLI.
- Go: `go/` local read-only health endpoint.
- PostgreSQL: `sql/001_memory.sql` immutable event schema.
- React + TypeScript: `web/` live dashboard for a PoI state directory, served by `python -m poi_node.dashboard_http` ([guide](../DASHBOARD.md)).
- NASM: `asm/` tiny x86-64 Linux assembly demonstration.
- Yul and Huff: `evm/` minimal EVM compilation fixtures; no autonomous deployment.
- OpenQASM: `quantum/bell.qasm` circuit sample.

Apart from the dashboard, these components do not currently interoperate end-to-end. For production, introduce versioned JSON schemas, signed authenticated APIs, PostgreSQL migrations, permissioned workers, and integration tests. Keep the immutable ledger canonical and use PostgreSQL for multi-node metadata, not a replacement for external signed anchoring.

## Commands

Rust: `cd polyglot/rust && cargo test && cargo run -- genesis example hello`
Go: `cd polyglot/go && go test ./... && go run .` (127.0.0.1:8780/health)
Web: `cd polyglot/web && npm ci && npm run build`
Python quantum: `python -m pip install cirq-core && python polyglot/quantum/cirq_demo.py`
NASM (Linux x86-64): `nasm -f elf64 polyglot/asm/hello.asm -o hello.o && ld hello.o -o hello && ./hello`

Do not run or deploy EVM examples with funds. All network and chain operations require explicit approval.
