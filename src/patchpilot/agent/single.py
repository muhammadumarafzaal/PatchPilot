"""`single` mode: one tool-using agent loop, verified by the harness, retried on failure."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.core import (
    RunContext,
    check_reproduces,
    prompt,
    tool_loop,
    verify,
    write_report,
)
from patchpilot.llm.base import Message
from patchpilot.tools.registry import TOOLS


def system_prompt() -> str:
    return prompt("single").replace("{rules}", prompt("rules"))


def run_single(ctx: RunContext) -> dict[str, Any]:
    limits = ctx.settings.limits
    messages = [Message("system", system_prompt()), Message("user", ctx.issue.as_prompt())]
    tool_names = list(TOOLS)
    attempt = 0
    last_diff: str | None = None
    verification = None
    message = ""
    status = "failed"
    while True:
        attempt += 1
        ctx.log.event("attempt_started", attempt=attempt)
        loop = tool_loop(ctx, messages, tool_names, node="agent")
        stopped = loop.reason in ("budget", "llm_error")
        verification = verify(ctx, attempt)
        if verification.passed:
            status = "succeeded"
            message = loop.summary or "Fix verified by tests."
            if stopped:
                message = f"Fix verified by tests, but the agent stopped early: {loop.summary}"
            break
        if stopped:
            message = f"Stopped: {loop.summary}"
            status = "error" if loop.reason == "llm_error" else "failed"
            break
        if attempt > limits.max_retries:
            message = f"Gave up after {attempt} attempts ({limits.max_retries} retries). Last failure: {verification.reason}"
            break
        same = last_diff is not None and verification.diff == last_diff
        last_diff = verification.diff
        feedback = (
            f"Verification failed (attempt {attempt} of {limits.max_retries + 1}): {verification.reason}\n"
            + (
                "Your patch is identical to the previous failed attempt; try a different approach.\n"
                if same
                else ""
            )
            + f"\nTest output excerpt:\n{verification.excerpt}\n\n"
            "Diagnose the cause, fix it, re-run the tests, then call finish."
        )
        messages.append(Message("user", feedback))
    reproduced = check_reproduces(ctx)
    result = {
        "run_id": ctx.run_id,
        "mode": "single",
        "status": status,
        "message": message,
        "attempts": attempt,
        "reproduced": reproduced,
        "budget": ctx.budget.snapshot(),
        "verification": verification.to_dict() if verification else None,
        "model": ctx.model.name,
        "base_commit": ctx.ws.base_commit,
    }
    write_report(ctx, result, verification.diff if verification else "")
    return result
