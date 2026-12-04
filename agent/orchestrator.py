"""Autonomous SWE-agent orchestrator (the MCP client).

State machine (each step is traced and timed):

    INDEX -> LOCALIZE -> CONTEXT -> PATCH LOOP -> PR
                                      |
                  generate diff -> reset -> apply -> run tests
                       ^                                |
                       +---- stderr / failures <--------+   (max `max_attempts`)

The three ablation configs (agent/config.py) switch pieces on and off:
    baseline   grep tools, single patch, no sandbox
    ablation1  BM25 + AST call graph, single patch, no sandbox
    full       BM25 + AST + Docker sandbox test loop + PR

Run from the project root:
    python -m agent.orchestrator --repo-path ./repo --repo-name owner/repo --issue 123 \
        --config full --test-command "pytest -x -q -rfE tests/test_bug.py"
"""

from __future__ import annotations

import argparse
import asyncio
import builtins
import json
import logging
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from agent import prompts
from agent.config import PRESETS, AgentConfig
from agent.tools import LOCAL_TOOLS, ToolError, ToolHub
from agent.tracing import Metrics, Tracer

log = logging.getLogger("orchestrator")

AST_TOOLS = ["search_codebase", "get_call_graph", "read_file_lines"]
BASIC_TOOLS = ["grep_repo", "find_files", "read_file_lines"]
MAX_TOOL_RESULT_CHARS = 12_000
MAX_CONTEXT_FILES = 6
MAX_RANGE_LINES = 300
FEEDBACK_OUTPUT_CHARS = 6_000


# --------------------------------------------------------------------------- #
# Data classes
# --------------------------------------------------------------------------- #


@dataclass
class Issue:
    """What the agent needs to know about the problem."""

    title: str
    body: str
    repo_name: str | None = None      # "owner/repo" (needed for PRs)
    number: int | None = None
    base_commit: str | None = None
    base_branch: str | None = None
    sandbox_image: str | None = None  # per-task docker image (benchmark)


@dataclass
class RunResult:
    status: str                        # pr_opened | pr_dry_run | verified | patch_generated | failed
    config: str
    patch: str | None = None
    verified: bool = False
    attempts: int = 0
    pr_url: str | None = None
    error: str | None = None
    locations: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    trace_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class _Run:
    issue: Issue
    repo_path: Path
    test_command: str
    metrics: Metrics
    tracer: Tracer
    locations: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    described: set[str] = field(default_factory=set)       # symbols already shown via context expansion
    shown_ranges: list[str] = field(default_factory=list)  # "file:start-end" ranges already shown


# --------------------------------------------------------------------------- #
# Pure helpers (unit-testable)
# --------------------------------------------------------------------------- #

_FENCE_RE = re.compile(r"```(?:diff|patch)?[ \t]*\n(.*?)```", re.S)


def extract_diff(text: str) -> str | None:
    """Pull a unified diff out of an LLM reply (fenced or bare)."""
    for m in _FENCE_RE.finditer(text):
        body = m.group(1)
        if "--- " in body and "+++ " in body:
            return body.strip("\n") + "\n"
    m = re.search(r"^--- \S", text, re.M)
    if m and "+++ " in text[m.start():]:
        return text[m.start():].strip("\n") + "\n"
    return None


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n...[{len(text) - limit} chars truncated]"


