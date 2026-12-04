# Bug-fix suite results (suite_results_hard)

Model: `claude-haiku-5-5`. Cases: 8. Scored with hidden tests the agent never sees (tests directory restored before scoring, so editing tests cannot cheat).

| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |
|---|---|---|---|---|---|---|
| baseline (LLM + grep) | 2/8 | 25.0% | 9,109 | 9.2 | $0.0118 | 0 |
| + BM25/AST localizer | 4/8 | 50.0% | 12,910 | 10.3 | $0.0159 | 2 |
| + referenced-code context | 6/8 | 75.0% | 13,699 | 11.0 | $0.0166 | 0 |
| + Docker test loop | 5/8 | 62.5% | 15,510 | 17.8 | $0.0214 | 0 |
| + test loop + context expansion | 6/8 | 75.0% | 14,196 | 17.0 | $0.0193 | 0 |

## Per case

| Case | baseline | ablation1 | ablation2 | full | full_ctx |
|---|---|---|---|---|---|
| h01_cents_rounding | FAIL (no patch produced) | FAIL (tests still failing) | FAIL (no patch produced) | FAIL (tests still failing) | FAIL (patch does not apply) |
| h02_ranking_twin | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h03_stale_email_cache | FAIL (tests still failing) | FAIL (tests still failing) | PASS | PASS | PASS |
| h04_retry_state | PASS | PASS | PASS | PASS | PASS |
| h05_csv_quotes | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h06_scheduler_boundary | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h07_cycle_detection | PASS | FAIL (tests still failing) | PASS | FAIL (tests still failing) | PASS |
| h08_acl_two_bugs | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (patch does not apply) |
