"""A bounded tool-use loop: the model may call tools, sees their results, and finishes with plain text."""
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .llm import LLM
from .types import Step, Usage


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON schema of the arguments
    fn: Callable[..., Awaitable[str]]

    def spec(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


@dataclass
class LoopResult:
    text: str
    steps: list[Step] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


def _args_preview(args: dict) -> str:
    return json.dumps(args, ensure_ascii=False)[:160]


async def run_loop(llm: LLM, system: str, user: str, tools: list[Tool], *, max_steps: int = 4, timeout: float = 30.0) -> LoopResult:
    """Run until the model answers without calling a tool, or `max_steps` model calls have been made.
    Tool failures are reported back to the model as text instead of aborting the loop."""
    by_name = {t.name: t for t in tools}
    specs = [t.spec() for t in tools] or None
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    out = LoopResult("")
    for turn in range(max_steps):
        last_turn = turn == max_steps - 1
        started = time.perf_counter()
        # On the final turn withhold the tools so the model must answer with what it has gathered.
        res = await llm.chat(messages, None if last_turn else specs, timeout=timeout)
        out.usage.add(Usage(llm_calls=1, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens))
        out.steps.append(Step(kind="llm", name="chat", detail=(res.content[:120] or f"{len(res.tool_calls)} tool call(s)"),
                              ms=round((time.perf_counter() - started) * 1000, 1)))
        if not res.tool_calls or last_turn:
            out.text = res.content
            return out
        messages.append({"role": "assistant", "content": res.content,
                         "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in res.tool_calls]})
        for call in res.tool_calls:
            started = time.perf_counter()
            tool = by_name.get(call.name)
            try:
                result = await tool.fn(**call.arguments) if tool else f"error: unknown tool {call.name!r}"
            except TypeError as exc:
                result = f"error: bad arguments for {call.name}: {exc}"
            except Exception as exc:  # a failing tool must not kill the agent
                result = f"error: {call.name} failed ({type(exc).__name__})"
            out.steps.append(Step(kind="tool", name=call.name, detail=_args_preview(call.arguments),
                                  ms=round((time.perf_counter() - started) * 1000, 1)))
            messages.append({"role": "tool", "tool_name": call.name, "content": result})
    return out
