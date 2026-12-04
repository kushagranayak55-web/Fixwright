"""Isolated execution & verification MCP server (Docker sandbox).

Tools exposed to the orchestrator:

    setup_sandbox(repo_path, base_commit)   -> prepare a private copy of the repo + container
    apply_patch(diff_content)               -> `git apply` a unified diff to the sandbox copy
    run_tests(test_command, timeout)        -> run a command in the container (network disabled)
    reset_repo()                            -> discard all changes (git reset --hard + clean)
    get_current_diff()                      -> canonical `git diff` of what is applied now

Safety model
    * The original repo is NEVER modified: the server works on a temp copy.
    * The container has ``network_mode="none"``, dropped capabilities, memory/CPU/PID
      limits, and every command runs under ``timeout -s KILL`` plus a host watchdog.
    * Because there is no network, the image must already contain the target
      repo's dependencies (see docker/Dockerfile.sandbox).

Config (environment variables)
    TARGET_REPO_PATH       repo to use if setup_sandbox was not called
    SANDBOX_IMAGE          docker image            (default: swe-agent-sandbox:latest)
    SANDBOX_MEM            memory limit            (default: 4g)
    SANDBOX_CPUS           CPU limit               (default: 2)
    SANDBOX_USER           "host" | "root" | uid:gid (default: host)
    SANDBOX_PYTHONPATH     PYTHONPATH in container (default: /workspace:/workspace/src)
    SANDBOX_SHELL          shell used for commands (default: "bash -c")

NOTE: stdout is reserved for the MCP stdio protocol. All logging goes to stderr.
"""

import argparse
import atexit
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

import docker
from docker.errors import APIError, DockerException, ImageNotFound, NotFound
from mcp.server.fastmcp import FastMCP

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    stream=sys.stderr,
    format="%(asctime)s %(levelname)s [sandbox] %(message)s",
)
log = logging.getLogger("sandbox")

mcp = FastMCP("sandbox")

# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #

IMAGE = os.environ.get("SANDBOX_IMAGE", "swe-agent-sandbox:latest")
MEM_LIMIT = os.environ.get("SANDBOX_MEM", "4g")
CPUS = float(os.environ.get("SANDBOX_CPUS", "2"))
USER_MODE = os.environ.get("SANDBOX_USER", "host")
PYTHONPATH = os.environ.get("SANDBOX_PYTHONPATH", "/workspace:/workspace/src")
SHELL = shlex.split(os.environ.get("SANDBOX_SHELL", "bash -c"))

DEFAULT_TIMEOUT = 300
MIN_TIMEOUT, MAX_TIMEOUT = 10, 1800
WATCHDOG_GRACE = 20           # extra seconds before the host kills the container
MAX_PATCH_BYTES = 200_000
MAX_COMMAND_CHARS = 2_000
MAX_OUTPUT_CHARS = 8_000
OUTPUT_HEAD_CHARS = 2_000
MAX_FAILED_LISTED = 30
GIT_TIMEOUT = 120

_GIT_IDENT = ["-c", "user.name=sandbox", "-c", "user.email=sandbox@localhost"]


