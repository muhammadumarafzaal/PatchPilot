"""Entry point that runs one issue end to end in a chosen mode."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from patchpilot.agent.core import Issue, SandboxFactory, create_run, docker_factory
from patchpilot.config import Settings
from patchpilot.llm.base import ChatModel
from patchpilot.llm.fallback import build_model
from patchpilot.sandbox.base import SandboxError


def run_issue(
    settings: Settings,
    repo: str,
    issue: Issue,
    mode: str = "single",
    model: ChatModel | None = None,
    sandbox_factory: SandboxFactory | None = None,
    base_commit: str | None = None,
    run_id: str | None = None,
    setup: list[str] | None = None,
    auto_approve: bool = False,
    pr_opener: Callable[[dict[str, Any]], str] | None = None,
    github: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from patchpilot.tracing.langsmith import maybe_trace

    model = maybe_trace(model or build_model(settings.llm))
    factory = sandbox_factory or docker_factory(settings)
    try:
        ctx = create_run(settings, repo, issue, model, factory, base_commit, run_id, setup, mode)
    except SandboxError as e:
        return {"status": "infra_error", "message": str(e), "mode": mode}
    try:
        if mode == "single":
            from patchpilot.agent.single import run_single

            return run_single(ctx)
        if mode == "planner_reviewer":
            from patchpilot.agent.graph import start_graph_run

            ctx.auto_approve = auto_approve
            ctx.pr_opener = pr_opener
            ctx.github = github
            return start_graph_run(ctx, repo)
        raise ValueError(f"unknown mode {mode!r}")
    except SandboxError as e:
        ctx.log.event("infra_error", error=str(e))
        return {"run_id": ctx.run_id, "status": "infra_error", "message": str(e), "mode": mode}
    finally:
        ctx.close()
