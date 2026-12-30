# PoI Capability Index (PCI) v0.6

**Not a human IQ score.** The PoI Capability Index is a transparent, domain-weighted **0-100 benchmark performance index**. No psychometric norming or equivalence to human IQ is claimed.

## Domains

Reasoning, knowledge, coding, research, planning, calibration, memory, safety.

## Scoring

- Store a normalized 0..1 result for each versioned benchmark and the number of evaluated items.
- Only include held-out evaluations with `contamination_status=cleared`.
- Compute each domain's sample-weighted average, multiplied by 100.
- Overall PCI is the equal-weighted mean of eligible domains, available only after at least four domains have at least 20 samples each.
- An approximate Wilson interval is reported per domain, but for fractional/continuous scores it is **not a statistically valid confidence interval**. Replace with per-item bootstrap or a task-appropriate estimator for publication.
- Missing domains remain missing; do not impute zeros or fabricate IQ values.
- Benchmark exposure, evaluator conflicts, dataset shift, prompt changes and model version changes must be documented before comparisons.

## Windows CLI

```powershell
python -m unittest discover -s tests -v
python -m poi_node.metrics_cli report --agent genesis
```

To record actual evaluations, provide a real evidence hash and a reviewed contamination classification. Do not create fake scores.

## Future upgrades

Per-item result tables, bootstrap intervals, calibration/ECE, Brier score, task difficulty normalization, baseline-relative effect sizes, time-series regression detection, signed benchmark manifests, independent reviewer attestations, and dashboard charts. The current index is an engineering prototype, not a validated intelligence assessment instrument.
