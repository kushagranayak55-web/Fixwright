"""Agent configuration + the three ablation presets used by eval/benchmark.py."""

from __future__ import annotations

import os
from dataclasses import dataclass

try:  # load .env BEFORE the defaults below read os.environ (AGENT_MODEL etc.)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


@dataclass(frozen=True)
class AgentConfig:
    """All knobs of one agent run. Frozen so presets can't be mutated by accident."""

    name: str = "full"
    use_ast: bool = True             # BM25 + AST call graph tools (else naive grep)
    use_test_loop: bool = True       # Docker sandbox verification + self-correction
    max_attempts: int = 3            # patch attempts when the test loop is on
    max_localize_steps: int = 12     # LLM tool-use steps in the localization phase
    model: str = os.environ.get("AGENT_MODEL", "claude-sonnet-5-5")
    max_tokens: int = 4096           # per patch-generation call
    test_command: str = "pytest -x -q -rfE"
    test_timeout: int = 300
    pr_mode: str = "dry_run"         # "off" | "dry_run" | "real" (needs a verified patch)
    context_padding: int = 25        # extra lines shown around each located range
    expand_context: bool = False     # also show the source of repo symbols the code (and test failures) mention
    max_context_chars: int = 24_000  # cap on code shown to the patch generator
    trace_dir: str = "traces"


PRESETS: dict[str, AgentConfig] = {
    # LLM + basic file search; no AST, no test loop
    "baseline": AgentConfig(name="baseline", use_ast=False, use_test_loop=False, pr_mode="off"),
    # BM25 + AST call graph; no test loop
    "ablation1": AgentConfig(name="ablation1", use_ast=True, use_test_loop=False, pr_mode="off"),
    # ablation1 + source of the repo symbols the located code references (no test loop)
    "ablation2": AgentConfig(name="ablation2", use_ast=True, use_test_loop=False, expand_context=True,
                             pr_mode="off"),
    # BM25 + AST + Docker sandbox test loop (+ PR)
    "full": AgentConfig(name="full"),
    # full + context expansion (also adds code mentioned in failing test output on every retry)
    "full_ctx": AgentConfig(name="full_ctx", expand_context=True),
}
