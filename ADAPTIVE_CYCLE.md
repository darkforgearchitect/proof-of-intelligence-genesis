# PoI Adaptive Cognitive Runtime v1.9

`AdaptiveLearningCycle` composes `LearningCycle` and `RegressionSupervisor` to monitor recorded held-out benchmark scores, identify regressions, generate corrective benchmark proposals, query prior long-term knowledge and journal the regression event.

```python
from poi_node.adaptive_cycle import AdaptiveLearningCycle
with AdaptiveLearningCycle('private-poi-state') as poi:
    result=poi.analyze_and_plan('genesis','coding','baseline','candidate')
    print(result)
```

**Boundaries:** This is a prototype orchestration layer, not an autonomous benchmark runner. Evaluation inputs are caller-supplied. The `authenticated_owner` flag is a placeholder for a real verified authorization service and MUST NOT be exposed as a public API. The system does not automatically run experiments, execute code, claim causality, or promote unverified memory. For production, bind signed approval to a canonical proposal hash, verify evaluator identities, execute held-out tests in isolated environments, require independently verified evidence, and implement cross-database transactional recovery. Run `python -m unittest discover -s tests -v`.
