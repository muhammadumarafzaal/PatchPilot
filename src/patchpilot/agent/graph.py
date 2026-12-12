"""`planner_reviewer` mode as a LangGraph state machine with checkpointing and an
approval interrupt.

intake -> explore -> plan -> reproduce -> edit -> test
test fail   -> diagnose -> edit        (while retries remain)
test fail   -> report_failure          (retries used up)
test pass   -> review
review fail -> edit                    (uses a retry)
review fail -> report_failure          (retries used up)
review pass -> human_approval -> open_pr -> report_success
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from patchpilot.agent.budget import Budget
from patchpilot.agent.core import Issue, RunContext, SandboxFactory
from patchpilot.agent.nodes import diagnose, edit, explore, finish, plan, reproduce, review, test
from patchpilot.agent.state import RunState
from patchpilot.config import Settings
from patchpilot.llm.base import ChatModel
from patchpilot.tools.workspace import Workspace
from patchpilot.tracing.events import RunLogger


@contextmanager
def open_checkpointer(settings: Settings) -> Iterator[BaseCheckpointSaver[Any]]:
    url = settings.checkpoint_url
    if url == "memory":
        from langgraph.checkpoint.memory import InMemorySaver

        yield InMemorySaver()
    elif url.startswith(("postgres://", "postgresql://")):
        from langgraph.checkpoint.postgres import PostgresSaver  # pyright: ignore[reportMissingImports]

        with PostgresSaver.from_conn_string(url) as saver:
            saver.setup()
            yield saver
    else:
        from langgraph.checkpoint.sqlite import SqliteSaver

        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield SqliteSaver(conn)
        finally:
            conn.close()


class CtxHolder:
    ctx: RunContext | None = None


def build_graph(holder: CtxHolder, checkpointer: BaseCheckpointSaver[Any]) -> Any:
    def node(name: str, fn: Callable[[RunState, RunContext], dict[str, Any]]) -> Any:
        def wrapped(state: RunState) -> dict[str, Any]:
            ctx = holder.ctx
            assert ctx is not None, "run context not attached"
            ctx.log.event("node_started", node=name)
            out = fn(state, ctx)
            snap = ctx.budget.snapshot()
            out.update(
                tokens=snap["tokens"],
                cost_usd=snap["cost_usd"],
                steps=snap["steps"],
                elapsed_s=snap["elapsed_s"],
            )
            ctx.log.event("node_finished", node=name, **{k: v for k, v in out.items()
                          if k in ("plan", "relevant_files", "attempt", "diagnosis", "review_findings", "status", "stop_reason")})  # fmt: skip
            return out

        return wrapped

    def intake(state: RunState, ctx: RunContext) -> dict[str, Any]:
        return {"status": "running", "attempt": 0, "failed_diffs": []}

    def retries_left(state: RunState) -> bool:
        assert holder.ctx is not None
        return state.get("attempt", 0) < holder.ctx.settings.limits.max_retries + 1

    def ok(next_node: str) -> Callable[[RunState], str]:
        return lambda s: "report_failure" if s.get("stop_reason") else next_node

    def after_test(s: RunState) -> str:
        if (s.get("test_results") or {}).get("passed"):
            return "review"
        if s.get("stop_reason") or not retries_left(s):
            return "report_failure"
        return "diagnose"

    def after_review(s: RunState) -> str:
        if s.get("stop_reason"):
            return "report_failure"
        if s.get("review_verdict") == "pass":
            return "human_approval"
        return "edit" if retries_left(s) else "report_failure"

    g = StateGraph(RunState)
    g.add_node("intake", node("intake", intake))
    g.add_node("explore", node("explore", explore.run))
    g.add_node("plan", node("plan", plan.run))
    g.add_node("reproduce", node("reproduce", reproduce.run))
    g.add_node("edit", node("edit", edit.run))
    g.add_node("test", node("test", test.run))
    g.add_node("diagnose", node("diagnose", diagnose.run))
    g.add_node("review", node("review", review.run))
    g.add_node("human_approval", node("human_approval", finish.human_approval))
    g.add_node("open_pr", node("open_pr", finish.open_pr))
    g.add_node("report_success", node("report_success", finish.report_success))
    g.add_node("report_failure", node("report_failure", finish.report_failure))
    g.add_edge(START, "intake")
    g.add_edge("intake", "explore")
    g.add_conditional_edges("explore", ok("plan"), ["plan", "report_failure"])
    g.add_conditional_edges("plan", ok("reproduce"), ["reproduce", "report_failure"])
    g.add_conditional_edges("reproduce", ok("edit"), ["edit", "report_failure"])
    g.add_conditional_edges("edit", ok("test"), ["test", "report_failure"])
    g.add_conditional_edges("test", after_test, ["review", "diagnose", "report_failure"])
    g.add_conditional_edges("diagnose", ok("edit"), ["edit", "report_failure"])
    g.add_conditional_edges("review", after_review, ["human_approval", "edit", "report_failure"])
    g.add_conditional_edges(
        "human_approval", lambda s: "open_pr" if s.get("status") == "approved" else "report_success",
        ["open_pr", "report_success"],
    )  # fmt: skip
    g.add_edge("open_pr", "report_success")
    g.add_edge("report_success", END)
    g.add_edge("report_failure", END)
    return g.compile(checkpointer=checkpointer)


def _config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}


TERMINAL = ("approved", "rejected", "pr_opened", "failed", "error")


def _drive(
    graph: Any, ctx: RunContext, inp: Any, config: dict[str, Any] | None = None
) -> dict[str, Any]:
    config = config or _config(ctx.run_id)
    # "sync": each step's checkpoint is on disk before the next step starts, so a killed
    # process loses at most the node that was running.
    graph.invoke(inp, config, durability="sync")
    snap = graph.get_state(_config(ctx.run_id))
    state: RunState = snap.values
    if snap.next:  # paused at the approval interrupt
        return {"run_id": ctx.run_id, "mode": "planner_reviewer", "status": "awaiting_approval",
                "message": "Fix verified and reviewed. Waiting for human approval.",
                "diff": state.get("diff", ""), "attempts": state.get("attempt"),
                "reproduced": (state.get("repro_test") or {}).get("reproduced"),
                "budget": ctx.budget.snapshot(), "verification": state.get("test_results")}  # fmt: skip
    return finish.result_of(state, ctx, state.get("status", "failed"), state.get("message", ""))


def start_graph_run(ctx: RunContext, repo: str) -> dict[str, Any]:
    with open_checkpointer(ctx.settings) as saver:
        holder = CtxHolder()
        holder.ctx = ctx
        graph = build_graph(holder, saver)
        initial: RunState = {
            "run_id": ctx.run_id, "mode": "planner_reviewer", "issue": asdict(ctx.issue), "repo_ref": repo,
            "base_commit": ctx.ws.base_commit, "baseline_failures": ctx.baseline_failures,
            "setup": ctx.setup or [],
            "github": ctx.github or {},
        }  # fmt: skip
        return _drive(graph, ctx, initial)


def resume_graph_run(
    settings: Settings,
    run_id: str,
    model: ChatModel,
    sandbox_factory: SandboxFactory,
    decision: dict[str, Any] | None = None,
    auto_approve: bool = False,
    pr_opener: Callable[[dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    """Continue a run after a crash or restart (``decision=None``) or answer the approval
    interrupt (``decision={"approved": bool, "comment": str}``)."""
    with open_checkpointer(settings) as saver:
        holder = CtxHolder()
        graph = build_graph(holder, saver)
        config = _config(run_id)
        snap = graph.get_state(config)
        if not snap.values:
            raise ValueError(f"no checkpoint for run {run_id}")
        state: RunState = snap.values
        if state.get("status") in TERMINAL:
            raise ValueError(f"run {run_id} already finished with status {state.get('status')}")
        resume_config = None
        if not snap.next:
            # The process died between a node's writes and its checkpoint: restart from the
            # newest checkpoint that still has work pending (that node runs again).
            for past in graph.get_state_history(config):
                if past.next:
                    resume_config, snap, state = past.config, past, past.values
                    break
            else:
                raise ValueError(f"run {run_id} has no resumable checkpoint")
        waiting = "human_approval" in snap.next and any(t.interrupts for t in snap.tasks)
        if waiting and decision is None:
            raise ValueError(f"run {run_id} is waiting for approval; pass a decision")
        ctx = attach_run(settings, state, model, sandbox_factory)
        ctx.auto_approve = auto_approve
        ctx.pr_opener = pr_opener
        holder.ctx = ctx
        ctx.log.event("run_resumed", decision=decision, next=list(snap.next))
        try:
            return _drive(graph, ctx, Command(resume=decision) if waiting else None, resume_config)
        finally:
            ctx.close()


def attach_run(
    settings: Settings, state: RunState, model: ChatModel, factory: SandboxFactory
) -> RunContext:
    """Rebuild the run context from checkpointed state; the workspace is still on disk."""
    run_id = state["run_id"]
    run_dir = (settings.runs_dir / run_id).resolve()
    root = run_dir / "workspace"
    if not root.is_dir():
        raise ValueError(f"workspace for run {run_id} is gone: {root}")
    sandbox = factory(root, run_id)
    sandbox.start(state.get("setup") or [])
    ws = Workspace(root, sandbox, state["base_commit"], settings.limits)
    budget = Budget(settings.limits, steps=state.get("steps", 0), tokens=state.get("tokens", 0),
                    cost_usd=state.get("cost_usd", 0.0), started=time.time(),
                    elapsed_offset=state.get("elapsed_s", 0.0))  # fmt: skip
    return RunContext(run_id, run_dir, settings, ws, model, budget, RunLogger(run_dir, run_id),
                      Issue(**state["issue"]), list(state.get("baseline_failures") or []))  # fmt: skip
