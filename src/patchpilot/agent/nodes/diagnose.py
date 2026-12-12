"""diagnose: turn the failure log into a short hypothesis for the next edit."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.core import RunContext
from patchpilot.agent.nodes.common import issue_message, llm_once, system
from patchpilot.agent.state import RunState


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    tr = state.get("test_results") or {}
    messages = [system("diagnose"), issue_message(
        state,
        ("Plan", state.get("plan")),
        ("Failed verification", f"{tr.get('reason')}\n\n{tr.get('excerpt', '')}"),
        ("Diff that failed", state.get("diff") or "(no changes)"),
    )]  # fmt: skip
    text, stop = llm_once(ctx, "diagnose", messages)
    if stop:
        return {"stop_reason": stop}
    return {"diagnosis": (text or "").strip()[:1500]}
