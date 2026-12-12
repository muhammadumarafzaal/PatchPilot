"""Fallback across providers, and model construction from config."""

from __future__ import annotations

from typing import Any

from patchpilot.config import LLMConfig
from patchpilot.llm.base import ChatModel, LLMError, LLMResponse, Message


class FallbackModel:
    """Try each model in order. A retryable error (or missing key) moves to the next one.

    After a provider fails, it stays demoted for the rest of the run so every step does not
    pay the same rate-limit wait again.
    """

    def __init__(self, models: list[ChatModel]) -> None:
        if not models:
            raise ValueError("at least one model is required")
        self.models = list(models)
        self.name = " -> ".join(m.name for m in models)
        self.errors: list[str] = []

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        failures: list[str] = []
        for i, model in enumerate(list(self.models)):
            try:
                resp = model.complete(messages, tools, tool_choice)
            except LLMError as e:
                failures.append(str(e))
                self.errors.append(str(e))
                if not e.retryable and e.status not in (None, 401, 403, 404):
                    raise
                continue
            if i > 0:  # demote the failing providers
                self.models = self.models[i:] + self.models[:i]
            return resp
        raise LLMError("all providers failed: " + " | ".join(failures), retryable=False)


def build_model(llm: LLMConfig) -> ChatModel:
    from patchpilot.llm.openai_compat import OpenAICompatModel

    models: list[ChatModel] = [OpenAICompatModel(p, llm) for p in llm.providers if p.api_key]
    if not models:
        names = ", ".join(p.api_key_env for p in llm.providers)
        raise LLMError(f"no LLM API key found; set one of: {names}", retryable=False)
    return models[0] if len(models) == 1 else FallbackModel(models)