class SandboxError(Exception):
    """Expected, user-facing failure (bad input, docker missing, ...)."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    tail = MAX_OUTPUT_CHARS - OUTPUT_HEAD_CHARS
    cut = len(text) - MAX_OUTPUT_CHARS
    return f"{text[:OUTPUT_HEAD_CHARS]}\n...[{cut} chars truncated]...\n{text[-tail:]}"


def _clean_patch(text: str) -> str:
    """Strip markdown fences / CRLF and guarantee a trailing newline."""
    text = text.replace("\r\n", "\n")
    fenced = re.search(r"```(?:diff|patch)?[ \t]*\n(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    return text.strip("\n") + "\n"


_PATH_RE = re.compile(r"^(?:---|\+\+\+) (?:[ab]/)?(\S+)", re.M)
_GITHDR_RE = re.compile(r"^diff --git a/(\S+) b/(\S+)", re.M)


def _patch_paths(patch: str) -> list[str]:
    paths = [m.group(1) for m in _PATH_RE.finditer(patch)]
    for m in _GITHDR_RE.finditer(patch):
        paths.extend(m.groups())
    return sorted({p for p in paths if p != "/dev/null"})


def _validate_patch(patch: str) -> list[str]:
    if not patch.strip():
        raise SandboxError("diff_content is empty.")
    if len(patch.encode("utf-8", errors="replace")) > MAX_PATCH_BYTES:
        raise SandboxError(f"Patch too large (> {MAX_PATCH_BYTES} bytes).")
    if "--- " not in patch or "+++ " not in patch:
        raise SandboxError("Not a unified diff: missing '---' / '+++' headers.")
    paths = _patch_paths(patch)
    for p in paths:
        parts = p.split("/")
        if p.startswith("/") or ".." in parts or ".git" in parts:
            raise SandboxError(f"Refusing patch touching unsafe path: {p}")
    return paths


def _is_test_file(path: str) -> bool:
    parts = path.lower().split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


_FAILED_RE = re.compile(r"^(FAILED|ERROR) (\S+)", re.M)


def _parse_pytest(output: str) -> tuple[str, list[str]]:
    """Return (summary line, failed test ids) from pytest output."""
    summary = ""
    for line in reversed(output.splitlines()):
        s = line.strip()
        if s.startswith("=") and any(
            k in s for k in (" passed", " failed", " error", "no tests ran")
        ):
            summary = s.strip("= ").strip()
            break
    failed: list[str] = []
    for m in _FAILED_RE.finditer(output):
        if m.group(2) not in failed:
            failed.append(m.group(2))
    return summary, failed[:MAX_FAILED_LISTED]


# --------------------------------------------------------------------------- #
# Sandbox
# --------------------------------------------------------------------------- #


class Sandbox:
    """One working copy of a repo + one ephemeral, network-less container."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._client: docker.DockerClient | None = None
        self._container: Any = None
        self._base: Path | None = None
        self.workdir: Path | None = None
        self.source: str | None = None
        self.image: str = IMAGE

    # -- docker ----------------------------------------------------------- #

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            try:
                client = docker.from_env()
                client.ping()
            except DockerException as exc:
                raise SandboxError(f"Cannot reach Docker daemon: {exc}") from exc
            self._client = client
        return self._client

    def _user(self) -> str | None:
        if USER_MODE == "root":
            return "0:0"
        if USER_MODE == "host":
            return f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else None
        return USER_MODE

    def _ensure_container(self) -> Any:
        if self._container is not None:
            try:
                self._container.reload()
                if self._container.status == "running":
                    return self._container
            except (NotFound, APIError):
                pass
            self._kill_container()

        assert self.workdir is not None
        try:
            self.client.images.get(self.image)
        except ImageNotFound as exc:
            raise SandboxError(
                f"Image '{self.image}' not found. Build it first:\n"
                f"  docker compose build   (or: docker build -t {IMAGE} -f docker/Dockerfile.sandbox .)"
            ) from exc
        try:
            self._container = self.client.containers.run(
                self.image,
                command=["sleep", "infinity"],
                detach=True,
                network_mode="none",              # no network access at all
                volumes={str(self.workdir): {"bind": "/workspace", "mode": "rw"}},
                working_dir="/workspace",
                user=self._user(),
                mem_limit=MEM_LIMIT,
                memswap_limit=MEM_LIMIT,          # disable swap
                nano_cpus=int(CPUS * 1e9),
                pids_limit=512,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                tmpfs={"/tmp": "size=512m,mode=1777"},
                environment={
                    "HOME": "/tmp",
                    "PYTHONPATH": PYTHONPATH,
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTEST_ADDOPTS": "-p no:cacheprovider",
                },
                labels={"swe-agent-sandbox": "1"},
            )
        except DockerException as exc:
            raise SandboxError(f"Failed to start container: {exc}") from exc
        log.info("container %s started (image=%s)", self._container.short_id, self.image)
        return self._container

    def _kill_container(self) -> None:
        container, self._container = self._container, None
        if container is None:
            return
        try:
            container.remove(force=True)
        except DockerException as exc:
            log.warning("container cleanup failed: %s", exc)

    # -- git (runs on the host copy) ------------------------------------- #

    def _git(
        self, *args: str, input_text: str | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        assert self.workdir is not None
        proc = subprocess.run(
            ["git", "-C", str(self.workdir), *_GIT_IDENT, *args],
            input=input_text,
            # stdin is the MCP protocol pipe: never let git inherit it (hangs on Windows)
            **({"stdin": subprocess.DEVNULL} if input_text is None else {}),
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if check and proc.returncode != 0:
            raise SandboxError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()}")
        return proc

    # -- lifecycle -------------------------------------------------------- #

    def setup(
        self, repo_path: str, base_commit: str | None = None, image: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            src = Path(repo_path).expanduser().resolve()
            if not src.is_dir():
                raise SandboxError(f"Not a directory: {src}")
            self.close()
            self.image = image or IMAGE

            log.info("setup: copying repo %s", src)
            self._base = Path(tempfile.mkdtemp(prefix="sandbox_"))
            self.workdir = self._base / "repo"
            self.source = str(src)
            shutil.copytree(src, self.workdir, symlinks=True)

            log.info("setup: git init/commit in working copy")
            if not (self.workdir / ".git").exists():  # make reset_repo possible
                self._git("init", "-q")
                self._git("add", "-A")
                self._git("commit", "-qm", "sandbox base")
            if base_commit:
                self._git("checkout", "-qf", base_commit)
            self._git("clean", "-fdq")

            head = self._git("rev-parse", "--short", "HEAD").stdout.strip()
            log.info("setup: starting container")
            self._ensure_container()
            return {
                "ok": True,
                "source": self.source,
                "head": head,
                "image": self.image,
                "network": "disabled",
            }

    def _require_ready(self) -> None:
        if self.workdir is None:
            repo = os.environ.get("TARGET_REPO_PATH")
            if not repo:
                raise SandboxError(
                    "Sandbox not initialised. Call setup_sandbox(repo_path) "
                    "or set TARGET_REPO_PATH."
                )
            self.setup(repo)

    def close(self) -> None:
        with self._lock:
            self._kill_container()
            if self._base is not None:
                shutil.rmtree(self._base, ignore_errors=True)
            self._base = self.workdir = self.source = None

    # -- operations ------------------------------------------------------- #

    def apply_patch(self, diff_content: str) -> dict[str, Any]:
        with self._lock:
            self._require_ready()
            patch = _clean_patch(diff_content)
            paths = _validate_patch(patch)

            strategies = [
                [],
                ["--recount", "--ignore-whitespace"],  # LLMs often miscount hunks
                # uneven context (e.g. 1 line before, 0 after) makes git anchor the
                # hunk to the file end; --unidiff-zero lifts that restriction.
                ["--recount", "--ignore-whitespace", "--unidiff-zero"],
                ["-p0", "--recount", "--ignore-whitespace", "--unidiff-zero"],  # no a/ b/
            ]
            last_err = ""
            for extra in strategies:
                proc = self._git(
                    "apply", "--whitespace=nowarn", *extra, "-",
                    input_text=patch, check=False,
                )
                if proc.returncode == 0:
                    status = self._git("status", "--porcelain").stdout.splitlines()
                    changed = sorted({line[3:].strip() for line in status if line.strip()})
                    return {
                        "applied": True,
                        "strategy": " ".join(extra) or "default",
                        "files_changed": changed,
                        "modified_test_files": [p for p in paths if _is_test_file(p)],
                    }
                last_err = last_err or proc.stderr.strip()  # first error is the most meaningful

            return {
                "applied": False,
                "error": last_err or "git apply failed",
                "hint": (
                    "Patch is atomic: nothing was applied. Check that context "
                    "lines match the file exactly (use read_file_lines), then retry."
                ),
            }

    def reset(self, restart_container: bool = False) -> dict[str, Any]:
        with self._lock:
            self._require_ready()
            self._git("reset", "--hard", "-q", "HEAD")
            self._git("clean", "-fdq")  # no -x: keep ignored build artefacts
            if restart_container:
                self._kill_container()
                self._ensure_container()
            clean = not self._git("status", "--porcelain").stdout.strip()
            return {"reset": True, "clean": clean}

    def current_diff(self) -> dict[str, Any]:
        with self._lock:
            self._require_ready()
            self._git("add", "-N", ".")  # include new files; undone by reset
            diff = self._git("diff", "HEAD").stdout
            return {
                "has_changes": bool(diff.strip()),
                "diff": diff,
                "files_changed": sorted(set(_patch_paths(diff))),
            }

    def run_tests(self, command: str, timeout: int) -> dict[str, Any]:
        with self._lock:
            self._require_ready()
            command = command.strip()
            if not command:
                raise SandboxError("test_command is empty.")
            if len(command) > MAX_COMMAND_CHARS:
                raise SandboxError(f"test_command too long (> {MAX_COMMAND_CHARS} chars).")
            timeout = max(MIN_TIMEOUT, min(int(timeout), MAX_TIMEOUT))

            container = self._ensure_container()
            wrapped = ["timeout", "-s", "KILL", str(timeout), *SHELL, command]

            start = time.perf_counter()
            pool = ThreadPoolExecutor(max_workers=1)
            watchdog = False
            try:
                fut = pool.submit(
                    container.exec_run, wrapped, demux=True, workdir="/workspace"
                )
                try:
                    res = fut.result(timeout=timeout + WATCHDOG_GRACE)
                    exit_code = res.exit_code
                    out_b, err_b = res.output if res.output else (None, None)
                except FutureTimeout:
                    watchdog = True
                    self._kill_container()  # recreated on next call
                    exit_code, out_b, err_b = 137, None, None
                except APIError as exc:
                    raise SandboxError(
                        f"Could not execute command (is `timeout`/shell in the image?): {exc}"
                    ) from exc
            finally:
                pool.shutdown(wait=False)
            elapsed = time.perf_counter() - start

            stdout = (out_b or b"").decode("utf-8", errors="replace")
            stderr = (err_b or b"").decode("utf-8", errors="replace")
            timed_out = watchdog or (exit_code == 137 and elapsed >= timeout - 1)
            summary, failed = _parse_pytest(stdout + "\n" + stderr)

            output = stdout
            if stderr.strip():
                output += f"\n--- stderr ---\n{stderr}"
            if timed_out:
                output += f"\n--- killed: exceeded {timeout}s timeout ---"

            return {
                "passed": exit_code == 0,
                "exit_code": exit_code,
                "timed_out": timed_out,
                "duration_seconds": round(elapsed, 2),
                "pytest_summary": summary,
                "failed_tests": failed,
                "output": _truncate(output),
            }


sandbox = Sandbox()
atexit.register(sandbox.close)


# --------------------------------------------------------------------------- #
# MCP tools
# --------------------------------------------------------------------------- #


@mcp.tool()
def setup_sandbox(
    repo_path: str, base_commit: str | None = None, image: str | None = None
) -> dict[str, Any]:
    """Prepare the sandbox: copy the repo and start an isolated container.

    The original repo is never modified. Call once per task (also resets any
    previous state). Optionally check out ``base_commit`` first.

    Args:
        repo_path: Path to the git repository on the host.
        base_commit: Commit to check out before testing (SWE-bench base commit).
        image: Docker image to use for this task (default: SANDBOX_IMAGE).
    """
    try:
        return sandbox.setup(repo_path, base_commit, image)
    except (SandboxError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def apply_patch(diff_content: str) -> dict[str, Any]:
    """Apply a unified diff (``git diff`` format) to the sandbox repo.

    The apply is atomic: on failure nothing changes and ``error`` holds git's
    message. Patches accumulate, so call reset_repo() before trying a
    different patch. Markdown fences around the diff are tolerated.

    Args:
        diff_content: Unified diff, e.g. starting with ``--- a/path.py``.
    """
    try:
        return sandbox.apply_patch(diff_content)
    except (SandboxError, subprocess.TimeoutExpired) as exc:
        return {"applied": False, "error": str(exc)}


@mcp.tool()
def run_tests(test_command: str, timeout_seconds: int = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """Run a command (normally pytest) inside the network-less container.

    Tip: use ``pytest -x -q -rfE path/to/test_file.py::test_name`` so failures
    are listed. Returns pass/fail, exit code, timeout flag, pytest summary,
    failed test ids and truncated output (head + tail) for self-correction.

    Args:
        test_command: Shell command run from the repo root (/workspace).
        timeout_seconds: Hard limit, 10-1800 (default 300). Process is killed after it.
    """
    try:
        return sandbox.run_tests(test_command, timeout_seconds)
    except (SandboxError, subprocess.TimeoutExpired) as exc:
        return {"passed": False, "error": str(exc)}


@mcp.tool()
def reset_repo(restart_container: bool = False) -> dict[str, Any]:
    """Discard every applied change (``git reset --hard`` + ``git clean -fd``).

    Args:
        restart_container: Also recreate the container (clears stray processes).
    """
    try:
        return sandbox.reset(restart_container)
    except (SandboxError, subprocess.TimeoutExpired) as exc:
        return {"reset": False, "error": str(exc)}


@mcp.tool()
def get_current_diff() -> dict[str, Any]:
    """Return the canonical ``git diff`` of all changes currently in the sandbox.

    Use this after tests pass: it is the clean, verified patch to hand to the
    GitHub server for the pull request.
    """
    try:
        return sandbox.current_diff()
    except (SandboxError, subprocess.TimeoutExpired) as exc:
        return {"has_changes": False, "error": str(exc)}


# --------------------------------------------------------------------------- #
# Entrypoint
# --------------------------------------------------------------------------- #


def main() -> None:
    parser = argparse.ArgumentParser(description="Sandbox MCP server")
    parser.add_argument("--repo", help="Repository to use (sets TARGET_REPO_PATH).")
    parser.add_argument("--transport", choices=["stdio", "sse"], default="stdio")
    args = parser.parse_args()
    if args.repo:
        os.environ["TARGET_REPO_PATH"] = args.repo
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run atexit cleanup
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
