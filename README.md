# Proof of Intelligence (PoI) | Genesis Cognitive Runtime

**D4RKF0RGE / DeepML** · Local-first, evidence-governed AI memory and evaluation research platform.

> **Research status:** PoI is a developing software framework for durable memory, reproducible evaluation, and governed learning. It does **not** prove consciousness, AGI, subjective experience, or the truth of claims merely because they were recorded or signed. Implementations below are prototypes unless explicitly stated otherwise.

## Vision

Build a portable intelligence-support layer that can **observe, remember, retrieve, question, evaluate, correct, and measure improvements** across cooperating AI systems. Every consequential memory promotion or external execution should require evidence, provenance, and authenticated human governance.

## Capabilities at a glance

| Subsystem | Current foundation | Important limitation |
|---|---|---|
| Genesis evidence ledger | SQLite records, SHA-256 hashes, verification CLI | Local integrity is not independent truth verification |
| Dual-tier memory | Expiring session memory plus forged long-term history | Boolean approval is a local prototype; use governed promotion |
| Forged memory | Append-only corrections and invalidation history | Privileged database replacement remains possible |
| Memory service | Shared memory for any AI tool over MCP or function calling: search, notes, agent messages ([guide](MEMORY_SERVICE.md)) | Local only; agent names are not authenticated |
| Memory search | Full-text ranking, plus optional search by meaning with a local Ollama model | Compares every memory in a namespace per search |
| Observer | Lists contradictions, regressions, unanswered questions and pending proposals for a person | Fixed rules; does not judge truth |
| Vision, speech and personas | Live camera, microphone, voice commands and conversation in a chosen role, using local Ollama models ([guide](VISION_AND_SPEECH.md)) | Models mishear and misread; results stay unverified |
| Agent Lounge | Conversations between you, agents and swarms, and shared lessons ([guide](AGENT_LOUNGE.md)) | Local models speak one at a time; their agreement proves nothing |
| Dynamic Developer | Writes, checks and repairs code in 22 languages, or any you add; one intent, many languages ([guide](AI_CODING.md)) | Passing checks do not prove that code is correct or safe |
| Workshop and projects | Hosts proven algorithms, tools, gates, agents, workflows and frameworks over MCP, and runs projects with a full agent stack and quality gates ([guide](WORKSHOP.md)) | Gates and tests are no proof of correct or safe software; you accept the results |
| Virtual workstations | Agents choose a tech stack, tools, agents and plan, and get a working project folder; fills company, patent, contract and token documents ([guide](WORKSTATIONS.md)) | Not a sandbox; documents are drafts for a professional; no profit forecasts |
| Local computer | Measures, compares and tunes local models, gives each agent its own, checks health, and does tasks and sign-up forms with your approval ([guide](LOCAL_COMPUTER.md)) | Approved commands run with your rights, not in a sandbox |
| Sharing | Signed, encrypted notes and lessons sent directly between chosen computers ([guide](SHARING.md)) | Files carried by you; received notes stay unverified |
| Knowledge library | Sourced entries by topic, each labelled demonstrated, simulated or proposed; includes quantum materials and networks, and security research ([guide](KNOWLEDGE_LIBRARY.md)) | Read from abstracts; unverified until signed |
| Simulation | Quantum circuits, qudits, a molecule, the Hubbard model, driven spins and hybrid learning with Cirq, qsim, OpenFermion and TensorFlow, each checked independently ([guide](SIMULATION.md)) | Small systems on a classical computer; not device measurements |
| Research discovery | Google Grounding and Crossref adapters | Discovered sources are not automatically verified |
| Cognitive workspace | Bounded cooperating message handlers | Not a conscious mind or autonomous executor |
| Cognitive journal | Durable events, deduplication and replay cursors | Local-only event bus |
| Cognitive learning cycle | Observation, gap detection, proposals, calibration | Several approval interfaces remain prototypes |
| Regression supervisor | Held-out score comparisons and recovery proposals | Benchmarks are caller-supplied |
| Governed long-term memory | Signed promotion, correction and invalidation: owner approval, evaluator quorum, vault evidence checks, crash recovery and audit ([guide](GOVERNED_PROMOTION.md)) | Proves authorization, not truth; same-process code can bypass it |
| Runtime v2 governance | Ed25519 approvals, evaluator quorum, owner/evaluator roles and revocation | Enrollment relies on a trusted local administrator |
| Runtime v2 benchmarks | Bounded deterministic expected/actual scoring | Not a general AI evaluation sandbox |
| Encrypted backups | One authenticated file per backup, taken while running, with test restores ([guide](BACKUP.md)) | Full copies only; you store the key and remove old files |
| Live dashboard | Read-only React console with per-run access token, live ledger, integrity checks and alerts ([guide](DASHBOARD.md)) | This computer only; needs Node.js once to build |
| Runtime v2 telemetry | Read-only localhost JSON endpoint | Unauthenticated; the live dashboard supersedes it |
| Polyglot examples | Rust, Go, PostgreSQL, React/TS, Cirq/QASM, NASM, Yul, Huff | Reference components, not end-to-end production services |

## Architecture

1. **Observe:** receive a research observation and store temporary working context.
2. **Journal:** persist a bounded cognitive event with a content digest.
3. **Recall:** query existing long-term knowledge and relevant historical experiences.
4. **Assess:** record source evidence, contradictions, and evaluator decisions.
5. **Plan:** identify knowledge gaps and generate bounded learning proposals.
6. **Authorize:** require a signed, scoped owner approval for protected operations.
7. **Evaluate:** compare revisions on reproducible held-out benchmarks.
8. **Consolidate:** preserve reviewed knowledge in append-only long-term history.
9. **Reflect:** monitor calibration, regressions, and possible contributing changes.
10. **Repeat:** propose further investigation without granting unrestricted autonomy.

