"""Thin async LLM wrapper (Anthropic). Swap this file to use another provider."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMResponse:
    text: str
    blocks: list[dict[str, Any]]      # text / tool_use blocks, ready to append to `messages`
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    seconds: float

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        return [b for b in self.blocks if b["type"] == "tool_use"]


class AnthropicLLM:
    """Async Anthropic Messages API client with usage + latency accounting."""

    def __init__(self, model: str, max_tokens: int = 4096) -> None:
        import anthropic  # imported lazily so the package imports without the SDK

        self._client = anthropic.AsyncAnthropic(max_retries=5)  # backoff on 429/529
        self.model = model
        self.max_tokens = max_tokens
        temp = os.environ.get("LLM_TEMPERATURE")  # set to 0 for reproducible evals
        self.temperature = float(temp) if temp else None

    async def chat(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "system": system,
            "messages": messages,
        }
        if tools:
            kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature

        start = time.perf_counter()
        resp = await self._client.messages.create(**kwargs)
        seconds = time.perf_counter() - start

        blocks: list[dict[str, Any]] = []
        texts: list[str] = []
        for b in resp.content:
            if b.type == "text":
                blocks.append({"type": "text", "text": b.text})
                texts.append(b.text)
            elif b.type == "tool_use":
                blocks.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
        return LLMResponse(
            text="\n".join(texts),
            blocks=blocks,
            stop_reason=resp.stop_reason,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            seconds=seconds,
        )
