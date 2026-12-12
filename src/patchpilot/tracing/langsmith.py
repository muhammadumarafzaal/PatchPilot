"""Optional LangSmith tracing. On when LANGSMITH_TRACING=true and LANGSMITH_API_KEY is set.

LangGraph traces its own graph and node runs through LangSmith automatically when these
variables are set. PatchPilot's LLM calls do not go through LangChain, so the model is
wrapped here to show up as ``llm`` runs nested under the node that made them. Inputs and
outputs are redacted before they are sent.
"""

from __future__ import annotations

import os
from typing import Any

from patchpilot.llm.base import ChatModel, LLMResponse, Message
from patchpilot.safety.redact import redact


def enabled() -> bool:
    return os.environ.get("LANGSMITH_TRACING", "").lower() == "true" and bool(
        os.environ.get("LANGSMITH_API_KEY")
    )


class TracedModel:
    def __init__(self, inner: ChatModel) -> None:
        from langsmith import traceable

        self.inner = inner
        self.name = inner.name
        self._traced = traceable(
            run_type="llm",
            name="chat",
            process_inputs=lambda inputs: {
                "messages": [redact(str(m.to_wire())) for m in inputs.get("messages", [])]
            },
            process_outputs=_outputs,
        )(self._call)

    @property
    def errors(self) -> list[str]:
        return getattr(self.inner, "errors", [])

    def _call(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        return self.inner.complete(messages, tools, tool_choice)

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        return self._traced(messages, tools, tool_choice)


def _outputs(resp: Any) -> dict[str, Any]:
    if not isinstance(resp, LLMResponse):
        return {"output": redact(str(resp))}
    return {
        "content": redact(resp.message.content or ""),
        "tool_calls": [redact(f"{c.name}({c.arguments})") for c in resp.message.tool_calls],
        "usage_metadata": {"input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens,
                           "total_tokens": resp.usage.total},
        "provider": resp.provider, "model": resp.model, "cost_usd": resp.cost_usd,
    }  # fmt: skip


def maybe_trace(model: ChatModel) -> ChatModel:
    return TracedModel(model) if enabled() else model
