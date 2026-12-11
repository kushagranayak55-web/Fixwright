# Fixwright: an autonomous bug-fixing agent built on MCP

An agent that reads a GitHub issue, finds the faulty code, writes a patch with Claude, verifies it in a network-isolated Docker sandbox, and (optionally) opens a pull request. Built as three separate [MCP](https://modelcontextprotocol.io) servers driven by a small state machine, with an evaluation harness that measures what each component actually contributes.

**Headline result** (8 multi-file bugs, scored with hidden tests, mean of 3 runs, Claude Haiku 5.5):
adding an AST-based localizer took the resolve rate from **29% to 50%**, and showing the patch writer the code that the located code references took it to **71%**. All 120 evaluation runs cost about **$0.26** in total.

**Real pull request:** Fixwright opened [this pull request](https://github.com/kushagranayak55-web/Fixwright-demo/pull/2) on a demo repository I own, going from a GitHub issue to a verified patch with a written description.

**Demo:** [50-second explainer video and recorded run](https://kushagranayak55-web.github.io/Fixwright/#video).

```mermaid
flowchart LR
  I[GitHub issue] --> L["Localize<br/>BM25 + AST call graph"]
  L --> C["Build context<br/>located code + referenced symbols"]
  C --> P["Write patch<br/>(Claude)"]
  P --> T["Test in Docker sandbox<br/>no network"]
  T -- "fail: send output + referenced code" --> P
  T -- pass --> R["Open PR (dry-run by default)"]
```

## Architecture

| MCP server | Role | Main tools |
|---|---|---|
| `servers/localizer_server.py` | Indexes a Python repo; BM25 search over functions/classes plus an AST call graph | `index_repository`, `search_codebase`, `get_call_graph`, `read_file_lines`, `describe_symbols` |
| `servers/sandbox_server.py` | Applies patches and runs tests in Docker: `network_mode=none`, all capabilities dropped, `no-new-privileges`, memory/PID limits | `setup_sandbox`, `apply_patch`, `run_tests`, `reset_repo`, `get_current_diff` |
| `servers/github_server.py` | Reads issues; creates branch, commit and PR. **Dry-run by default** | `fetch_issue`, `create_pull_request` |

`agent/orchestrator.py` is the MCP client and state machine (index, localize, build context, patch loop, PR). Every run writes a trace (`traces/*.jsonl`) with per-phase latency and token counts.

Agent configurations (used as ablations):

| Config | What is switched on |
|---|---|
| `baseline` | LLM with plain grep/find tools, one-shot patch |
| `ablation1` | + BM25/AST localizer |
| `ablation2` | + source of the repo symbols the located code references |
| `full` | `ablation1` + Docker test loop (up to 3 self-correcting attempts) |
| `full_ctx` | `full` + context expansion, also on every retry (adds the code named in the failing test output) |

## Results

**Setup.** 8 hand-written bugs (`suite/cases_hard`): multi-file packages, a dead-code twin of the buggy function, an interface hidden in another file, a bug copied into three modules, and under-specified issue texts. Each case has *visible* tests (the agent's test loop can run them) and *hidden* tests that the agent never sees. A case counts as resolved only if the patch applies and all visible + hidden tests pass; the original `tests/` folder is restored before scoring so a patch cannot cheat by editing tests. Model: `claude-haiku-5-5`, 3 independent runs per configuration.

| Config | Resolved per run | Mean resolve rate | Avg tokens / case | Cost (3 runs, 8 cases) |
|---|---|---|---|---|
| baseline (LLM + grep) | 2/8, 3/8, 2/8 | **29.2%** | 9,363 | $0.037 |
| + BM25/AST localizer | 4/8, 4/8, 4/8 | **50.0%** | 14,038 | $0.051 |
| + referenced-code context | 6/8, 5/8, 6/8 | **70.8%** | 13,929 | $0.050 |
| + Docker test loop | 5/8, 5/8, 5/8 | 62.5% | 15,974 | $0.066 |
| + test loop + context expansion | 6/8, 4/8, 6/8 | 66.7% | 14,130 | $0.054 |

Per case (runs that resolved it, out of 3):

| Case | baseline | +localizer | +context | +test loop | +loop & context |
|---|---|---|---|---|---|
| h01 cents rounding (same bug in 3 modules) | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| h02 ranking (dead-code twin) | 1/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| h03 stale email cache | 0/3 | 0/3 | 2/3 | 3/3 | 3/3 |
| h04 retry decorator state | 3/3 | 3/3 | 3/3 | 3/3 | 1/3 |
| h05 CSV quotes | 1/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| h06 scheduler boundary | 1/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| h07 cycle detection | 1/3 | 0/3 | 3/3 | 0/3 | 3/3 |
| h08 ACL, two bugs in two files | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 |

**What the data supports**

1. **The AST localizer helps (29% to 50%).** Most baseline failures are `localization_failed: no usable locations found`: grep-based search never reached the bug.
2. **Context matters more than anything else I tried (50% to 71%).** The patch writer originally saw only the located line ranges. In h07 it never saw `CycleError`'s constructor and passed a string, so `error.nodes` became a list of characters. In h03 it invented a `get_by_id` method that does not exist. Showing the source of the symbols the located code references fixed both, consistently (h07: 0/3 to 3/3).
3. **The Docker test loop did not add measurable accuracy on top of context.** The three right-hand configurations (62.5%, 66.7%, 70.8%) are within run-to-run noise at this sample size. The loop fixed h03 when context was missing (0/3 to 3/3), but the context feature makes the same fix without the extra latency.

**What it does not show.** The suite is small (8 cases, written by me), uses one model, and covers Python only. The differences among the three best configurations should not be read as a ranking. The two hardest cases (h01, h08) stay mostly unsolved. I have not run SWE-bench; `eval/benchmark.py` contains a SWE-bench Lite harness, but none of the numbers above come from it. A real pull request has been opened once, on a demo repository I own ([PR #2](https://github.com/kushagranayak55-web/Fixwright-demo/pull/2)); I have not tried third-party repositories.

**An easier suite.** My first suite (`suite/cases`, 10 simple one-file bugs, results in `suite_results/`) was too easy to separate the configurations: with one run each, baseline resolved 8/10 and both the localizer and the test-loop configurations resolved 10/10. That is why I wrote the harder suite above.

## Engineering notes (things that went wrong, and what I learned)

- **Evaluation bias.** My first scorer used a strict `git apply`. LLM diffs often omit trailing context, which `git apply` rejects, so correct fixes from the non-sandboxed configs were scored as failures (9 of 20 raw patches needed lenient application). The sandbox already had fallbacks, so the loop looked artificially strong (my first table read 30% / 60% / 100%). I now score every configuration with the same four apply strategies, and the report counts how many patches needed leniency.
- **Windows deadlock.** `setup_sandbox` hung only when called through the MCP server. The server's `git` child process inherited the stdio pipe used for the MCP protocol. Passing `stdin=DEVNULL` fixed it.
- **Context starvation.** Reading the failed runs showed the patch writer never saw the second file it needed. That motivated `describe_symbols` and the context-expansion feature, and the ablation above measures its effect.
- **Localization is a single point of failure.** Sometimes the LLM localization loop returns no locations and the whole run fails (one of the `full_ctx` runs lost 4 cases this way). A retry or a fallback search would fix this.

## Quick start

Requires Python 3.10+, Docker Desktop (only for the test loop), and an Anthropic API key. Developed on Windows 11.

```bash
git clone https://github.com/kushagranayak55-web/Fixwright
cd Fixwright
python -m venv .venv
.venv\Scripts\activate            # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # then put your key in .env  (Linux/macOS: cp)
docker compose build              # builds the sandbox image
```

Try it on the bundled toy repo:

```bash
# No Docker needed (BM25 + AST localizer, one-shot patch)
python -m agent.orchestrator --config ablation1 --repo-path examples/toy_repo --issue-file examples/toy_repo/issue.txt --model claude-haiku-5-5

# Full pipeline with the Docker test loop
python -m agent.orchestrator --config full --repo-path examples/toy_repo --issue-file examples/toy_repo/issue.txt --test-command "pytest -x -q -rfE tests" --model claude-haiku-5-5
```

For a real issue use `--repo-name owner/repo --issue 123`. `--pr-mode` defaults to `dry_run` (commits locally, pushes nothing); use `real` only on a repository you own. The sandbox has no network, so the sandbox image must contain the target repo's dependencies.

## Reproduce the evaluation

```bash
python -m suite.validate_suite --suite hard        # checks the suite itself, no API calls
python -m suite.run_suite --suite hard --model claude-haiku-5-5 --out suite_results_hard
python -m suite.run_suite --suite hard --model claude-haiku-5-5 --out suite_results_hard_run2
python -m suite.run_suite --suite hard --model claude-haiku-5-5 --out suite_results_hard_run3
python -m suite.aggregate suite_results_hard suite_results_hard_run2 suite_results_hard_run3
```

`validate_suite` proves that for every case the buggy code fails the visible and hidden tests, the reference patch passes everything, and the "obvious partial fix" for the trap cases still fails. `python -m suite.run_suite --report-only --show-failures` prints why each unresolved run failed. The raw per-run results (patches, scores, metrics) are in `suite_results_hard*/runs/`.

## Safety

Patches are executed only inside a container with no network, dropped capabilities, `no-new-privileges`, and memory/CPU/PID limits. PR creation defaults to dry-run. I did not deploy this as a public service: it runs arbitrary generated code and spends API credits per request.

## Repository layout

```
agent/        orchestrator (MCP client + state machine), prompts, config presets, tracing
servers/      the three MCP servers
suite/        evaluation: cases, hidden tests, scorer, runner, validator, aggregator
suite_results*/  raw per-run results (patches, scores, metrics); suite_summary.md has the 3-run averages
eval/         SWE-bench Lite harness (not used for the reported results)
examples/     toy buggy repo
docker/       sandbox image
```

`debug_sandbox.py` and `debug_mcp_sandbox.py` are small diagnostics for the sandbox (useful if Docker or the MCP stdio path misbehaves on your machine).

## License

MIT, see `LICENSE`.
