# PatchPilot eval report: comparison

- **Date:** 2026-12-12 20:46
- **PatchPilot commit:** `6574daf-dirty`
- **Models:** gemini:gemma-4-31b-it
- **Config:** configs\gemma.yaml
- **Tasks:** 5 (split: dev)
- **Limits:** None

## Summary

| Metric | planner_reviewer |
| --- | --- |
| Runs (excl. infra errors) | 5 |
| Resolve rate | 40.0% (2/5) |
| pass^k (all k runs resolved) | 40.0% (2/5), k=1 |
| Regression rate | 0.0% |
| Cheating rate | 0.0% |
| Agent claimed success | 40.0% |
| Cost USD, median / p95 | 0.0000 / 0.0000 |
| Time s, median / p95 | 1810.4 / 1833.1 |
| LLM steps, median / p95 | 15 / 17 |
| Tokens, median / p95 | 34471 / 42064 |
| Infrastructure errors (not counted) | 0 |

## Per task

| Task | Split | planner_reviewer |
| --- | --- | --- |
| datespan-saturday-weekend | dev | ✗ |
| ledger-add-merges-quantity | dev | ✓ |
| ledger-discount-percent | dev | ✓ |
| minicache-get-refreshes | dev | ✗ |
| textkit-truncate-width | dev | ✗ |

✓ resolved, ✗ not resolved, I infrastructure error (excluded).
