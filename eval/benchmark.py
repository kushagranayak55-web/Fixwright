"""SWE-bench Lite harness for the 3-config ablation study.

    python -m eval.benchmark run      --limit 20 --out eval_results
    python -m eval.benchmark evaluate --out eval_results      # official swebench harness (Docker)
    python -m eval.benchmark report   --out eval_results      # table: Pass@1 / tokens / latency

`run`       runs the agent (baseline, ablation1, full) on the same instances and writes
            predictions (preds.jsonl) + one JSON per instance. Resumable: finished
            instances are skipped.
`evaluate`  scores the predictions with the OFFICIAL SWE-bench harness (needs
            `pip install swebench`, Docker, lots of disk) -> resolved instance ids.
`report`    builds the ablation table (Markdown + CSV).

Notes
    * PRs are always disabled here (pr_mode="off"): the benchmark never touches GitHub.
    * Default repos are pure-Python projects whose FAIL_TO_PASS ids are pytest ids,
      so the `full` config can use them as the sandbox test command.
      CAVEAT: that gives the `full` agent the failing tests as feedback (an "oracle
      test" setting). Report it that way in your write-up.
    * `full` needs the repo's dependencies inside the Docker image (no network in the
      sandbox). Use --image-template with prebuilt SWE-bench instance images, or the
      run will mostly fail with import errors.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import os
import random
import shlex
import shutil
import stat
import subprocess
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any

from agent.config import PRESETS
from agent.orchestrator import Issue, Orchestrator

log = logging.getLogger("benchmark")

DATASET = "princeton-nlp/SWE-bench_Lite"
CONFIG_ORDER = ["baseline", "ablation1", "full"]
DEFAULT_REPOS = [
    "psf/requests", "pallets/flask", "pytest-dev/pytest", "mwaskom/seaborn",
    "pylint-dev/pylint", "sphinx-doc/sphinx", "pydata/xarray",
]
INSTANCE_TIMEOUT = 1800  # seconds per (config, instance)


# --------------------------------------------------------------------------- #
# Dataset + repo preparation
# --------------------------------------------------------------------------- #


def load_instances(
    out: Path, limit: int, seed: int, repos: list[str] | None, ids: list[str] | None, reselect: bool
) -> list[dict[str, Any]]:
    """Load SWE-bench Lite and pick a fixed, reproducible subset (saved to instances.json)."""
    from datasets import load_dataset  # pip install datasets

    rows = [dict(r) for r in load_dataset(DATASET, split="test")]
    by_id = {r["instance_id"]: r for r in rows}
    saved = out / "instances.json"
    if saved.exists() and not reselect and not ids:
        return [by_id[i] for i in json.loads(saved.read_text())]

    if ids:
        rows = [r for r in rows if r["instance_id"] in set(ids)]
    elif repos:
        rows = [r for r in rows if r["repo"] in repos]
    rows.sort(key=lambda r: r["instance_id"])
    if limit and len(rows) > limit:
        rows = sorted(random.Random(seed).sample(rows, limit), key=lambda r: r["instance_id"])
    out.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps([r["instance_id"] for r in rows], indent=2))
    return rows


def _rm(path: Path) -> None:
    def onerror(func: Any, p: str, _exc: Any) -> None:  # Windows: .git files are read-only
        os.chmod(p, stat.S_IWRITE)
        func(p)

    if path.exists():
        shutil.rmtree(path, onerror=onerror)


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def prepare_repo(out: Path, repo: str, base_commit: str, instance_id: str) -> Path:
    """Clone once into a cache, then make a cheap per-instance checkout at base_commit."""
    cache = out / "repos" / repo.replace("/", "__")
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        log.info("cloning %s (one-time)", repo)
        _git("clone", "--quiet", f"https://github.com/{repo}.git", str(cache))
    work = out / "workdirs" / instance_id
    _rm(work)
    work.parent.mkdir(parents=True, exist_ok=True)
    _git("clone", "--quiet", "--no-checkout", str(cache), str(work))
    _git("checkout", "--quiet", "-f", base_commit, cwd=work)
    return work


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #


def _jsonish(value: Any) -> list[str]:
    return json.loads(value) if isinstance(value, str) else list(value or [])


def build_preds(out: Path, config: str) -> Path:
    """Rewrite preds.jsonl from the per-instance result files (resume-safe)."""
    cdir = out / config
    path = cdir / "preds.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for f in sorted(cdir.glob("*__*.json")):
            rec = json.loads(f.read_text())
            fh.write(json.dumps({
                "instance_id": rec["instance_id"],
                "model_name_or_path": f"swe-agent-{config}",
                "model_patch": rec.get("patch") or "",
            }) + "\n")
    return path


async def run_instance(agent: Orchestrator, config: str, row: dict[str, Any], repo_path: Path,
                       args: argparse.Namespace) -> dict[str, Any]:
    iid = row["instance_id"]
    problem = row["problem_statement"].strip()
    title = problem.splitlines()[0][:200] if problem else iid

    test_cmd: str | None = None
    image: str | None = None
    if config == "full":
        f2p = _jsonish(row.get("FAIL_TO_PASS"))
        test_cmd = f"{args.test_prefix}python -m pytest -x -q -rfE " + " ".join(shlex.quote(t) for t in f2p)
        if args.image_template:
            image = args.image_template.format(iid=iid.replace("__", "_1776_").lower())

    issue = Issue(title=title, body=problem, repo_name=row["repo"],
                  base_commit=row["base_commit"], sandbox_image=image)
    start = time.perf_counter()
    try:
        res = await asyncio.wait_for(agent.solve(issue, repo_path, test_cmd), INSTANCE_TIMEOUT)
        rec = res.to_dict()
    except asyncio.TimeoutError:
        rec = {"status": "failed", "config": config, "patch": None, "verified": False,
               "attempts": 0, "error": f"timeout after {INSTANCE_TIMEOUT}s", "metrics": {}}
    rec.update(instance_id=iid, wall_seconds=round(time.perf_counter() - start, 2))
    return rec


async def cmd_run(args: argparse.Namespace) -> None:
    out = Path(args.out)
    configs = args.configs or CONFIG_ORDER
    rows = load_instances(out, args.limit, args.seed, None if args.all_repos else (args.repos or DEFAULT_REPOS),
                          args.instance_ids, args.reselect)
    log.info("%d instances x %d configs", len(rows), len(configs))
    if "full" in configs and not args.image_template:
        log.warning("`full` without --image-template uses the generic sandbox image: repos whose "
                    "dependencies are missing will fail their tests (see eval/benchmark.py docstring).")

    async with AsyncExitStack() as stack:
        agents: dict[str, Orchestrator] = {}
        for c in configs:
            cfg = replace(PRESETS[c], pr_mode="off", trace_dir=str(out / c / "traces"))
            if args.max_attempts and c == "full":
                cfg = replace(cfg, max_attempts=args.max_attempts)
            if args.model:
                cfg = replace(cfg, model=args.model)
            (out / c).mkdir(parents=True, exist_ok=True)
            agents[c] = await stack.enter_async_context(Orchestrator(cfg))

        for n, row in enumerate(rows, 1):
            iid = row["instance_id"]
            todo = [c for c in configs if not (out / c / f"{iid}.json").exists()]
            if not todo:
                continue
            log.info("[%d/%d] %s (%s)", n, len(rows), iid, ", ".join(todo))
            try:
                repo_path = prepare_repo(out, row["repo"], row["base_commit"], iid)
            except subprocess.CalledProcessError as exc:
                log.error("repo prep failed for %s: %s", iid, exc.stderr)
                continue
            for c in todo:
                rec = await run_instance(agents[c], c, row, repo_path, args)
                (out / c / f"{iid}.json").write_text(json.dumps(rec, indent=2, default=str))
                m = rec.get("metrics", {})
                log.info("   %-9s %-15s attempts=%s tokens=%s %.0fs", c, rec["status"],
                         rec.get("attempts"), m.get("total_tokens"), rec["wall_seconds"])
            if not args.keep_workdirs:
                _rm(repo_path)

    for c in configs:
        build_preds(out, c)
    log.info("done. Next: python -m eval.benchmark evaluate --out %s", out)


# --------------------------------------------------------------------------- #
# Evaluate (official harness) + report
# --------------------------------------------------------------------------- #


def cmd_evaluate(args: argparse.Namespace) -> None:
    out = Path(args.out)
    ids = json.loads((out / "instances.json").read_text())
    for c in args.configs or CONFIG_ORDER:
        preds = build_preds(out, c)
        if not preds.read_text().strip():
            continue
        cmd = [sys.executable, "-m", "swebench.harness.run_evaluation",
               "--dataset_name", DATASET, "--predictions_path", str(preds.resolve()),
               "--max_workers", str(args.workers), "--run_id", c, "--instance_ids", *ids]
        log.info("evaluating %s ...", c)
        subprocess.run(cmd, cwd=out / c, check=False)
        report = out / c / f"swe-agent-{c}.{c}.json"
        if not report.exists():
            log.error("no harness report for %s (is `swebench` installed and Docker running?)", c)
            continue
        resolved = json.loads(report.read_text()).get("resolved_ids", [])
        (out / c / "eval_report.json").write_text(json.dumps({"resolved_ids": resolved}, indent=2))
        log.info("%s: resolved %d", c, len(resolved))


def summarise(out: Path, config: str) -> dict[str, Any] | None:
    files = sorted((out / config).glob("*__*.json"))
    if not files:
        return None
    recs = [json.loads(f.read_text()) for f in files]
    n = len(recs)

    def avg(key: str) -> float:
        vals = [r.get("metrics", {}).get(key, 0) or 0 for r in recs]
        return sum(vals) / n

    report = out / config / "eval_report.json"
    resolved = len(json.loads(report.read_text())["resolved_ids"]) if report.exists() else None
    return {
        "config": config,
        "instances": n,
        "patch_rate": sum(1 for r in recs if r.get("patch")) / n,
        "sandbox_verified": sum(1 for r in recs if r.get("verified")) / n,
        "resolved": resolved,
        "pass_at_1": (resolved / n) if resolved is not None else None,
        "avg_tokens": avg("total_tokens"),
        "avg_seconds": avg("total_seconds"),
        "avg_llm_calls": avg("llm_calls"),
        "avg_tool_calls": avg("tool_calls"),
        "avg_attempts": sum(r.get("attempts", 0) for r in recs) / n,
    }


def cmd_report(args: argparse.Namespace) -> None:
    out = Path(args.out)
    rows = [s for c in (args.configs or CONFIG_ORDER) if (s := summarise(out, c))]
    if not rows:
        print("No results found.")
        return

    def pct(x: float | None) -> str:
        return "n/a (run `evaluate`)" if x is None else f"{100 * x:.1f}%"

    lines = [
        "| Config | N | Pass@1 | Patch rate | Sandbox-verified | Avg tokens | Avg latency (s) | Avg tool calls |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['config']} | {r['instances']} | {pct(r['pass_at_1'])} | {pct(r['patch_rate'])} | "
            f"{pct(r['sandbox_verified'])} | {r['avg_tokens']:.0f} | {r['avg_seconds']:.1f} | {r['avg_tool_calls']:.1f} |"
        )
    table = "\n".join(lines)
    print(table)
    (out / "summary.md").write_text(table + "\n")
    with (out / "summary.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\nSaved {out / 'summary.md'} and {out / 'summary.csv'}")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main() -> None:
    p = argparse.ArgumentParser(description="SWE-bench Lite ablation harness")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--out", default="eval_results")
        sp.add_argument("--configs", nargs="+", choices=CONFIG_ORDER)
        sp.add_argument("-v", "--verbose", action="store_true")

    r = sub.add_parser("run", help="run the agent on SWE-bench Lite instances")
    common(r)
    r.add_argument("--limit", type=int, default=20, help="number of instances (default 20)")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--repos", nargs="+", help=f"repos to sample from (default: {len(DEFAULT_REPOS)} pure-Python repos)")
    r.add_argument("--all-repos", action="store_true", help="sample from every repo (full config will mostly fail)")
    r.add_argument("--instance-ids", nargs="+")
    r.add_argument("--reselect", action="store_true", help="ignore saved instances.json")
    r.add_argument("--image-template", help="sandbox image per instance, e.g. 'swebench/sweb.eval.x86_64.{iid}:latest'")
    r.add_argument("--test-prefix", default="", help="prepended to the pytest command, e.g. 'source /opt/miniconda3/bin/activate testbed && '")
    r.add_argument("--max-attempts", type=int)
    r.add_argument("--model")
    r.add_argument("--keep-workdirs", action="store_true")

    e = sub.add_parser("evaluate", help="score predictions with the official swebench harness")
    common(e)
    e.add_argument("--workers", type=int, default=2)

    rp = sub.add_parser("report", help="print the ablation table")
    common(rp)

    args = p.parse_args()
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(message)s")
    if args.cmd == "run":
        asyncio.run(cmd_run(args))
    elif args.cmd == "evaluate":
        cmd_evaluate(args)
    else:
        cmd_report(args)


if __name__ == "__main__":
    main()
