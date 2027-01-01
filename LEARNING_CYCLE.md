# PoI Cooperative Learning Cycle v1.7

`LearningCycle` integrates existing local modules into a single coordinator. The user specified steps 1-9; step **10 is proposed as regression monitoring and feedback-driven re-planning**.

1. Receive observation (`observe`).
2. Persist event digest (`CognitiveJournal`).
3. Query long-term memory (`DualMemory`).
4. Record evidence-review decisions (`record_evidence_review`).
5. Identify missing long-term knowledge (`knowledge_gap`).
6. Generate bounded learning proposal (`LearningPlanner`).
7. Require approval at a trusted host boundary (`request_consolidation`).
8. Append reviewed content to forged memory ledger (`DualMemory.consolidate`).
9. Record benchmark prediction and outcome (`evaluate`).
10. Monitor calibration/regressions and propose further investigation (future automated scheduling).

```python
from poi_node.learning_cycle import LearningCycle
with LearningCycle('private-poi-state') as cycle:
    observation=cycle.observe('genesis','session-1','topic','New hypothesis')
    print(observation)
    # No long-term promotion without independent evidence and owner approval.
```

**Security:** Call `enable_governance` to require signed approvals ([GOVERNED_PROMOTION.md](GOVERNED_PROMOTION.md)). Without it, the approval boolean is not authenticated and `record_evidence_review` records caller-supplied identities; do not expose this coordinator as a remotely writable service. Add signed evidence-review records, held-out benchmark execution and strict source-content validation before production. The learning cycle journals digests and metadata, while the memory service also journals the text of agent messages, and working memory still contains raw observation text locally. Protect the database with OS access controls and encryption. No autonomous external action or neural-weight training is performed. Run `python -m unittest discover -s tests -v`.
