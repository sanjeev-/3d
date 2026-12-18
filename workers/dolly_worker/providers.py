"""Agent providers. Each runs a task with a set of tools and returns a final summary plus usage.

- ClaudeProvider: the Anthropic SDK's Tool Runner (claude-opus-5-5, adaptive thinking, server-side refusal fallbacks).
- ScriptedProvider: calls the tools in a fixed order. For tests and for exercising the pipeline without an API key.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, List, Optional

# USD per million tokens (claude-opus-5-5), for the job's cost display and cap
PRICES = {"claude-opus-5-5": (4.00, 20.00)}


@dataclass
class AgentResult:
    summary: str
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    stopped: Optional[str] = None          # why it stopped early, if it did
    transcript: List[str] = field(default_factory=list)


class CostCapReached(Exception):
    pass


class ClaudeProvider:
    name = "claude"

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "high", max_turns: int = 30, cost_cap_usd: float = 3.0):
        self.model, self.effort, self.max_turns, self.cost_cap = model, effort, max_turns, cost_cap_usd

    def run(self, system: str, task: str, tools: list, on_turn: Callable[[AgentResult], None]) -> AgentResult:
        import anthropic
        client = anthropic.Anthropic()                    # ANTHROPIC_API_KEY from the Modal secret
        pin, pout = PRICES.get(self.model, (4.0, 20.0))
        res = AgentResult(summary="")
        runner = client.beta.messages.tool_runner(
            model=self.model,
            max_tokens=16000,
            system=system,
            tools=tools,
            messages=[{"role": "user", "content": task}],
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
            max_iterations=self.max_turns,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                            # a refused request is retried on a fallback model
        )
        last = None
        for message in runner:
            last = message
            res.turns += 1
            res.input_tokens += message.usage.input_tokens or 0
            res.output_tokens += message.usage.output_tokens or 0
            res.cost_usd = res.input_tokens / 1e6 * pin + res.output_tokens / 1e6 * pout
            text = " ".join(b.text for b in message.content if b.type == "text").strip()
            if text:
                res.transcript.append(text)
            on_turn(res)
            if res.cost_usd >= self.cost_cap:
                res.stopped = f"cost cap of ${self.cost_cap:.2f} reached"
                break
        if last is not None and last.stop_reason == "refusal":
            res.stopped = "the model declined this request"
        elif last is not None and last.stop_reason == "max_tokens":
            res.stopped = "the reply hit its length limit"
        elif res.turns >= self.max_turns and res.stopped is None:
            res.stopped = f"turn limit of {self.max_turns} reached"
        res.summary = res.transcript[-1] if res.transcript else ""
        return res


class ScriptedProvider:
    """steps: [(tool_name, {args}), ...]; the final summary is ``summary``."""
    name = "scripted"

    def __init__(self, steps: list, summary: str = "Scripted run finished."):
        self.steps, self.final = steps, summary

    def run(self, system: str, task: str, tools: list, on_turn: Callable[[AgentResult], None]) -> AgentResult:
        by_name = {t.name: t for t in tools}
        res = AgentResult(summary=self.final)
        for name, args in self.steps:
            out = by_name[name].call(args)
            res.turns += 1
            res.transcript.append(f"{name}: {out if isinstance(out, str) else '[image]'}"[:500])
            on_turn(res)
        return res


def provider_from(spec: dict):
    kind = (spec or {}).get("kind", "claude")
    if kind == "scripted":
        return ScriptedProvider(spec.get("steps", []), spec.get("summary", "Scripted run finished."))
    if kind == "claude":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("No Anthropic API key: add the dolly-anthropic Modal secret (see the Jobs view help).")
        return ClaudeProvider(model=spec.get("model", "claude-opus-5-5"), effort=spec.get("effort", "high"),
                              max_turns=int(spec.get("max_turns", 30)), cost_cap_usd=float(spec.get("cost_cap_usd", 3.0)))
    raise ValueError(f"unknown provider {kind!r}")
