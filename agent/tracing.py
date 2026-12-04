"""Token / latency metrics and a JSONL step trace for evaluation."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator


def _short(obj: Any, limit: int = 1500) -> str:
    text = obj if isinstance(obj, str) else json.dumps(obj, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"...[+{len(text) - limit} chars]"


@dataclass
class Metrics:
    """Aggregated numbers for one run (what benchmark.py reads)."""

    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    total_seconds: float = 0.0
    phase_seconds: dict[str, float] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "llm_calls": self.llm_calls,
            "tool_calls": self.tool_calls,
            "total_seconds": round(self.total_seconds, 3),
            "phase_seconds": {k: round(v, 3) for k, v in self.phase_seconds.items()},
        }


class Tracer:
    """Append-only event log; writes one JSON line per event if trace_dir is set."""

    def __init__(self, run_id: str, trace_dir: str | None = None) -> None:
        self.run_id = run_id
        self.events: list[dict[str, Any]] = []
        self._t0 = time.perf_counter()
        self.path: Path | None = None
        if trace_dir:
            Path(trace_dir).mkdir(parents=True, exist_ok=True)
            self.path = Path(trace_dir) / f"{run_id}.jsonl"

    def log(self, kind: str, name: str, *, data: Any = None, seconds: float | None = None, **extra: Any) -> None:
        event: dict[str, Any] = {
            "t": round(time.perf_counter() - self._t0, 3),
            "kind": kind,
            "name": name,
        }
        if seconds is not None:
            event["seconds"] = round(seconds, 3)
        event.update(extra)
        if data is not None:
            event["data"] = _short(data)
        self.events.append(event)
        if self.path:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    @contextmanager
    def phase(self, name: str, metrics: Metrics) -> Iterator[None]:
        start = time.perf_counter()
        self.log("phase_start", name)
        try:
            yield
        finally:
            dt = time.perf_counter() - start
            metrics.phase_seconds[name] = metrics.phase_seconds.get(name, 0.0) + dt
            self.log("phase_end", name, seconds=dt)
