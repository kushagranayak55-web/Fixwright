"""Run the agent on the 10-bug suite and score every patch with HIDDEN tests.

    python -m suite.run_suite --configs baseline ablation1 full --model claude-haiku-5-5
    python -m suite.run_suite --limit 2                  # cheap smoke test (first 2 cases)
    python -m suite.run_suite --cases 01 05 --configs full
    python -m suite.run_suite --report-only              # rebuild the table from saved runs

Results: suite_results/runs/<config>__<case>.json (resumable) + results.csv + report.md
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import os

try:  # load <project root>/.env ourselves (API key etc.), whatever agent/config.py does
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

from agent.config import PRESETS
from agent.orchestrator import Issue, Orchestrator
from suite.scoring import DEFAULT_IMAGE, _IGNORE, score_patch

SUITES = {"easy": Path(__file__).parent / "cases", "hard": Path(__file__).parent / "cases_hard"}
CASES_DIR = SUITES["easy"]
TEST_COMMAND = "pytest -x -q -rfE tests"
CONFIG_ORDER = ["baseline", "ablation1", "ablation2", "full", "full_ctx"]
LABELS = {"baseline": "baseline (LLM + grep)", "ablation1": "+ BM25/AST localizer",
          "ablation2": "+ referenced-code context", "full": "+ Docker test loop",
          "full_ctx": "+ test loop + context expansion"}


def list_cases(prefixes: list[str] | None, limit: int | None) -> list[Path]:
    cases = sorted(p for p in CASES_DIR.iterdir() if p.is_dir())
    if prefixes:
        cases = [c for c in cases if any(c.name.startswith(p) for p in prefixes)]
    return cases[:limit] if limit else cases


async def solve_case(cfg, case: Path, timeout: int, test_command: str = TEST_COMMAND) -> dict:
    """Run the agent on one case. Never raises: failures are recorded."""
    lines = (case / "issue.txt").read_text(encoding="utf-8").strip().splitlines()
    issue = Issue(title=lines[0].strip(), body="\n".join(lines[1:]).strip())
    with tempfile.TemporaryDirectory(prefix="suite_agent_", ignore_cleanup_errors=True) as tmp:
        agent_repo = Path(tmp) / "repo"   # the agent only ever sees this copy (no hidden tests)
        shutil.copytree(case / "repo", agent_repo, ignore=_IGNORE)
        try:
            async with Orchestrator(cfg) as agent:
                res = await asyncio.wait_for(agent.solve(issue, agent_repo, test_command), timeout)
            return res.to_dict()
        except asyncio.TimeoutError:
            return {"status": "failed", "error": f"timeout after {timeout}s", "patch": None, "metrics": {}}
        except Exception as exc:  # noqa: BLE001
            return {"status": "failed", "error": f"{type(exc).__name__}: {exc}", "patch": None, "metrics": {}}


def run_path(out: Path, config: str, case: Path) -> Path:
    return out / "runs" / f"{config}__{case.name}.json"


def build_report(out: Path, price_in: float, price_out: float, model: str | None) -> str:
    rows: dict[str, dict[str, dict]] = {}
    for f in sorted((out / "runs").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        rows.setdefault(d["config"], {})[d["case"]] = d
    cases = sorted({c for r in rows.values() for c in r})
    configs = [c for c in CONFIG_ORDER if c in rows]

    summary = []
    for cfg in configs:
        runs = list(rows[cfg].values())
        n = len(runs)
        solved = sum(1 for r in runs if r["score"]["resolved"])
        tin = sum(r["metrics"].get("input_tokens", 0) for r in runs)
        tout = sum(r["metrics"].get("output_tokens", 0) for r in runs)
        secs = sum(r["metrics"].get("total_seconds", 0.0) for r in runs)
        lenient = sum(1 for r in runs if r["score"].get("applied_with") not in (None, "strict"))
        summary.append({
            "config": cfg, "solved": solved, "total": n, "lenient_apply": lenient, "pass_rate": round(100 * solved / n, 1) if n else 0.0,
            "avg_tokens": round((tin + tout) / n) if n else 0, "avg_seconds": round(secs / n, 1) if n else 0.0,
            "cost_usd": round((tin * price_in + tout * price_out) / 1e6, 4),
        })

    with (out / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary[0]) if summary else ["config"])
        w.writeheader()
        w.writerows(summary)

    md = [f"# Bug-fix suite results ({out.name})", ""]
    if model:
        md.append(f"Model: `{model}`. Cases: {len(cases)}. Scored with hidden tests the agent never sees "
                  "(tests directory restored before scoring, so editing tests cannot cheat).")
        md.append("")
    md += ["| Config | Resolved | Pass rate | Avg tokens | Avg seconds | Est. cost (USD) | Patches needing lenient apply |",
           "|---|---|---|---|---|---|---|"]
    for s in summary:
        md.append(f"| {LABELS.get(s['config'], s['config'])} | {s['solved']}/{s['total']} | {s['pass_rate']}% "
                  f"| {s['avg_tokens']:,} | {s['avg_seconds']} | ${s['cost_usd']} | {s['lenient_apply']} |")
    md += ["", "## Per case", "", "| Case | " + " | ".join(configs) + " |", "|---|" + "---|" * len(configs)]
    for c in cases:
        cells = []
        for cfg in configs:
            r = rows[cfg].get(c)
            cells.append("-" if r is None else ("PASS" if r["score"]["resolved"] else f"FAIL ({r['score']['reason']})"))
        md.append(f"| {c} | " + " | ".join(cells) + " |")
    text = "\n".join(md) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    return text


def show_failures(out: Path, configs: list[str]) -> None:
    """Print, for every run that did not resolve the case, what went wrong."""
    for f in sorted((out / "runs").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["config"] not in configs or d["score"]["resolved"]:
            continue
        print("=" * 78)
        print(f"{d['config']} / {d['case']}   status={d['status']}  attempts={d['attempts']}  "
              f"reason={d['score']['reason']}")
        if d.get("error"):
            print(f"  agent error: {d['error']}")
        out_tail = (d["score"].get("output") or "").strip()
        if out_tail:
            print("  last lines of the scoring output (hidden + visible tests):")
            for line in out_tail[-900:].splitlines():
                print("    " + line)


def rescore_saved(args) -> None:
    """Re-score the patches already saved in <out>/runs (no API calls, costs nothing)."""
    out = Path(args.out)
    for f in sorted((out / "runs").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["config"] not in args.configs:
            continue
        case = CASES_DIR / d["case"]
        old = d["score"]["resolved"]
        d["score"] = score_patch(case, d.get("patch"), args.score_in, args.image)
        f.write_text(json.dumps(d, indent=2), encoding="utf-8")
        mark = "" if old == d["score"]["resolved"] else "   <-- changed"
        print(f"{d['config']:<9} {d['case']:<18} {'RESOLVED' if old else 'not resolved':<12} -> "
              f"{'RESOLVED' if d['score']['resolved'] else 'not resolved':<12} "
              f"(applied with: {d['score'].get('applied_with')}){mark}")


async def main_async(args) -> None:
    out = Path(args.out)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    cases = list_cases(args.cases, args.limit)
    jobs = [(c, k) for c in args.configs for k in cases]
    for i, (config, case) in enumerate(jobs, 1):
        path = run_path(out, config, case)
        if path.exists() and not args.force:
            print(f"[{i}/{len(jobs)}] {config:<9} {case.name:<18} (already done, skipping)")
            continue
        cfg = replace(PRESETS[config], pr_mode="off")
        if args.model:
            cfg = replace(cfg, model=args.model)
        if args.attempts:
            cfg = replace(cfg, max_attempts=args.attempts)
        t0 = time.time()
        res = await solve_case(cfg, case, args.timeout, args.test_command)
        score = score_patch(case, res.get("patch"), args.score_in, args.image)
        record = {"config": config, "case": case.name, "model": cfg.model, "status": res.get("status"),
                  "error": res.get("error"), "attempts": res.get("attempts", 0), "patch": res.get("patch"),
                  "locations": res.get("locations", []), "metrics": res.get("metrics", {}), "score": score,
                  "trace_path": res.get("trace_path")}
        infra_error = res.get("status") == "failed" and not record["metrics"].get("llm_calls", 0)
        if not infra_error:
            path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        tok = record["metrics"].get("total_tokens", 0)
        print(f"[{i}/{len(jobs)}] {config:<9} {case.name:<18} "
              f"{'RESOLVED' if score['resolved'] else 'not resolved':<12} "
              f"({time.time() - t0:.0f}s, {tok:,} tokens) - {score['reason']}", flush=True)
        if infra_error:
            print(f"    ! the agent never reached the model ({res.get('error')}). "
                  "Not saved, so it will be retried on the next run.", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--configs", nargs="+", choices=CONFIG_ORDER, default=CONFIG_ORDER)
    ap.add_argument("--cases", nargs="*", help="case-name prefixes, e.g. 01 05")
    ap.add_argument("--limit", type=int, help="only the first N cases")
    ap.add_argument("--model", help="e.g. claude-haiku-5-5 (default: AGENT_MODEL / config default)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds per (config, case)")
    ap.add_argument("--score-in", choices=["docker", "host"], default="docker")
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    ap.add_argument("--suite", choices=list(SUITES), default="easy", help="easy = 10 simple cases, hard = 8 multi-file cases")
    ap.add_argument("--out", default=None, help="default: suite_results (easy) or suite_results_hard (hard)")
    ap.add_argument("--force", action="store_true", help="re-run finished cases")
    ap.add_argument("--test-command", default=TEST_COMMAND,
                    help='command the agent (full config) uses to verify; e.g. drop -x to show ALL failing tests')
    ap.add_argument("--attempts", type=int, default=0, help="override max patch attempts of the full config (default 3)")
    ap.add_argument("--show-failures", action="store_true", help="after the report, print why each run failed")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--rescore", action="store_true",
                    help="re-score saved patches with the current scoring rules (no API calls)")
    ap.add_argument("--price-in", type=float, default=0.10, help="USD per 1M input tokens (Haiku 5.5)")
    ap.add_argument("--price-out", type=float, default=0.50, help="USD per 1M output tokens (Haiku 5.5)")
    args = ap.parse_args()
    global CASES_DIR
    CASES_DIR = SUITES[args.suite]
    if args.out is None:
        args.out = "suite_results" if args.suite == "easy" else "suite_results_hard"

    logging.basicConfig(level=logging.WARNING)
    for noisy in ("httpx", "httpcore", "anthropic", "mcp", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    if args.rescore:
        rescore_saved(args)
    elif not args.report_only:
        if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
            print("ERROR: ANTHROPIC_API_KEY is empty or missing.\n"
                  "Open the .env file in the project root and write your key right after the =, e.g.\n"
                  "    ANTHROPIC_API_KEY=sk-ant-...\n"
                  "(no spaces, no quotes), save the file, then run this command again.\n"
                  "If the key is already there, an old empty ANTHROPIC_API_KEY may be set in this terminal: "
                  "close the terminal tab and open a new one.")
            sys.exit(1)
        asyncio.run(main_async(args))
    out = Path(args.out)
    if not (out / "runs").exists() or not any((out / "runs").glob("*.json")):
        print("No saved runs yet.")
        return
    print("\n" + build_report(out, args.price_in, args.price_out, args.model))
    print(f"Saved: {out / 'report.md'} and {out / 'results.csv'}")
    if args.show_failures:
        print()
        show_failures(out, args.configs)


if __name__ == "__main__":
    main()
