# Bug-fix suite results (suite_results_hard_run2)

Model: `claude-haiku-5-5`. Cases: 8. Scored with hidden tests the agent never sees (tests directory restored before scoring, so editing tests cannot cheat).

| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |
|---|---|---|---|---|---|---|
| baseline (LLM + grep) | 3/8 | 37.5% | 10,180 | 10.6 | $0.0137 | 0 |
| + BM25/AST localizer | 4/8 | 50.0% | 11,832 | 9.5 | $0.0147 | 2 |
| + referenced-code context | 5/8 | 62.5% | 14,859 | 11.1 | $0.0175 | 2 |
| + Docker test loop | 5/8 | 62.5% | 16,962 | 18.8 | $0.0234 | 1 |
| + test loop + context expansion | 4/8 | 50.0% | 14,500 | 11.7 | $0.017 | 0 |

## Per case

| Case | baseline | ablation1 | ablation2 | full | full_ctx |
|---|---|---|---|---|---|
| h01_cents_rounding | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (no patch produced) |
| h02_ranking_twin | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h03_stale_email_cache | FAIL (no patch produced) | FAIL (tests still failing) | FAIL (no patch produced) | PASS | PASS |
| h04_retry_state | PASS | PASS | PASS | PASS | FAIL (no patch produced) |
| h05_csv_quotes | PASS | PASS | PASS | PASS | FAIL (no patch produced) |
| h06_scheduler_boundary | PASS | PASS | PASS | PASS | PASS |
| h07_cycle_detection | FAIL (tests still failing) | FAIL (tests still failing) | PASS | FAIL (tests still failing) | PASS |
| h08_acl_two_bugs | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (no patch produced) |
