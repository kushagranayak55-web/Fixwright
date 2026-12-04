# Bug-fix suite results (suite_results_hard_nox)

Model: `claude-haiku-5-5`. Cases: 8. Scored with hidden tests the agent never sees (tests directory restored before scoring, so editing tests cannot cheat).

| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |
|---|---|---|---|---|---|---|
| + Docker test loop | 5/8 | 62.5% | 14,035 | 15.9 | $0.019 | 0 |

## Per case

| Case | full |
|---|---|
| h01_cents_rounding | FAIL (tests still failing) |
| h02_ranking_twin | PASS |
| h03_stale_email_cache | PASS |
| h04_retry_state | PASS |
| h05_csv_quotes | PASS |
| h06_scheduler_boundary | PASS |
| h07_cycle_detection | FAIL (tests still failing) |
| h08_acl_two_bugs | FAIL (tests still failing) |
