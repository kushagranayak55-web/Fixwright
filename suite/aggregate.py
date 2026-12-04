"""Average several runs of the same suite (one folder per run).

    python -m suite.aggregate suite_results_hard suite_results_hard_run2 suite_results_hard_run3

Prints a markdown summary and also saves it to suite_summary.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

CONFIG_ORDER = ["baseline", "ablation1", "ablation2", "full", "full_ctx"]
LABELS = {"baseline": "baseline (LLM + grep)", "ablation1": "+ BM25/AST localizer",
          "ablation2": "+ referenced-code context", "full": "+ Docker test loop",
          "full_ctx": "+ test loop + context expansion"}


def load(dirs: list[Path]) -> dict[str, list[dict[str, dict]]]:
    """config -> list over runs (folders) of {case: record}."""
    per_config: dict[str, list[dict[str, dict]]] = {}
    for d in dirs:
        by_cfg: dict[str, dict[str, dict]] = {}
        for f in sorted((d / "runs").glob("*.json")):
            rec = json.loads(f.read_text(encoding="utf-8"))
            by_cfg.setdefault(rec["config"], {})[rec["case"]] = rec
        for cfg, cases in by_cfg.items():
            per_config.setdefault(cfg, []).append(cases)
    return per_config


def summarize(dirs: list[Path], price_in: float, price_out: float) -> str:
    data = load(dirs)
    configs = [c for c in CONFIG_ORDER if c in data] + [c for c in data if c not in CONFIG_ORDER]
    all_cases = sorted({case for runs in data.values() for run in runs for case in run})

    lines = ["# Suite summary (averaged over runs)", "",
             "| Config | Runs | Resolved per run | Mean pass rate | Avg tokens / case | Total cost (USD) |",
             "|---|---|---|---|---|---|"]
    for cfg in configs:
        runs = data[cfg]
        solved = [sum(1 for r in run.values() if r["score"]["resolved"]) for run in runs]
        totals = [len(run) for run in runs]
        rate = 100 * sum(solved) / max(1, sum(totals))
        recs = [r for run in runs for r in run.values()]
        tin = sum(r["metrics"].get("input_tokens", 0) for r in recs)
        tout = sum(r["metrics"].get("output_tokens", 0) for r in recs)
        avg_tok = round((tin + tout) / max(1, len(recs)))
        per_run = " / ".join(f"{s}/{t}" for s, t in zip(solved, totals))
        lines.append(f"| {LABELS.get(cfg, cfg)} | {len(runs)} | {per_run} | {rate:.1f}% | {avg_tok:,} "
                     f"| ${(tin * price_in + tout * price_out) / 1e6:.4f} |")

    lines += ["", "## Per case: how many runs resolved it", "",
              "| Case | " + " | ".join(configs) + " |", "|---|" + "---|" * len(configs)]
    for case in all_cases:
        cells = []
        for cfg in configs:
            runs = [run[case] for run in data[cfg] if case in run]
            cells.append("-" if not runs else f"{sum(1 for r in runs if r['score']['resolved'])}/{len(runs)}")
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    lines += ["", "Cells are `runs that resolved the case / runs`. A config with fewer runs than the others "
              "is less certain."]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+", help="result folders, one per run")
    ap.add_argument("--price-in", type=float, default=0.10)
    ap.add_argument("--price-out", type=float, default=0.50)
    ap.add_argument("--out", default="suite_summary.md")
    args = ap.parse_args()
    text = summarize([Path(d) for d in args.dirs], args.price_in, args.price_out)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved: {args.out}")


if __name__ == "__main__":
    main()
