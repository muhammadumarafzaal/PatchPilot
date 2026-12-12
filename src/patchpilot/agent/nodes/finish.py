"""human_approval, open_pr and the two report nodes."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from patchpilot.agent.core import RunContext, write_report
from patchpilot.agent.state import RunState


def human_approval(state: RunState, ctx: RunContext) -> dict[str, Any]:
    """Pause with interrupt() and wait for a decision. Never continues without an answer."""
    if ctx.auto_approve:
        decision: Any = {"approved": True, "by": "auto (eval)"}
    else:
        ctx.log.event("awaiting_approval", diff=state.get("diff", "")[:20000],
                      test_results=state.get("test_results"))  # fmt: skip
        decision = interrupt({
            "run_id": state["run_id"],
            "plan": state.get("plan"),
            "diff": state.get("diff"),
            "test_results": state.get("test_results"),
            "reproduced": (state.get("repro_test") or {}).get("reproduced"),
        })  # fmt: skip
    if not isinstance(decision, dict) or "approved" not in decision:
        decision = {"approved": False, "comment": f"invalid approval payload: {decision!r}"}
    approved = bool(decision["approved"])
    ctx.log.event(
        "approval", approved=approved, by=decision.get("by"), comment=decision.get("comment")
    )
    return {"approval": decision, "status": "approved" if approved else "rejected"}


def open_pr(state: RunState, ctx: RunContext) -> dict[str, Any]:
    """Push a branch and open a draft PR. Idempotent: does nothing if a PR is recorded."""
    if state.get("pr_url"):
        return {}
    if ctx.pr_opener is None or not (state.get("github") or {}).get("repo"):
        ctx.log.event("open_pr_skipped", reason="no GitHub target configured")
        return {
            "status": "approved",
            "message": "Approved. No GitHub target configured; the patch is in final.diff.",
        }
    url = ctx.pr_opener(dict(state))
    ctx.log.event("pr_opened", url=url)
    return {"pr_url": url, "status": "pr_opened", "message": f"Draft PR opened: {url}"}


def result_of(state: RunState, ctx: RunContext, status: str, message: str) -> dict[str, Any]:
    repro = state.get("repro_test") or {}
    return {
        "run_id": ctx.run_id, "mode": "planner_reviewer", "status": status, "message": message,
        "attempts": state.get("attempt", 0), "reproduced": repro.get("reproduced"),
        "budget": ctx.budget.snapshot(), "verification": state.get("test_results"),
        "model": ctx.model.name, "base_commit": ctx.ws.base_commit, "plan": state.get("plan"),
        "review_findings": state.get("review_findings"), "pr_url": state.get("pr_url"),
    }  # fmt: skip


def report_success(state: RunState, ctx: RunContext) -> dict[str, Any]:
    status = state.get("status", "approved")
    if status == "rejected":
        message = "Rejected by the reviewer at the approval step. Nothing was pushed."
        comment = (state.get("approval") or {}).get("comment")
        if comment:
            message += f" Comment: {comment}"
    else:
        message = state.get("message") or "Fix verified by tests, reviewed and approved."
    write_report(ctx, result_of(state, ctx, status, message), state.get("diff", ""))
    return {"status": status, "message": message}


def report_failure(state: RunState, ctx: RunContext) -> dict[str, Any]:
    tr = state.get("test_results") or {}
    limits = ctx.settings.limits
    if state.get("stop_reason"):
        status, message = (
            ("error" if "LLM error" in state.get("stop_reason", "") else "failed"),
            f"Stopped: {state.get('stop_reason')}",
        )
    elif state.get("review_findings"):
        status = "failed"
        message = (f"Gave up after {state.get('attempt')} attempts ({limits.max_retries} retries). "
                   f"Reviewer: {'; '.join(state.get('review_findings') or [])}")  # fmt: skip
    else:
        status = "failed"
        message = (f"Gave up after {state.get('attempt')} attempts ({limits.max_retries} retries). "
                   f"Last failure: {tr.get('reason', 'n/a')}")  # fmt: skip
    write_report(ctx, result_of(state, ctx, status, message), state.get("diff", ""))
    return {"status": status, "message": message}
