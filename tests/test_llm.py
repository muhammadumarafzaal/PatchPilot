import json

import httpx
import pytest

from patchpilot.config import LLMConfig, ProviderConfig
from patchpilot.llm.base import LLMError, Message
from patchpilot.llm.fallback import FallbackModel, build_model
from patchpilot.llm.openai_compat import OpenAICompatModel

OK = {
    "choices": [
        {
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": '{"path": "a.py"}'},
                        "extra_content": {"google": {"thought_signature": "sig"}},
                    }
                ],
            },
        }
    ],
    "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
}


def provider(name: str = "p1", env: str = "P1_KEY") -> ProviderConfig:
    return ProviderConfig(
        name=name,
        base_url="https://x.test/v1",
        model="m",
        api_key_env=env,
        input_cost_per_mtok=1.0,
        output_cost_per_mtok=2.0,
    )


def make(handler, name: str = "p1", env: str = "P1_KEY") -> OpenAICompatModel:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatModel(
        provider(name, env), LLMConfig(max_request_retries=2), client, sleep=lambda s: None
    )


def test_parses_tool_calls_usage_and_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=OK)

    resp = make(handler).complete([Message("user", "hi")], tools=[{"type": "function"}])
    assert seen["auth"] == "Bearer k" and seen["body"]["tool_choice"] == "auto"
    tc = resp.message.tool_calls[0]
    assert (tc.name, json.loads(tc.arguments)) == ("read_file", {"path": "a.py"})
    assert tc.to_wire()["extra_content"]["google"]["thought_signature"] == "sig"  # echoed back
    assert resp.usage.total == 1500 and resp.cost_usd == pytest.approx(0.002)


def test_retries_429_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return (
            httpx.Response(429, headers={"retry-after": "1"})
            if len(calls) < 3
            else httpx.Response(200, json=OK)
        )

    make(handler).complete([Message("user", "hi")])
    assert len(calls) == 3


def test_non_retryable_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    with pytest.raises(LLMError) as e:
        make(lambda r: httpx.Response(400, text="bad request")).complete([Message("user", "hi")])
    assert not e.value.retryable


def test_fallback_and_demotion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    monkeypatch.setenv("P2_KEY", "k")
    a = make(lambda r: httpx.Response(503), "a", "P1_KEY")
    b = make(lambda r: httpx.Response(200, json=OK), "b", "P2_KEY")
    fb = FallbackModel([a, b])
    assert fb.complete([Message("user", "hi")]).provider == "b"
    assert fb.models[0] is b  # failing provider demoted


def test_missing_key_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("P1_KEY", raising=False)
    monkeypatch.setenv("P2_KEY", "k")
    a = make(lambda r: httpx.Response(200, json=OK), "a", "P1_KEY")
    b = make(lambda r: httpx.Response(200, json=OK), "b", "P2_KEY")
    assert FallbackModel([a, b]).complete([Message("user", "hi")]).provider == "b"


def test_build_model_requires_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("P1_KEY", raising=False)
    with pytest.raises(LLMError, match="no LLM API key"):
        build_model(LLMConfig(providers=[provider()]))


def test_foreign_tool_calls_get_dummy_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=OK)

    gem = make(handler, "gemini")
    gem.provider.thought_signature_fallback = "skip_thought_signature_validator"
    other = make(handler, "groq")
    first = other.complete([Message("user", "hi")]).message  # made by "groq", carries extra_content
    gem.complete([Message("user", "hi"), first])
    sent = bodies[-1]["messages"][1]["tool_calls"][0]
    assert (
        sent["extra_content"]["google"]["thought_signature"] == "skip_thought_signature_validator"
    )
    assert "_provider" not in json.dumps(bodies[-1])
    # Groq gets its own call back unchanged, minus private keys.
    other.complete([Message("user", "hi"), first])
    assert (
        bodies[-1]["messages"][1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
        == "sig"
    )


def test_retry_delay_from_gemini_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P1_KEY", "k")
    waits: list[float] = []
    calls = []
    body = '[{"error": {"code": 429, "details": [{"retryDelay": "38s"}]}}]'

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text=body) if len(calls) == 1 else httpx.Response(200, json=OK)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    model = OpenAICompatModel(provider(), LLMConfig(), client, sleep=waits.append)
    model.complete([Message("user", "hi")])
    assert waits == [39.0]
