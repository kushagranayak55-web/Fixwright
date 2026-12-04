# Bug-fix suite results

| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |
|---|---|---|---|---|---|---|
| baseline (LLM + grep) | 8/10 | 80.0% | 7,194 | 7.6 | $0.0111 | 5 |
| + BM25/AST localizer | 10/10 | 100.0% | 10,129 | 8.4 | $0.0147 | 4 |
| + Docker test loop | 10/10 | 100.0% | 10,502 | 11.5 | $0.016 | 0 |

## Per case

| Case | baseline | ablation1 | full |
|---|---|---|---|
| 01_pagination | PASS | PASS | PASS |
| 02_slugify | PASS | PASS | PASS |
| 03_cart_coupon | FAIL (no patch produced) | PASS | PASS |
| 04_business_days | PASS | PASS | PASS |
| 05_lru_cache | PASS | PASS | PASS |
| 06_word_count | PASS | PASS | PASS |
| 07_inventory | PASS | PASS | PASS |
| 08_deep_merge | PASS | PASS | PASS |
| 09_brackets | FAIL (no patch produced) | PASS | PASS |
| 10_backoff | PASS | PASS | PASS |
