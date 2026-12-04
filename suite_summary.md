# Suite summary (averaged over runs)

| Config | Runs | Resolved per run | Mean pass rate | Avg tokens / case | Total cost (USD) |
|---|---|---|---|---|---|
| baseline (LLM + grep) | 3 | 2/8 / 3/8 / 2/8 | 29.2% | 9,363 | $0.0370 |
| + BM25/AST localizer | 3 | 4/8 / 4/8 / 4/8 | 50.0% | 14,038 | $0.0512 |
| + referenced-code context | 3 | 6/8 / 5/8 / 6/8 | 70.8% | 13,929 | $0.0502 |
| + Docker test loop | 3 | 5/8 / 5/8 / 5/8 | 62.5% | 15,974 | $0.0664 |
| + test loop + context expansion | 3 | 6/8 / 4/8 / 6/8 | 66.7% | 14,130 | $0.0541 |

## Per case: how many runs resolved it

| Case | baseline | ablation1 | ablation2 | full | full_ctx |
|---|---|---|---|---|---|
| h01_cents_rounding | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| h02_ranking_twin | 1/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| h03_stale_email_cache | 0/3 | 0/3 | 2/3 | 3/3 | 3/3 |
| h04_retry_state | 3/3 | 3/3 | 3/3 | 3/3 | 1/3 |
| h05_csv_quotes | 1/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| h06_scheduler_boundary | 1/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| h07_cycle_detection | 1/3 | 0/3 | 3/3 | 0/3 | 3/3 |
| h08_acl_two_bugs | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 |

Cells are `runs that resolved the case / runs`. A config with fewer runs than the others is less certain.
