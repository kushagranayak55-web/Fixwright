# Bug-fix suite (10 small cases)

Each case in `cases/NN_name/`:
- `repo/`        buggy code + visible tests (the ONLY thing the agent sees)
- `issue.txt`    bug report (line 1 = title)
- `hidden/`      extra tests used only for scoring
- `reference.patch`  a known-good fix (only used by `validate_suite`)

```
python -m suite.validate_suite                       # checks the suite itself, free
python -m suite.run_suite --limit 2 --configs ablation1 --model claude-haiku-5-5   # cheap smoke test
python -m suite.run_suite --model claude-haiku-5-5   # all 3 configs x 10 cases
python -m suite.run_suite --report-only              # rebuild suite_results/report.md
```
A case is RESOLVED only if the patch applies and ALL visible + hidden tests pass
(original `tests/` is restored before scoring, so editing tests cannot cheat).
Use a new `--out` folder (or `--force`) when you change the model.
