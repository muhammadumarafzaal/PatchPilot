"""edit: apply small exact-match replacements; never the repro test or protected paths."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.core import RunContext, tool_loop
from patchpilot.agent.nodes.common import issue_message, loop_stop, not_repro, system
from patchpilot.agent.state import RunState

TOOLS = ["list_files", "search_code", "find_symbol", "read_file", "replace_in_file", "create_file",
         "run_command", "run_tests", "git_diff"]  # fmt: skip


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    attempt = state.get("attempt", 0) + 1
    ctx.log.event("attempt_started", attempt=attempt)
    repro = state.get("repro_test") or {}
    feedback = None
    if attempt > 1:
        tr = state.get("test_results") or {}
        feedback = (
            f"Attempt {attempt - 1} failed. Verification: {tr.get('reason', 'n/a')}\n"
            + (
                f"Reviewer findings: {'; '.join(state.get('review_findings') or [])}\n"
                if state.get("review_findings")
                else ""
            )
            + (f"Diagnosis:\n{state.get('diagnosis')}\n" if state.get("diagnosis") else "")
            + f"Current diff:\n{state.get('diff') or '(none)'}"
        )
    messages = [
        system("edit"),
        issue_message(
            state,
            ("Plan", state.get("plan")),
            ("Relevant files", "\n".join(state.get("relevant_files") or [])),
            ("Reproduction test (test_patchpilot_repro.py, read-only)", repro.get("content") or "(none: the bug could not be reproduced)"),
            ("Previous attempt", feedback),
        ),
    ]  # fmt: skip
    loop = tool_loop(ctx, messages, TOOLS, node="edit", max_steps=20, write_guard=not_repro)
    return {"attempt": attempt, "review_findings": [], **loop_stop(loop.reason, loop.summary)}
