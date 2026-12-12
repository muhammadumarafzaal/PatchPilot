"""Helpers shared by graph nodes."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.budget import BudgetExceeded
from patchpilot.agent.core import REPRO_PATH, RunContext, prompt
from patchpilot.agent.state import RunState
from patchpilot.llm.base import LLMError, Message


def system(name: str) -> Message:
    return Message("system", prompt(name).replace("{rules}", prompt("rules")))


def issue_message(state: RunState, *sections: tuple[str, str | None]) -> Message:
    """The untrusted issue plus trusted context from earlier nodes."""
    from patchpilot.agent.core import Issue

    parts = [Issue(**state["issue"]).as_prompt()]
    for title, body in sections:
        if body:
            parts.append(f"## {title}\n{body.strip()}")
    return Message("user", "\n\n".join(parts))


def llm_once(ctx: RunContext, node: str, messages: list[Message]) -> tuple[str | None, str | None]:
    """One tool-less call. Returns (text, stop_reason)."""
    try:
        ctx.budget.check()
        resp = ctx.model.complete(messages)
    except BudgetExceeded as e:
        return None, str(e)
    except LLMError as e:
        ctx.log.event("llm_error", node=node, error=str(e))
        return None, f"LLM error: {e}"
    ctx.budget.charge(resp)
    text = resp.message.content or ""
    ctx.log.event("llm_call", node=node, provider=resp.provider, model=resp.model, tokens=resp.usage.total,
                  cost_usd=round(resp.cost_usd, 6), content=text[:3000], tool_calls=[], budget=ctx.budget.snapshot())  # fmt: skip
    return text, None


def loop_stop(reason: str, summary: str) -> dict[str, Any]:
    if reason == "llm_error":
        return {"stop_reason": f"LLM error: {summary}"}
    if reason == "budget":
        return {"stop_reason": summary or reason}
    return {}


def only_repro(tool: str, args: dict[str, Any]) -> str | None:
    if str(args.get("path", "")).replace("\\", "/").lstrip("./") != REPRO_PATH:
        return f"in this step you may only write {REPRO_PATH}"
    return None


def not_repro(tool: str, args: dict[str, Any]) -> str | None:
    if str(args.get("path", "")).replace("\\", "/").lstrip("./") == REPRO_PATH:
        return f"{REPRO_PATH} is fixed by the reproduce step and may not be changed"
    return None
