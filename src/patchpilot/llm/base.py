"""Provider-neutral chat types (OpenAI wire format) and the model protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text, exactly as the model produced it
    extra: dict[str, Any] = field(default_factory=dict)  # provider fields to echo back

    def to_wire(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
            **{k: v for k, v in self.extra.items() if not k.startswith("_")},
        }


@dataclass
class Message:
    role: str  # system | user | assistant | tool
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None

    def to_wire(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            msg["tool_calls"] = [tc.to_wire() for tc in self.tool_calls]
        if self.tool_call_id:
            msg["tool_call_id"] = self.tool_call_id
        if self.name and self.role == "tool":
            msg["name"] = self.name
        return msg

    def to_dict(self) -> dict[str, Any]:
        return self.to_wire()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Message:
        calls = []
        for tc in d.get("tool_calls") or []:
            extra = {k: v for k, v in tc.items() if k not in ("id", "type", "function")}
            calls.append(
                ToolCall(tc["id"], tc["function"]["name"], tc["function"]["arguments"], extra)
            )
        return cls(d["role"], d.get("content"), calls, d.get("tool_call_id"), d.get("name"))


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class LLMResponse:
    message: Message
    usage: Usage
    model: str
    provider: str
    cost_usd: float = 0.0
    finish_reason: str | None = None


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = True, status: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class ChatModel(Protocol):
    name: str

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> LLMResponse: ...
