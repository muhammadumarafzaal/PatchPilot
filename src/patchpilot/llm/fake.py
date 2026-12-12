"""Deterministic fake model for offline tests."""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Sequence
from typing import Any

from patchpilot.llm.base import LLMResponse, Message, ToolCall, Usage

Step = Message | Callable[[list[Message]], Message]
_ids = itertools.count(1)


def call(name: str, _id: str | None = None, **arguments: Any) -> ToolCall:
    return ToolCall(_id or f"call_{next(_ids)}", name, json.dumps(arguments))


def tools(*calls: ToolCall, content: str | None = None) -> Message:
    return Message("assistant", content, list(calls))


def say(content: str) -> Message:
    return Message("assistant", content)


class FakeModel:
    """Replays a script. Each step is a message or a function of the conversation so far.
    When the script runs out, ``default`` (if set) is repeated, otherwise it raises."""

    def __init__(
        self,
        script: Sequence[Step] = (),
        default: Step | None = None,
        tokens_per_call: tuple[int, int] = (100, 20),
        cost_per_call: float = 0.0,
        name: str = "fake",
    ) -> None:
        self.script = list(script)
        self.default = default
        self.tokens_per_call = tokens_per_call
        self.cost_per_call = cost_per_call
        self.name = name
        self.calls: list[list[Message]] = []

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        self.calls.append(list(messages))
        if self.script:
            step = self.script.pop(0)
        elif self.default is not None:
            step = self.default
        else:
            raise AssertionError("FakeModel script exhausted")
        msg = step(messages) if callable(step) else step
        msg = Message(msg.role, msg.content, list(msg.tool_calls))
        p, c = self.tokens_per_call
        return LLMResponse(msg, Usage(p, c), "fake", "fake", self.cost_per_call, "stop")
