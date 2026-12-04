# Bug-fix suite results (suite_results_hard_run3)

Model: `claude-haiku-5-5`. Cases: 8. Scored with hidden tests the agent never sees (tests directory restored before scoring, so editing tests cannot cheat).

| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |
|---|---|---|---|---|---|---|
| baseline (LLM + grep) | 2/8 | 25.0% | 8,799 | 8.9 | $0.0115 | 0 |
| + BM25/AST localizer | 4/8 | 50.0% | 17,373 | 12.2 | $0.0206 | 0 |
| + referenced-code context | 6/8 | 75.0% | 13,230 | 10.5 | $0.0161 | 0 |
| + Docker test loop | 5/8 | 62.5% | 15,452 | 18.3 | $0.0217 | 0 |
| + test loop + context expansion | 6/8 | 75.0% | 13,693 | 14.9 | $0.0178 | 0 |

## Per case

| Case | baseline | ablation1 | ablation2 | full | full_ctx |
|---|---|---|---|---|---|
| h01_cents_rounding | FAIL (no patch produced) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (patch does not apply) |
| h02_ranking_twin | PASS | PASS | PASS | PASS | PASS |
| h03_stale_email_cache | FAIL (no patch produced) | FAIL (tests still failing) | PASS | PASS | PASS |
| h04_retry_state | PASS | PASS | PASS | PASS | FAIL (no patch produced) |
| h05_csv_quotes | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h06_scheduler_boundary | FAIL (no patch produced) | PASS | PASS | PASS | PASS |
| h07_cycle_detection | FAIL (tests still failing) | FAIL (tests still failing) | PASS | FAIL (tests still failing) | PASS |
| h08_acl_two_bugs | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | FAIL (tests still failing) | PASS |