Some steps are integrated prototypes; authenticated consolidation is available when governance is enabled; independent evidence review, scheduled benchmark execution, and cross-service recovery are not yet end-to-end.

## Windows 11 PowerShell quickstart

From the repository root:

```powershell
python --version
python -m pip install -e ".[trust]"
python -m unittest discover -s tests -v
python -m poi_node init --db poi.db
python -m poi_node verify --db poi.db
```

To run the signed workflow, memory service, backups, dashboard and live page in a temporary folder and see what works on your computer:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows_check.ps1
```

To report existing evaluations:

```powershell
python -m poi_node report --db poi.db --agent genesis
```

To record an **actual** evaluation artifact, replace the example path and metric values with independently measured results:

```powershell
python -m poi_node record --db poi.db --agent genesis --benchmark unit-suite --version v1 --artifact .\results.json --evaluator human-reviewer --metric pass_rate --value 0.95 --unit ratio --samples 20 --passed
python -m poi_node verify --db poi.db
```

The command above is a usage example, **not a claim that the example scores or artifact exist**. Do not fabricate evaluation data.

### Cognitive learning-cycle example

```python
from poi_node.learning_cycle import LearningCycle

with LearningCycle('private-poi-state') as poi:
    observation = poi.observe('genesis', 'session-001', 'research-topic', 'Hypothesis awaiting verification')
    print(observation)
```

### Live dashboard

```powershell
npm --prefix polyglot/web ci
npm --prefix polyglot/web run build
python -m poi_node.dashboard_http --state private-poi-state --open
```

See [DASHBOARD.md](DASHBOARD.md).

### Local telemetry

```powershell
python -m poi_node.runtime_v2_http
```

Open `http://127.0.0.1:8772/telemetry` locally. The endpoint is read-only, localhost-bound, and **not authenticated**. Do not expose it publicly.

## Repository guide

- `poi_node/`: ledger, memory, grounding, cognition, learning, regression, trust, and v2 runtime modules.
- `tests/`: unit-test definitions and regression checks.
- `polyglot/`: independent Rust, Go, PostgreSQL, React/TypeScript, Cirq/OpenQASM, NASM, Yul, and Huff reference examples.
- `GOVERNED_PROMOTION.md`: signed memory promotion, correction, invalidation, recovery, audit and operator CLI.
- `MEMORY_SERVICE.md`: MCP server, tools, search by meaning, agent messages and observer.
- `AI_CODING.md`: languages, code checks, the Dynamic Developer and intent files.
- `WORKSHOP.md`: what agents can reuse, projects, workspaces and the agent stack.
- `WORKSTATIONS.md`: tech stacks, workstations, document packages and the crypto market.
- `SIMULATION.md`: quantum and learning simulations and their checks.
- `AGENT_LOUNGE.md`: group conversations, swarms and lessons.
- `LOCAL_COMPUTER.md`: tuning, several models, health, approved tasks and sign-up forms.
- `SHARING.md`: notes and lessons between computers.
- `BACKUP.md`: encrypted backup, verification and restore.
- `RUNTIME_V2.md`: signed approval and evaluation contracts.
- `ADAPTIVE_CYCLE.md`, `REGRESSION_RECOVERY.md`: learning and performance monitoring.
- `DUAL_MEMORY.md`, `FORGED_MEMORY_LEDGER.md`: memory retention and correction policies.
- `TRUST_AND_ARTIFACTS.md`: signing and private artifact storage.
- `AGENTS.md`: rules for coding agents; `CLAUDE.md` points to it.
- `CONTRIBUTING.md`, `SECURITY.md`: collaboration and responsible disclosure.

## Security and governance

- Keep signing keys, API credentials, private artifacts, research records, and personal data **outside Git**.
- `.gitignore` is defense-in-depth, not a guarantee against already tracked secrets.
- Store sensitive evidence in a restricted, encrypted location; commit only approved metadata and non-sensitive references.
- Treat evaluator labels as untrusted until keys and real-world identities are independently enrolled and verified.
- Signed hashes prove integrity relative to a trusted key, **not factual correctness**.
- Review evidence before permanent memory promotion. Incorrect memories are invalidated and corrected by append-only events rather than silently rewritten.
- Never grant agents permission to test remote systems, deploy code, or provision new agents based only on discovery results.

## Current development status

Source modules and tests are committed, but complete live integration, production hardening, and deployment have **not** been verified. Runtime v2 adds signed single-use approvals, a bounded deterministic benchmark engine, multi-evaluator signature verification, persisted schedules, and localhost telemetry. It does not automatically execute scheduled jobs, train models, or deploy agents.

## Roadmap

1. Add independent evidence-content review and publish checkpoints to an external anchor.
2. Implement isolated, authorized benchmark workers with genuine held-out evaluation datasets.
3. Detect contradictions between different subjects.
4. Run reproducible integration tests across the Python, Rust, Go, and PostgreSQL layers.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening an issue or pull request. Use [SECURITY.md](SECURITY.md) for responsible vulnerability reporting. Funding options are configured in `.github/FUNDING.yml` once verified sponsor destinations are available.

**Research principle:** Claims of intelligence must be supported by independently reviewable performance evidence, not self-reported scores or the quantity of stored memories.
