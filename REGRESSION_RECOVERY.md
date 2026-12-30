# PoI Adaptive Regression Supervisor

This module implements a **read-only performance analysis and recovery-proposal** foundation:

1. Detect score regression across matched held-out benchmarks.
2. List potentially contributing revision changes, without claiming causality.
3. Identify a previous stronger baseline revision.
4. Create a corrective research proposal requiring review.
5. Compare future revisions on the same held-out benchmark identifiers.
6. Preserve independently reviewed results using the existing forged-memory and signed-ledger workflows (integration pending).

```python
from poi_node.regression_supervisor import RegressionSupervisor
with RegressionSupervisor('regressions.db') as supervisor:
    print(supervisor.compare('genesis','research','baseline','candidate'))
```

Default prototype gate: >=3 matched held-out benchmark IDs and a mean performance drop of >=0.05 on a 0-1 scale. These are engineering defaults, not statistical significance tests. Evaluation scores, held-out flags, evidence references and revision labels are caller supplied; they must be authenticated and validated in production. This code does not execute benchmarks, retrain models, automatically revert code, or forge knowledge. Run `python -m unittest discover -s tests -v`.
