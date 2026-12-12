"""plan: state the suspected cause and the change. No edits, no tools."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.core import RunContext
from patchpilot.agent.nodes.common import issue_message, llm_once, system
from patchpilot.agent.state import RunState


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    messages = [
        system("plan"),
        issue_message(state, ("Explorer findings", state.get("explore_summary"))),
    ]
    text, stop = llm_once(ctx, "plan", messages)
    if stop:
        return {"stop_reason": stop}
    return {"plan": text or "(no plan)"}
