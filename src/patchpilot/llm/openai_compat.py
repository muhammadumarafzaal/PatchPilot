"""OpenAI-compatible chat completions client (Groq, Gemini, OpenAI, vLLM, ...)."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from patchpilot.config import LLMConfig, ProviderConfig
from patchpilot.llm.base import LLMError, LLMResponse, Message, ToolCall, Usage


class OpenAICompatModel:
    def __init__(
        self,
        provider: ProviderConfig,
        llm: LLMConfig,
        client: httpx.Client | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self.provider = provider
        self.llm = llm
        self.name = f"{provider.name}:{provider.model}"
        self._client = client or httpx.Client(timeout=llm.request_timeout_seconds)
        self._sleep = sleep

    def cost(self, usage: Usage) -> float:
        p = self.provider
        return (
            usage.prompt_tokens * p.input_cost_per_mtok
            + usage.completion_tokens * p.output_cost_per_mtok
        ) / 1e6

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse:
        key = self.provider.api_key
        if not key:
            raise LLMError(f"{self.provider.api_key_env} is not set", retryable=False)
        body: dict[str, Any] = {
            "model": self.provider.model,
            "messages": [self._wire(m) for m in messages],
            "temperature": self.llm.temperature,
            "max_completion_tokens": self.llm.max_output_tokens,
            **self.provider.extra_body,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice
        url = self.provider.base_url.rstrip("/") + "/chat/completions"
        last: LLMError | None = None
        for attempt in range(self.llm.max_request_retries + 1):
            try:
                resp = self._client.post(url, json=body, headers={"Authorization": f"Bearer {key}"})
            except httpx.HTTPError as e:
                last = LLMError(f"{self.name}: {type(e).__name__}", retryable=True)
                self._sleep(min(2**attempt, 10))
                continue
            if resp.status_code == 200:
                return self._parse(resp.json())
            text = resp.text[:500]
            retryable = resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500
            # Groq returns 400 "tool_use_failed" when the model emits a malformed tool call.
            if resp.status_code == 400 and "tool_use_failed" in text:
                retryable = True
            last = LLMError(
                f"{self.name}: HTTP {resp.status_code}: {text}", retryable, resp.status_code
            )
            if not retryable:
                raise last
            # Per-minute token windows need longer waits than a quick exponential backoff.
            wait = _retry_after(resp) or min(5 * 2**attempt, 60)
            if wait > self.llm.max_retry_wait_seconds:  # long windows: let the fallback take over
                raise last
            self._sleep(wait)
        assert last is not None
        raise last

    def _wire(self, m: Message) -> dict[str, Any]:
        """Provider-specific tool-call fields go back only to the provider that made them."""
        msg = m.to_wire()
        if not m.tool_calls:
            return msg
        calls = []
        for tc in m.tool_calls:
            wire = tc.to_wire()
            if tc.extra.get("_provider") != self.provider.name:
                for key in tc.extra:
                    wire.pop(key, None)
                if self.provider.thought_signature_fallback:
                    sig = self.provider.thought_signature_fallback
                    wire["extra_content"] = {"google": {"thought_signature": sig}}
            calls.append(wire)
        msg["tool_calls"] = calls
        return msg

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{self.name}: malformed response", retryable=True) from e
        calls = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            extra = {k: v for k, v in tc.items() if k not in ("id", "type", "function", "index")}
            extra["_provider"] = self.provider.name
            calls.append(
                ToolCall(
                    tc.get("id") or f"call_{i}",
                    fn.get("name", ""),
                    fn.get("arguments") or "{}",
                    extra,
                )
            )
        u = data.get("usage") or {}
        usage = Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
        message = Message("assistant", msg.get("content"), calls)
        return LLMResponse(
            message,
            usage,
            self.provider.model,
            self.provider.name,
            self.cost(usage),
            choice.get("finish_reason"),
        )


def _retry_after(resp: httpx.Response) -> float | None:
    """Seconds to wait, from the Retry-After header or a Gemini ``retryDelay`` in the body."""
    value = resp.headers.get("retry-after")
    if value:
        try:
            return float(value)
        except ValueError:
            pass
    m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"|retry in (\d+(?:\.\d+)?)s', resp.text)
    if m:
        return float(m.group(1) or m.group(2)) + 1
    return None
