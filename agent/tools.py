"""MCP client plumbing: connects to the 3 servers over stdio and routes tool calls.

Also holds the two *local* baseline tools (naive grep / file search) used by the
"no AST" ablation, and the schema of the pseudo-tool `finish_localization`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path
from typing import Any

from agent.tracing import Metrics, Tracer, _short

SERVER_FILES = {
    "localizer": "localizer_server.py",
    "sandbox": "sandbox_server.py",
    "github": "github_server.py",
}
TOOL_SERVER = {
    "search_codebase": "localizer",
    "get_call_graph": "localizer",
    "read_file_lines": "localizer",
    "index_repository": "localizer",
    "setup_sandbox": "sandbox",
    "apply_patch": "sandbox",
    "run_tests": "sandbox",
    "reset_repo": "sandbox",
    "get_current_diff": "sandbox",
    "fetch_issue": "github",
    "create_pull_request": "github",
}
DEFAULT_CALL_TIMEOUT = 120

SKIP_DIRS = {"__pycache__", "node_modules", "venv", "env", "build", "dist", "site-packages"}

LOCAL_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "grep_repo": {
        "name": "grep_repo",
        "description": "Case-insensitive regex/text search over all .py files. Returns 'file:line: text' matches.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regex or plain text to search for."},
                "max_results": {"type": "integer", "description": "Max matches (default 40)."},
            },
            "required": ["pattern"],
        },
    },
    "find_files": {
        "name": "find_files",
        "description": "List .py files whose path contains the given substring.",
        "input_schema": {
            "type": "object",
            "properties": {"name_contains": {"type": "string"}},
            "required": ["name_contains"],
        },
    },
    "finish_localization": {
        "name": "finish_localization",
        "description": "Call when done. Report the code locations that need to change.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Suspected root cause in 1-3 sentences."},
                "locations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "file": {"type": "string", "description": "Path relative to repo root."},
                            "start_line": {"type": "integer"},
                            "end_line": {"type": "integer"},
                            "reason": {"type": "string"},
                        },
                        "required": ["file", "start_line", "end_line"],
                    },
                },
            },
            "required": ["summary", "locations"],
        },
    },
}
LOCAL_TOOLS = {"grep_repo", "find_files"}


class ToolError(Exception):
    """A tool call failed (transport error or isError result)."""


def _iter_py(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for f in sorted(filenames):
            if f.endswith(".py"):
                yield Path(dirpath) / f


def local_grep(root: Path, pattern: str, max_results: int = 40) -> dict[str, Any]:
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)
    max_results = max(1, min(int(max_results), 100))
    matches: list[str] = []
    for path in _iter_py(root):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(lines, 1):
            if rx.search(line):
                matches.append(f"{rel}:{n}: {line.strip()[:160]}")
                if len(matches) >= max_results:
                    return {"matches": matches, "truncated": True}
    return {"matches": matches, "truncated": False}


def local_find_files(root: Path, name_contains: str) -> dict[str, Any]:
    needle = name_contains.lower()
    files = [p.relative_to(root).as_posix() for p in _iter_py(root)]
    hits = [f for f in files if needle in f.lower()]
    return {"files": hits[:80], "truncated": len(hits) > 80}


def _parse_result(result: Any) -> dict[str, Any]:
    """Normalise an MCP CallToolResult into a dict."""
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    if getattr(result, "isError", False):
        raise ToolError("\n".join(texts) or "tool returned an error")
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        inner = structured.get("result")
        return inner if set(structured) == {"result"} and isinstance(inner, dict) else structured
    if texts:
        try:
            value = json.loads(texts[0])
            return value if isinstance(value, dict) else {"result": value}
        except json.JSONDecodeError:
            return {"text": "\n".join(texts)}
    return {}


class ToolHub:
    """Owns the stdio connections to the MCP servers (connected lazily)."""

    def __init__(self, servers_dir: Path | None = None) -> None:
        self.servers_dir = servers_dir or Path(__file__).resolve().parent.parent / "servers"
        self._stack: AsyncExitStack | None = None
        self._sessions: dict[str, Any] = {}
        self._schemas: dict[str, dict[str, Any]] = {}
        self.tracer: Tracer | None = None
        self.metrics: Metrics | None = None

    async def __aenter__(self) -> "ToolHub":
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._stack:
            await self._stack.__aexit__(*exc)

    def bind(self, tracer: Tracer, metrics: Metrics) -> None:
        self.tracer, self.metrics = tracer, metrics

    async def connect(self, server: str) -> None:
        if server in self._sessions:
            return
        assert self._stack is not None, "use `async with ToolHub()`"
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        script = self.servers_dir / SERVER_FILES[server]
        params = StdioServerParameters(
            command=sys.executable, args=[str(script)], env=dict(os.environ)
        )
        read, write = await self._stack.enter_async_context(stdio_client(params))
        session = await self._stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        for tool in (await session.list_tools()).tools:
            self._schemas[tool.name] = {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.inputSchema,
            }
        self._sessions[server] = session

    def server_for(self, tool: str) -> str:
        return TOOL_SERVER[tool]

    async def llm_tools(self, names: list[str]) -> list[dict[str, Any]]:
        """Tool schemas (Anthropic format) for the given tool names."""
        out: list[dict[str, Any]] = []
        for name in names:
            if name in LOCAL_TOOL_SCHEMAS:
                out.append(LOCAL_TOOL_SCHEMAS[name])
                continue
            await self.connect(TOOL_SERVER[name])
            out.append(self._schemas[name])
        return out

    async def call(
        self, server: str, tool: str, args: dict[str, Any], timeout: int | None = None
    ) -> dict[str, Any]:
        await self.connect(server)
        start = time.perf_counter()
        error: str | None = None
        try:
            result = await self._sessions[server].call_tool(
                tool, args, read_timeout_seconds=timedelta(seconds=timeout or DEFAULT_CALL_TIMEOUT)
            )
            return _parse_result(result)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise ToolError(error) from exc
        finally:
            if self.metrics:
                self.metrics.tool_calls += 1
            if self.tracer:
                self.tracer.log(
                    "tool", tool, seconds=time.perf_counter() - start,
                    data={"args": args, **({"error": error} if error else {})},
                )

    def call_local(self, tool: str, args: dict[str, Any], repo_path: Path) -> dict[str, Any]:
        start = time.perf_counter()
        if tool == "grep_repo":
            out = local_grep(repo_path, str(args.get("pattern", "")), args.get("max_results", 40))
        elif tool == "find_files":
            out = local_find_files(repo_path, str(args.get("name_contains", "")))
        else:
            raise ToolError(f"unknown local tool {tool}")
        if self.metrics:
            self.metrics.tool_calls += 1
        if self.tracer:
            self.tracer.log("tool", tool, seconds=time.perf_counter() - start, data={"args": args})
        return out


__all__ = ["ToolHub", "ToolError", "LOCAL_TOOLS", "LOCAL_TOOL_SCHEMAS", "_short"]
