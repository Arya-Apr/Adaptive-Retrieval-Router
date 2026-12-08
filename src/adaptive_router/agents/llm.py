"""LLM access for the agents: one small interface, an Ollama client, and a scripted stub for tests."""
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from ..config import settings


class LLMUnavailable(Exception):
    """The model could not be reached, timed out, or returned something unusable."""


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLM:
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, schema: dict | None = None,
                   timeout: float = 30.0, max_tokens: int | None = None) -> ChatResult:
        raise NotImplementedError


_THINK = re.compile(r"<think>.*?</think>", re.S)


class OllamaLLM(LLM):
    def __init__(self, base_url: str | None = None, model: str | None = None):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model

    async def chat(self, messages, tools=None, schema=None, timeout=30.0, max_tokens=None) -> ChatResult:
        body = {"model": self.model, "messages": messages, "stream": False, "think": False, "keep_alive": settings.ollama_keep_alive,
                "options": {"temperature": 0, "seed": 7, "num_ctx": 8192}}
        if max_tokens:
            body["options"]["num_predict"] = max_tokens  # cap generation: expert answers are 3 to 4 sentences
        if tools:
            body["tools"] = tools
        if schema:
            body["format"] = schema
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=body)
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMUnavailable(f"{type(exc).__name__}: {exc}") from exc
        message = data.get("message") or {}
        calls = [ToolCall(c["function"]["name"], c["function"].get("arguments") or {}) for c in message.get("tool_calls") or []]
        return ChatResult(_THINK.sub("", message.get("content") or "").strip(), calls,
                          int(data.get("prompt_eval_count") or 0), int(data.get("eval_count") or 0))


class StubLLM(LLM):
    """Deterministic stand-in. `handler(messages, tools, schema)` returns a ChatResult (or raises LLMUnavailable)."""
    def __init__(self, handler: Callable[[list[dict], list[dict] | None, dict | None], ChatResult] | None = None):
        self.handler = handler or (lambda m, t, s: ChatResult("stub"))
        self.calls: list[list[dict]] = []

    async def chat(self, messages, tools=None, schema=None, timeout=30.0, max_tokens=None) -> ChatResult:
        self.calls.append(messages)
        return self.handler(messages, tools, schema)


class DownLLM(LLM):
    """Always fails, to exercise the degradation paths."""
    async def chat(self, *a, **k) -> ChatResult:
        raise LLMUnavailable("model offline")
