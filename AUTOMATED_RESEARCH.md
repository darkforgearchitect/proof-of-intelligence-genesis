# PoI Approved Research Discovery Worker

`ResearchWorker` performs one approved external discovery run and stores candidate source references in SQLite. Providers: Google Gemini grounding (requires `GEMINI_API_KEY`) and Crossref DOI metadata. Neither source discovery nor DOI metadata alone verifies a scientific claim.

```python
from poi_node.research_worker import ResearchWorker
with ResearchWorker('research.db') as worker:
    result = worker.run('10.1038/example-doi',provider='crossref',approved=True)
    print(result,worker.candidates(result['run_id']))
```

Run tests: `python -m unittest discover -s tests -v`.

Security: `approved=True` is a prototype caller flag, **not authenticated authorization**. Deploy only behind an authenticated owner-controlled API. Never put credentials in source code, commits, or logs. Use OS environment variables or a secret manager. Research runs are single-shot and bounded to 25 candidate references; no unrestricted crawling, no autonomous tool execution, no agent spawning, and no automatic elevation of source candidates into verified memory. Before production add a persistent approval ledger, per-provider rate limits, scheduled workers, source-content review, cross-source contradiction analysis and evaluator signatures.
