# Genesis Ever-Learning Mind v0.5

This is the **birth of a persistent learning workflow**, not a conscious or autonomously intelligent mind. Learning is driven by durable evidence, review and benchmarks. It cannot guarantee that each cycle makes the underlying AI model smarter.

## Components

- Durable SQLite learning-task queue: research, review, benchmark.
- Priority, bounded attempts, lease expiration and crash recovery.
- Manual learning `tick` to claim one due task. No background self-propagation or unbounded loops.
- Human decision history for knowledge promotion.
- Integration with PoI claim assessment and benchmark competence estimation.
- Portable SDK foundation for future framework adapters.

## Windows PowerShell

```powershell
python -m unittest discover -s tests -v
python -m poi_node.mind_cli init --db mind.db
python -m poi_node.mind_cli queue --db mind.db --kind research --subject claim-001 --priority 8
python -m poi_node.mind_cli tick --db mind.db
# Copy task ID from the tick result:
python -m poi_node.mind_cli finish --db mind.db --task TASK_ID --notes "Reviewed source evidence"
python -m poi_node.mind_cli review --db mind.db --subject claim-001 --decision approved --reviewer authorized-human --notes "Evidence reviewed"
```

## Evolution gates

1. Propose hypothesis and research task.
2. Gather multiple independent sources, including contradictory evidence.
3. Store source hashes, provenance and uncertainty.
4. Run versioned benchmarks with held-out evaluations.
5. Require human review before promoting knowledge or changing agent behavior.
6. Monitor regressions and support rollback.

## Next engineering work

Add authenticated reviewers, retriever/reranker, scheduling service with resource budgets, held-out benchmark runner, versioned prompt/model artifacts, evaluation comparisons and opt-in cloud synchronization. Nothing here automatically retrains neural weights or creates additional agents.
