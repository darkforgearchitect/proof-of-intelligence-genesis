# PoI Genesis × DeepML Ollama Modelfile profiles

These are **custom runtime profiles**, not fine-tuned weights or measured performance improvements. Ollama supports `FROM`, `PARAMETER`, and `SYSTEM` directives. The original model templates and stop tokens are inherited; do not replace them without inspecting `ollama show --modelfile` for the source model.

## Native Windows PowerShell

Check the installed source names:

```powershell
ollama list
ollama show --modelfile Maternion/mimo-v2.6-heretic:9b
```

From the repository root, create custom aliases:

```powershell
ollama create poi-orchestrator:local -f .\modelfiles\Modelfile.deepml-orchestrator
ollama create poi-engineer:local -f .\modelfiles\Modelfile.deepml-engineer
ollama create poi-researcher:local -f .\modelfiles\Modelfile.deepml-researcher
ollama create poi-persona:local -f .\modelfiles\Modelfile.deepml-persona
ollama list
```

Try one model:

```powershell
ollama run poi-engineer:local "List tests needed to verify a Rails database configuration change."
```

## Role routing

- Orchestrator: `poi-orchestrator:local`
- Developer, QA, automation: `poi-engineer:local`
- Research, architecture, security review: `poi-researcher:local`
- Persona interviewing and documentation: `poi-persona:local`
- Embeddings: keep using the existing `nomic-embed-text:latest` directly with `/api/embed`; it is not a chat model.

## Performance and safety

- The `num_ctx` values (4096 or 8192) and `num_predict` limits are starting configurations, **not benchmarks**. Reduce `num_ctx` to 4096 on larger models if memory is constrained. Validate model-specific support with `ollama show` and local tests.
- Prefer sequential model calls and short model residency on a 32 GB Windows development machine. Avoid assuming the model file size equals peak RAM use.
- Ollama API callers can override some runtime options; align the PoI client configuration with these profiles. Merely creating aliases does not automatically change `poi_node.ollama` routing.
- Custom system instructions are guidance, **not a security boundary**. Never pass raw private questionnaire answers to an LLM without explicit consent; enforce permissions outside the model.
- These aliases do not grant human identity or owner authorization. Do not auto-deploy or auto-promote claims to the governed ledger.

## Verify

```powershell
ollama show --modelfile poi-engineer:local
ollama run poi-orchestrator:local "Plan an evidence-based Rails regression investigation."
```

For runtime measurement, record latency, token counts, load duration, memory pressure, and task-quality results on a fixed benchmark set before declaring an optimization successful.
