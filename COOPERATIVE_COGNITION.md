# Cooperative Cognitive Workspace

`CognitiveWorkspace` provides a bounded, deterministic information exchange between independently registered computational modules. A `Thought` is a typed informational message with source, topic, priority, and evidence reference. `EvidenceGate` flags unsupported statements. The workspace performs no network requests, file mutations, agent spawning, or external execution.

```python
from poi_node.cognitive_workspace import CognitiveWorkspace, Thought, EvidenceGate
workspace=CognitiveWorkspace(capacity=128,max_rounds=4)
workspace.register('evidence-gate',EvidenceGate())
workspace.publish(Thought('research','hypothesis','Candidate finding',priority=5))
print(workspace.cycle())
```

## Intended cooperating modules

1. Attention prioritizer: rank incoming observations.
2. Working-memory interface: supply bounded session context.
3. Episodic retrieval: recall past research outcomes.
4. Semantic verifier: retrieve reviewed knowledge with provenance.
5. Procedural evaluator: recommend benchmark-tested workflows.
6. Metacognitive critic: measure calibration and uncertainty.
7. Governance gate: flag risky actions for owner review.
8. Consolidation controller: propose, but never automatically approve, long-term memory promotion.

Only the generic event workspace and sample evidence gate are implemented here. The other interfaces are design targets, not integrated runtime agents. This computational analogy does not establish consciousness or a human conscience. Before production add durable event IDs, deduplication, replay protection, authentication, resource budgets, asynchronous worker isolation, and integration tests. Run `python -m unittest discover -s tests -v`.
