"""Scores a patch against the HIDDEN tests of one suite case.

The agent only ever sees `repo/` (code + visible tests). To decide whether a patch
really fixes the bug we:
  1. copy the original repo,
  2. apply the agent's patch,
  3. put the ORIGINAL tests back (so editing tests cannot cheat) + add hidden tests,
  4. run pytest (in a network-less Docker container by default).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_IMAGE = os.environ.get("SANDBOX_IMAGE", "swe-agent-sandbox:latest")
_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc")


def _run_host(work: Path, timeout: int) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=work, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    return proc.returncode, proc.stdout + proc.stderr


def _run_docker(work: Path, timeout: int, image: str) -> tuple[int, str]:
    import docker  # imported lazily

    client = docker.from_env()
    user = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else None
    container = client.containers.run(
        image,
        command=["bash", "-c", f"timeout -s KILL {timeout} pytest -q -p no:cacheprovider"],
        detach=True, network_mode="none",
        volumes={str(work): {"bind": "/workspace", "mode": "rw"}},
        working_dir="/workspace", user=user,
        mem_limit="2g", memswap_limit="2g", pids_limit=256,
        cap_drop=["ALL"], security_opt=["no-new-privileges"],
        tmpfs={"/tmp": "size=256m,mode=1777"},
        environment={"HOME": "/tmp", "PYTHONPATH": "/workspace:/workspace/src",
                     "PYTHONDONTWRITEBYTECODE": "1"},
    )
    try:
        status = container.wait(timeout=timeout + 30)
        logs = container.logs().decode("utf-8", "replace")
        return int(status.get("StatusCode", 1)), logs
    finally:
        try:
            container.remove(force=True)
        except Exception:  # noqa: BLE001
            pass


def score_patch(case_dir: Path, patch: str | None, backend: str = "docker",
                image: str = DEFAULT_IMAGE, timeout: int = 120) -> dict:
    """Return {"resolved": bool, "reason": str, "applied_with": str|None, "output": str}."""
    case_dir = Path(case_dir)
    if not patch or not patch.strip():
        return {"resolved": False, "reason": "no patch produced", "applied_with": None, "output": ""}

    with tempfile.TemporaryDirectory(prefix="suite_score_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        work = tmp_path / "repo"
        shutil.copytree(case_dir / "repo", work, ignore=_IGNORE)

        patch_file = tmp_path / "agent.diff"
        patch_file.write_text(patch if patch.endswith("\n") else patch + "\n",
                              encoding="utf-8", newline="\n")
        # Same strategy as servers/sandbox_server.py (which the `full` config uses), so every
        # config is judged identically: LLM diffs often miscount hunks or have no trailing context.
        strategies = [
            ("strict", ["-p1", "--ignore-whitespace"]),
            ("recount", ["-p1", "--recount", "--ignore-whitespace"]),
            ("recount+unidiff-zero", ["-p1", "--recount", "--ignore-whitespace", "--unidiff-zero"]),
            ("no-prefix", ["-p0", "--recount", "--ignore-whitespace", "--unidiff-zero"]),
        ]
        applied_with, last_err = None, ""
        for label, flags in strategies:
            proc = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", *flags, str(patch_file)],
                cwd=work, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
            )
            if proc.returncode == 0:
                applied_with = label
                break
            last_err = proc.stderr.strip()
        if applied_with is None:
            return {"resolved": False, "reason": "patch does not apply",
                    "applied_with": None, "output": last_err[-1500:]}

        # restore original tests (no cheating by editing them) and add the hidden ones
        shutil.rmtree(work / "tests", ignore_errors=True)
        shutil.copytree(case_dir / "repo" / "tests", work / "tests", ignore=_IGNORE)
        shutil.copy(case_dir / "hidden" / "test_hidden.py", work / "tests" / "test_hidden.py")

        try:
            code, output = (_run_docker(work, timeout, image) if backend == "docker"
                            else _run_host(work, timeout))
        except subprocess.TimeoutExpired:
            return {"resolved": False, "reason": "tests timed out", "output": ""}
        except Exception as exc:  # noqa: BLE001
            return {"resolved": False, "reason": f"scoring error: {type(exc).__name__}: {exc}", "output": ""}

        return {"resolved": code == 0,
                "reason": "all visible + hidden tests pass" if code == 0 else "tests still failing",
                "applied_with": applied_with,
                "output": output[-1500:]}