def _tail(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"...[{len(text) - limit} chars truncated]\n" + text[-limit:]


def _merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for s, e in sorted(ranges):
        if merged and s <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_CLASS_RE = re.compile(r"\b([A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*)\b")  # CamelCase (not ALL_CAPS)
_NAME_STOP = frozenset(dir(builtins)) | {"self", "cls", "print", "assert", "pytest", "lambda", "isinstance"}


def _candidate_names(text: str, limit: int = 30) -> list[str]:
    """Identifiers in `text` that might be repo functions/classes (called names + CamelCase names)."""
    found = sorted([*_CALL_RE.finditer(text), *_CLASS_RE.finditer(text)], key=lambda m: m.start())
    names: list[str] = []
    for m in found:
        n = m.group(1)
        if n in names or n in _NAME_STOP or n.startswith(("test_", "__")):
            continue
        names.append(n)
        if len(names) >= limit:
            break
    return names


def _normalise_locations(raw: Any) -> list[dict[str, Any]]:
    locs: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not item.get("file"):
            continue
        try:
            start = max(1, int(item.get("start_line", 1)))
            end = int(item.get("end_line", start + 80))
        except (TypeError, ValueError):
            continue
        if end < start:
            start, end = end, start
        path = os.path.normpath(str(item["file"]).strip()).lstrip("/\\")
        if path.startswith(".."):
            continue
        locs.append({"file": path.replace("\\", "/"), "start_line": start,
                     "end_line": end, "reason": str(item.get("reason", ""))})
    return locs


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "fix"


# --------------------------------------------------------------------------- #
# Orchestrator
# --------------------------------------------------------------------------- #


class Orchestrator:
    """Runs the agent on one issue at a time; MCP servers stay up between runs.

    Use inside ONE asyncio task (`async with Orchestrator(cfg) as agent`).
    """

    def __init__(
        self,
        config: AgentConfig,
        *,
        hub: ToolHub | None = None,
        llm: Any | None = None,
    ) -> None:
        self.cfg = config
        self.hub = hub or ToolHub()
        self._own_hub = hub is None
        self.llm = llm
        self._entered = False

    async def __aenter__(self) -> "Orchestrator":
        if self._own_hub:
            await self.hub.__aenter__()
        if self.llm is None:
            from agent.llm import AnthropicLLM

            self.llm = AnthropicLLM(self.cfg.model, self.cfg.max_tokens)
        self._entered = True
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._own_hub:
            await self.hub.__aexit__(*exc)

    # -- public API ------------------------------------------------------- #

    async def solve_github(
        self,
        repo_name: str,
        issue_number: int,
        repo_path: str | Path,
        test_command: str | None = None,
    ) -> RunResult:
        """Fetch a real GitHub issue, then solve it."""
        data = await self.hub.call("github", "fetch_issue",
                                   {"repo_name": repo_name, "issue_number": issue_number})
        if "error" in data:
            return RunResult(status="failed", config=self.cfg.name, error=f"fetch_issue: {data['error']}")
        issue = Issue(
            title=data["title"], body=data.get("body", ""), repo_name=repo_name,
            number=issue_number, base_branch=data.get("default_branch"),
        )
        comments = "\n\n".join(f"@{c['author']}: {c['body']}" for c in data.get("comments", []))
        if comments:
            issue.body += f"\n\n--- Discussion ---\n{comments}"
        return await self.solve(issue, repo_path, test_command)

    async def solve(
        self, issue: Issue, repo_path: str | Path, test_command: str | None = None
    ) -> RunResult:
        cfg = self.cfg
        run_id = f"{cfg.name}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        metrics = Metrics()
        tracer = Tracer(run_id, cfg.trace_dir)
        self.hub.bind(tracer, metrics)
        run = _Run(issue, Path(repo_path).resolve(), test_command or cfg.test_command, metrics, tracer)
        t0 = time.perf_counter()
        result = RunResult(status="failed", config=cfg.name)
        tracer.log("state", "start", data={"config": cfg.name, "issue": issue.title})

        try:
            with tracer.phase("index", metrics):
                await self._index(run)

            with tracer.phase("localize", metrics):
                run.locations = await self._localize(run)
            result.locations = run.locations
            if not run.locations:
                raise RuntimeError("localization_failed: no usable locations found")

            with tracer.phase("context", metrics):
                excerpts = await self._build_context(run)

            with tracer.phase("patch", metrics):
                patch, verified, attempts, testing, err = await self._patch_loop(run, excerpts)
            result.patch, result.verified, result.attempts = patch, verified, attempts

            if patch is None:
                result.error = err or "no patch produced"
            elif not cfg.use_test_loop:
                result.status = "patch_generated"
            elif not verified:
                result.error = err or "tests still failing after max attempts"
            else:
                result.status = "verified"
                if cfg.pr_mode != "off":
                    with tracer.phase("pr", metrics):
                        pr = await self._open_pr(run, patch, testing)
                    result.pr_url = pr.get("pr_url")
                    if pr.get("created"):
                        result.status = "pr_opened"
                    elif pr.get("dry_run"):
                        result.status = "pr_dry_run"
                    else:
                        result.error = f"PR step failed: {pr.get('error')}"
        except Exception as exc:  # keep the benchmark going; record why
            log.exception("run failed")
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"
            tracer.log("state", "error", data=result.error)

        metrics.total_seconds = time.perf_counter() - t0
        tracer.log("state", "end", data={"status": result.status, **metrics.to_dict()})
        result.metrics = metrics.to_dict()
        result.trace_path = str(tracer.path) if tracer.path else None
        return result

    # -- LLM wrapper ------------------------------------------------------ #

    async def _llm(self, run: _Run, label: str, **kwargs: Any) -> Any:
        resp = await self.llm.chat(**kwargs)
        run.metrics.llm_calls += 1
        run.metrics.input_tokens += resp.input_tokens
        run.metrics.output_tokens += resp.output_tokens
        run.tracer.log(
            "llm", label, seconds=resp.seconds, data=resp.text or resp.blocks,
            input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
        )
        return resp

    # -- phase: index ----------------------------------------------------- #

    async def _index(self, run: _Run) -> None:
        out = await self.hub.call("localizer", "index_repository", {"repo_path": str(run.repo_path)})
        if "error" in out:
            raise RuntimeError(f"index_repository: {out['error']}")
        run.tracer.log("state", "indexed", data=out)

    # -- phase: localize (bounded tool-use loop) -------------------------- #

    async def _localize(self, run: _Run) -> list[dict[str, Any]]:
        cfg = self.cfg
        names = AST_TOOLS if cfg.use_ast else BASIC_TOOLS
        allowed = set(names)
        tools = await self.hub.llm_tools([*names, "finish_localization"])
        finish_tool = [t for t in tools if t["name"] == "finish_localization"]
        system = prompts.LOCALIZE_SYSTEM.format(
            strategy=prompts.STRATEGY_AST if cfg.use_ast else prompts.STRATEGY_BASIC
        )
        messages: list[dict[str, Any]] = [{
            "role": "user",
            "content": prompts.LOCALIZE_USER.format(title=run.issue.title, body=run.issue.body),
        }]

        for step in range(cfg.max_localize_steps):
            last = step == cfg.max_localize_steps - 1
            resp = await self._llm(
                run, f"localize_{step + 1}", system=system, messages=messages,
                tools=finish_tool if last else tools,
                tool_choice={"type": "tool", "name": "finish_localization"} if last else None,
            )
            messages.append({"role": "assistant", "content": resp.blocks or [{"type": "text", "text": "(no output)"}]})
            calls = resp.tool_calls
            if not calls:
                messages.append({"role": "user", "content": prompts.NUDGE_FINISH})
                continue

            results: list[dict[str, Any]] = []
            for call in calls:
                if call["name"] == "finish_localization":
                    args = call["input"]
                    run.summary = str(args.get("summary", ""))
                    locs = _normalise_locations(args.get("locations"))
                    run.tracer.log("state", "localized", data={"summary": run.summary, "locations": locs})
                    return locs
                results.append({
                    "type": "tool_result", "tool_use_id": call["id"],
                    "content": await self._exec_llm_tool(run, call["name"], call["input"], allowed),
                })
            if step == cfg.max_localize_steps - 2:
                results.append({"type": "text", "text": prompts.FORCE_FINISH})
            messages.append({"role": "user", "content": results})
        return []

    async def _exec_llm_tool(self, run: _Run, name: str, args: dict[str, Any], allowed: set[str]) -> str:
        """Run a tool the LLM asked for; errors go back to the model, not up the stack."""
        try:
            if name not in allowed:
                raise ToolError(f"tool '{name}' is not available")
            if name in LOCAL_TOOLS:
                out = self.hub.call_local(name, args, run.repo_path)
            else:
                out = await self.hub.call(self.hub.server_for(name), name, args)
        except Exception as exc:
            out = {"error": str(exc)}
        return _truncate(json.dumps(out, default=str, ensure_ascii=False), MAX_TOOL_RESULT_CHARS)

    # -- phase: context --------------------------------------------------- #

    async def _build_context(self, run: _Run) -> str:
        cfg = self.cfg
        locations = list(run.locations)
        by_file: dict[str, list[tuple[int, int]]] = {}
        for loc in locations[:MAX_CONTEXT_FILES * 2]:
            start = max(1, loc["start_line"] - cfg.context_padding)
            end = min(loc["end_line"] + cfg.context_padding, start + MAX_RANGE_LINES - 1)
            by_file.setdefault(loc["file"], []).append((start, max(start, end)))

        parts: list[str] = []
        total = 0
        over_budget = False
        for path in list(by_file)[:MAX_CONTEXT_FILES]:
            if over_budget:
                break
            for start, end in _merge_ranges(by_file[path]):
                out = await self.hub.call("localizer", "read_file_lines",
                                          {"filepath": path, "start_line": start, "end_line": end})
                if "error" in out:
                    run.tracer.log("state", "context_skip", data={"file": path, "error": out["error"]})
                    continue
                block = f"### {out['filepath']} (lines {out['start_line']}-{out['end_line']})\n{out['content']}\n"
                total += len(block)
                if total > cfg.max_context_chars and parts:
                    over_budget = True
                    break
                parts.append(block)
                run.shown_ranges.append(f"{out['filepath']}:{out['start_line']}-{out['end_line']}")
        if not parts:
            raise RuntimeError("could not read any of the localized files")
        text = "\n".join(parts)
        if cfg.expand_context:
            api = await self._expand(run, text)
            if api:
                text += ("\n### API referenced by the code above (reference; edit it only if the fix needs it)\n"
                         + api + "\n")
        return text

    async def _expand(self, run: _Run, text: str) -> str:
        """Source of repo symbols mentioned in `text` that the patch writer has not seen yet. Never raises."""
        names = _candidate_names(text)
        if not names:
            return ""
        try:
            out = await self.hub.call("localizer", "describe_symbols", {
                "names": names, "skip_symbols": sorted(run.described),
                "skip_ranges": run.shown_ranges, "max_lines": 40, "max_symbols": 10})
        except Exception as exc:  # noqa: BLE001 - expansion is a bonus, never fatal
            run.tracer.log("state", "expand_failed", data={"error": str(exc)})
            return ""
        blocks: list[str] = []
        total = 0
        budget = self.cfg.max_context_chars // 3
        for sym in out.get("symbols", []) if isinstance(out, dict) else []:
            block = (f"# {sym['symbol']} ({sym['kind']}) - {sym['file']} lines {sym['start_line']}-{sym['end_line']}\n"
                     f"{sym['source']}")
            if sym.get("class_api"):
                block += "\n# other members of this class: " + " | ".join(sym["class_api"])
            if blocks and total + len(block) > budget:
                break
            total += len(block)
            blocks.append(block)
            run.described.add(sym["symbol"])
        run.tracer.log("state", "expand", data={"names": names, "added": sorted(run.described)})
        return "\n\n".join(blocks)

    # -- phase: patch loop ------------------------------------------------ #

    async def _patch_loop(
        self, run: _Run, excerpts: str
    ) -> tuple[str | None, bool, int, str, str | None]:
        """Returns (patch, verified, attempts, testing_summary, error)."""
        cfg = self.cfg
        loop = cfg.use_test_loop
        max_attempts = cfg.max_attempts if loop else 1

        if loop:
            setup_args: dict[str, Any] = {
                "repo_path": str(run.repo_path), "base_commit": run.issue.base_commit}
            if run.issue.sandbox_image:
                setup_args["image"] = run.issue.sandbox_image
            setup = await self.hub.call("sandbox", "setup_sandbox", setup_args, timeout=600)
            if not setup.get("ok"):
                return None, False, 0, "", f"setup_sandbox: {setup.get('error')}"

        messages: list[dict[str, Any]] = [{
            "role": "user",
            "content": prompts.PATCH_USER.format(
                title=run.issue.title, body=run.issue.body,
                summary=run.summary or "(none)", excerpts=excerpts),
        }]
        last_error: str | None = None
        last_patch: str | None = None

        for attempt in range(1, max_attempts + 1):
            run.tracer.log("state", "attempt", data={"attempt": attempt})
            resp = await self._llm(run, f"patch_{attempt}", system=prompts.PATCH_SYSTEM,
                                   messages=messages, max_tokens=cfg.max_tokens)
            messages.append({"role": "assistant", "content": resp.text or "(no output)"})
            diff = extract_diff(resp.text)

            if diff is None:
                last_error = "model did not return a diff"
                messages.append({"role": "user", "content": prompts.RETRY_NO_DIFF})
                continue
            last_patch = diff
            if not loop:                       # ablations: unverified single shot
                return diff, False, attempt, "", None

            await self.hub.call("sandbox", "reset_repo", {})
            applied = await self.hub.call("sandbox", "apply_patch", {"diff_content": diff})
            if not applied.get("applied"):
                last_error = f"apply failed: {applied.get('error')}"
                messages.append({"role": "user", "content": prompts.RETRY_APPLY_FAILED.format(
                    attempt=attempt, error=_truncate(str(applied.get("error")), 1500))})
                continue
            if applied.get("modified_test_files"):
                last_error = "patch modified test files"
                messages.append({"role": "user", "content": prompts.RETRY_TOUCHED_TESTS.format(
                    attempt=attempt, files=", ".join(applied["modified_test_files"]))})
                continue

            tests = await self.hub.call(
                "sandbox", "run_tests",
                {"test_command": run.test_command, "timeout_seconds": cfg.test_timeout},
                timeout=cfg.test_timeout + 60,
            )
            run.tracer.log("state", "tests", data={k: tests.get(k) for k in
                           ("passed", "exit_code", "timed_out", "pytest_summary", "failed_tests")})
            if tests.get("passed"):
                final = await self.hub.call("sandbox", "get_current_diff", {})
                patch = final.get("diff") or diff
                testing = f"`{run.test_command}` passed ({tests.get('pytest_summary') or 'exit 0'}) in an isolated Docker sandbox."
                return patch, True, attempt, testing, None

            last_error = f"tests failed: {tests.get('pytest_summary') or tests.get('error') or 'exit ' + str(tests.get('exit_code'))}"
            feedback = prompts.RETRY_TESTS_FAILED.format(
                attempt=attempt,
                timeout_note=" (timed out)" if tests.get("timed_out") else "",
                summary=tests.get("pytest_summary") or "n/a",
                failed=", ".join(tests.get("failed_tests") or []) or "n/a",
                output=_tail(str(tests.get("output") or tests.get("error") or ""), FEEDBACK_OUTPUT_CHARS))
            if cfg.expand_context:
                failing = ", ".join(tests.get("failed_tests") or []) + "\n" + str(tests.get("output") or "")
                extra = await self._expand(run, failing)
                if extra:
                    feedback += ("\n\nSource of repo code mentioned in the failure that you have not seen yet "
                                 "(you may edit it if the fix needs it):\n" + extra)
            messages.append({"role": "user", "content": feedback})

        return last_patch, False, max_attempts, "", last_error

    # -- phase: PR -------------------------------------------------------- #

    async def _open_pr(self, run: _Run, patch: str, testing: str) -> dict[str, Any]:
        issue = run.issue
        if not issue.repo_name:
            return {"created": False, "error": "repo_name is required to open a PR"}

        title = f"Fix: {issue.title}"[:100]
        body = f"{run.summary}\n\n## Testing\n{testing}"
        try:
            resp = await self._llm(
                run, "pr_text", system=prompts.PR_SYSTEM, max_tokens=1200,
                messages=[{"role": "user", "content": prompts.PR_USER.format(
                    title=issue.title, body=_truncate(issue.body, 3000),
                    summary=run.summary, patch=_truncate(patch, 6000), testing=testing)}],
            )
            m = re.search(r"\{.*\}", resp.text, re.S)
            meta = json.loads(m.group(0)) if m else {}
            title = str(meta.get("title") or title)[:100]
            body = str(meta.get("body") or body)
        except Exception as exc:  # fall back to the plain defaults
            run.tracer.log("state", "pr_text_fallback", data=str(exc))

        branch = f"swe-agent/issue-{issue.number}" if issue.number else f"swe-agent/{_slug(issue.title)}"
        args: dict[str, Any] = {
            "repo_name": issue.repo_name, "branch_name": branch, "title": title, "body": body,
            "diff_content": patch, "issue_number": issue.number,
            "dry_run": self.cfg.pr_mode != "real",
        }
        if issue.base_commit:
            args["base_commit"] = issue.base_commit
        if issue.base_branch:
            args["base_branch"] = issue.base_branch
        out = await self.hub.call("github", "create_pull_request", args, timeout=600)
        run.tracer.log("state", "pr", data=out)
        return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Autonomous SWE-agent (MCP orchestrator)")
    p.add_argument("--repo-path", required=True, help="Local checkout of the repository.")
    p.add_argument("--config", choices=sorted(PRESETS), default="full")
    p.add_argument("--repo-name", help="owner/repo (needed for --issue and PRs).")
    p.add_argument("--issue", type=int, help="GitHub issue number to fetch.")
    p.add_argument("--issue-file", help="Text file: first line = title, rest = body (no GitHub fetch).")
    p.add_argument("--test-command", help="Command run in the sandbox to verify the fix.")
    p.add_argument("--pr-mode", choices=["off", "dry_run", "real"], help="Override the preset.")
    p.add_argument("--max-attempts", type=int)
    p.add_argument("--model")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


async def _amain(args: argparse.Namespace) -> int:
    cfg = PRESETS[args.config]
    overrides: dict[str, Any] = {}
    if args.pr_mode:
        overrides["pr_mode"] = args.pr_mode
    if args.max_attempts:
        overrides["max_attempts"] = args.max_attempts
    if args.model:
        overrides["model"] = args.model
    if overrides:
        cfg = replace(cfg, **overrides)

    async with Orchestrator(cfg) as agent:
        if args.issue:
            if not args.repo_name:
                print("--repo-name is required with --issue", file=sys.stderr)
                return 2
            result = await agent.solve_github(args.repo_name, args.issue, args.repo_path, args.test_command)
        elif args.issue_file:
            lines = Path(args.issue_file).read_text(encoding="utf-8").splitlines()
            issue = Issue(title=lines[0].strip() if lines else "issue",
                          body="\n".join(lines[1:]).strip(), repo_name=args.repo_name)
            result = await agent.solve(issue, args.repo_path, args.test_command)
        else:
            print("Provide --issue or --issue-file", file=sys.stderr)
            return 2

    print(json.dumps(result.to_dict(), indent=2, default=str))
    return 0 if result.status != "failed" else 1


def main() -> None:
    args = _parse_args()
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        stream=sys.stderr, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    sys.exit(asyncio.run(_amain(args)))


if __name__ == "__main__":
    main()
