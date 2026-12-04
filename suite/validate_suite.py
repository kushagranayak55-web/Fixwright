"""Sanity-check the suite itself (costs nothing, no API calls).

For every case it checks that
  * the ORIGINAL buggy code FAILS the visible tests and the hidden tests,
  * the reference patch makes everything PASS.

    python -m suite.validate_suite                  # scores in Docker (default)
    python -m suite.validate_suite --score-in host  # needs `pip install pytest`
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from suite.scoring import DEFAULT_IMAGE, _IGNORE, _run_docker, _run_host, score_patch

SUITES = {"easy": Path(__file__).parent / "cases", "hard": Path(__file__).parent / "cases_hard"}
CASES_DIR = SUITES["easy"]


def _run_original(case: Path, backend: str, image: str, which: str) -> int:
    """Run the visible or hidden tests on the UNPATCHED code; return pytest exit code."""
    with tempfile.TemporaryDirectory(prefix="suite_val_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(case / "repo", work, ignore=_IGNORE)
        if which == "hidden":
            shutil.rmtree(work / "tests")
            (work / "tests").mkdir()
            shutil.copy(case / "hidden" / "test_hidden.py", work / "tests" / "test_hidden.py")
        code, _ = _run_docker(work, 120, image) if backend == "docker" else _run_host(work, 120)
        return code


def _visible_after_patch(case: Path, patch: str, backend: str, image: str) -> bool:
    """Do the VISIBLE tests pass after applying `patch`? (False = a retry loop would get feedback.)"""
    with tempfile.TemporaryDirectory(prefix="suite_vis_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(case / "repo", work, ignore=_IGNORE)
        pf = Path(tmp) / "p.diff"
        pf.write_text(patch, encoding="utf-8", newline="\n")
        subprocess.run(["git", "apply", "--recount", "--ignore-whitespace", "-p1", str(pf)], cwd=work,
                       check=True, capture_output=True, stdin=subprocess.DEVNULL)
        code, _ = _run_docker(work, 120, image) if backend == "docker" else _run_host(work, 120)
        return code == 0


def main() -> int:
    global CASES_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", choices=list(SUITES), default="easy")
    ap.add_argument("--score-in", choices=["docker", "host"], default="docker")
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    args = ap.parse_args()
    CASES_DIR = SUITES[args.suite]

    bad = 0
    cases = sorted(p for p in CASES_DIR.iterdir() if p.is_dir())
    for case in cases:
        visible_fails = _run_original(case, args.score_in, args.image, "visible") != 0
        hidden_fails = _run_original(case, args.score_in, args.image, "hidden") != 0
        ref = (case / "reference.patch").read_text(encoding="utf-8")
        res = score_patch(case, ref, args.score_in, args.image)
        empty = score_patch(case, "", args.score_in, args.image)
        naive_note = ""
        naive_ok = True
        if (case / "naive.patch").exists():
            naive = (case / "naive.patch").read_text(encoding="utf-8")
            naive_res = score_patch(case, naive, args.score_in, args.image)
            vis_ok = _visible_after_patch(case, naive, args.score_in, args.image)
            naive_ok = not naive_res["resolved"]
            naive_note = (f" | obvious partial fix resolves={naive_res['resolved']} "
                          f"(visible tests give feedback={not vis_ok})")
        ok = visible_fails and hidden_fails and res["resolved"] and not empty["resolved"] and naive_ok
        bad += 0 if ok else 1
        print(f"{'OK  ' if ok else 'FAIL'} {case.name:<24} buggy fails visible={visible_fails} "
              f"hidden={hidden_fails} | reference resolves={res['resolved']}{naive_note}")
        if not ok and res["output"]:
            print(res["output"])
    print(f"\n{len(cases) - bad}/{len(cases)} cases are valid")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
