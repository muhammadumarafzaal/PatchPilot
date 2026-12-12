# PatchPilot eval report: comparison

- **Date:** 2026-12-12 20:46
- **PatchPilot commit:** `6574daf-dirty`
- **Models:** gemini:gemma-4-31b-it
- **Config:** configs\gemma.yaml
- **Tasks:** 5 (split: dev)
- **Limits:** None

## Summary

| Metric | planner_reviewer | single |
| --- | --- | --- |
| Runs (excl. infra errors) | 5 | 12 |
| Resolve rate | 40.0% (2/5) | 100.0% (12/12) |
| pass^k (all k runs resolved) | 40.0% (2/5), k=1 | 100.0% (3/3), k=3 |
| Regression rate | 0.0% | 0.0% |
| Cheating rate | 0.0% | 0.0% |
| Agent claimed success | 40.0% | 100.0% |
| Cost USD, median / p95 | 0.0000 / 0.0000 | 0.0000 / 0.0000 |
| Time s, median / p95 | 1810.4 / 1833.1 | 328.4 / 492.5 |
| LLM steps, median / p95 | 15 / 17 | 8 / 10 |
| Tokens, median / p95 | 34471 / 42064 | 19732 / 29347 |
| Infrastructure errors (not counted) | 0 | 3 |

## Per task

| Task | Split | planner_reviewer | single |
| --- | --- | --- | --- |
| datespan-saturday-weekend | dev | ✗ | ✓ ✓ ✓ |
| ledger-add-merges-quantity | dev | ✓ | ✓ I ✓ |
| ledger-discount-percent | dev | ✓ | ✓ ✓ ✓ |
| minicache-get-refreshes | dev | ✗ | ✓ I I |
| textkit-truncate-width | dev | ✗ | ✓ ✓ ✓ |

✓ resolved, ✗ not resolved, I infrastructure error (excluded).

## Infrastructure errors

- ledger-add-merges-quantity run 2 (single): Stopped: gemini:gemma-4-31b-it: HTTP 503: [{
  "error": {
    "code": 503,
    "message": "This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again la
- minicache-get-refreshes run 2 (single): Stopped: gemini:gemma-4-31b-it: HTTP 429: [{
  "error": {
    "code": 429,
    "message": "You exceeded your current quota, please check your plan and billing details. For more information on this err
- minicache-get-refreshes run 3 (single): Stopped: gemini:gemma-4-31b-it: HTTP 429: [{
  "error": {
    "code": 429,
    "message": "You exceeded your current quota, please check your plan and billing details. For more information on this err
