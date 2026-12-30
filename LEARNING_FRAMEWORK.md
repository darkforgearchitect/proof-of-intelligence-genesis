# PoI Genesis v0.3: Persistent Learning + Grounding

## Implemented

- SQLite persistent claims, append-only observations, skill performance summaries and learning events.
- Beta(1,1) Bayesian performance update per agent/benchmark/version. This updates a competence estimate, **not model weights**.
- Source-diversity screening with explicit `unverified`, `supported`, and `contested` classifications. `supported` means multiple provider labels, **not factually proven**.
- Optional Google Search grounding via Gemini GenerateContent API, using `GEMINI_API_KEY` in environment.
- Crossref DOI metadata lookup as a second provider. Crossref metadata validates bibliographic existence, **not the truth of a paper's claims**.
- Unit tests use deterministic local records, with no simulated external evidence.

## Python example

```python
import sqlite3
from poi_node.learning import learn_claim,observe,assess,update_skill,competence
from poi_node.grounding import google_grounding,crossref_doi
c=sqlite3.connect('learning.db')
claim=learn_claim(c,'A specific falsifiable research claim')
print(google_grounding('A specific falsifiable research claim'))
print(crossref_doi('10.1109/CVPR.2016.90'))
# Review actual source text manually, then record each source and its stance:
# observe(c,claim,'google','source-id','source-url','supports','reviewed evidence excerpt')
print(assess(c,claim))
update_skill(c,'genesis','code-tests','v1',True)
print(competence(c,'genesis','code-tests','v1'))
```

## Research safeguards

1. Do not auto-label Google search results as supporting claims; inspect primary sources and counterevidence.
2. Search engines can surface duplicate syndications. Provider diversity does not guarantee independent evidence.
3. Claims can change over time; preserve dated observations and re-check for retractions or updates.
4. Keep secrets out of repositories and logs. External grounding transmits query text to providers.
5. Do not treat an AI-generated answer, a DOI, or a ledger hash as proof of truth.
6. Self-improvement requires a separately reviewed training/evaluation pipeline with held-out benchmarks, regression gates and rollback.

## Next engineering work

Add authenticated reviewers, signed provenance, knowledge revision and retraction handling, vector retrieval, and sandboxed evaluation of proposed model/prompt changes. The current learning loop is persistent evaluation-driven competence tracking and evidence collection, not autonomous model retraining.

Run `python -m unittest discover -s tests -v`.
