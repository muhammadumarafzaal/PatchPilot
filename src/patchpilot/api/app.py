"""FastAPI app: start runs, stream their events (SSE), show plan, logs and diff, approve.

uvicorn patchpilot.api.app:app            # or: patchpilot serve
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from patchpilot import __version__
from patchpilot.agent.core import Issue
from patchpilot.api.runs import Launcher, Resumer, RunStore
from patchpilot.config import Settings, load_settings
from patchpilot.tracing.events import read_events

WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


class StartRun(BaseModel):
    repo: str | None = Field(
        None, description="Local path or git URL. Defaults to the GitHub issue's repo."
    )
    issue_title: str | None = None
    issue_body: str = ""
    issue_url: str | None = Field(
        None, description="GitHub issue URL (fetched with the configured token)."
    )
    pr_repo: str | None = Field(None, description="owner/name to open the draft PR against.")
    mode: Literal["planner_reviewer", "single"] = "planner_reviewer"


class Decision(BaseModel):
    approved: bool
    comment: str = ""


def default_launcher(settings: Settings) -> tuple[Launcher, Resumer]:
    from patchpilot.agent.core import docker_factory
    from patchpilot.agent.graph import resume_graph_run
    from patchpilot.agent.runner import run_issue
    from patchpilot.github.client import pr_opener_from_settings as _pr_opener
    from patchpilot.llm.fallback import build_model
    from patchpilot.tracing.langsmith import maybe_trace

    def launch(
        repo: str, issue: Issue, mode: str, run_id: str, github: dict[str, Any] | None
    ) -> dict[str, Any]:
        return run_issue(
            settings,
            repo,
            issue,
            mode,
            run_id=run_id,
            pr_opener=_pr_opener(settings),
            github=github,
        )

    def resume(run_id: str, decision: dict[str, Any] | None) -> dict[str, Any]:
        model = maybe_trace(build_model(settings.llm))
        return resume_graph_run(settings, run_id, model, docker_factory(settings), decision,
                                pr_opener=_pr_opener(settings))  # fmt: skip

    return launch, resume


def create_app(settings: Settings | None = None, launcher: Launcher | None = None,
               resumer: Resumer | None = None) -> FastAPI:  # fmt: skip
    settings = settings or load_settings()
    if launcher is None or resumer is None:
        launcher, resumer = default_launcher(settings)
    store = RunStore(settings, launcher, resumer)
    token = os.environ.get("PATCHPILOT_API_TOKEN")
    app = FastAPI(title="PatchPilot", version=__version__)
    app.state.store = store

    def auth(authorization: str | None = Header(None)) -> None:
        if token and not (
            authorization and secrets.compare_digest(authorization, f"Bearer {token}")
        ):
            raise HTTPException(401, "missing or wrong API token")

    def get(run_id: str) -> dict[str, Any]:
        try:
            return store.summary(run_id)
        except KeyError:
            raise HTTPException(404, "run not found") from None

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "auth": bool(token)}

    @app.get("/api/runs", dependencies=[Depends(auth)])
    def list_runs() -> list[dict[str, Any]]:
        return store.list()

    @app.post("/api/runs", status_code=202, dependencies=[Depends(auth)])
    def start_run(body: StartRun) -> dict[str, str]:
        github = None
        repo = body.repo
        if body.issue_url:
            from patchpilot.github.client import GitHubClient, GitHubError, IssueRef

            try:
                ref = IssueRef.parse(body.issue_url)
                issue = GitHubClient(settings.github.token, settings.github.api_url).get_issue(ref)
            except GitHubError as e:
                raise HTTPException(400, str(e)) from e
            owner, name = (body.pr_repo or ref.slug).split("/", 1)
            github = {
                "owner": owner,
                "repo": name,
                "issue_number": ref.number,
                "issue_url": body.issue_url,
            }
            repo = repo or f"https://github.com/{ref.slug}.git"
        elif body.issue_title:
            issue = Issue(body.issue_title, body.issue_body)
            if body.pr_repo:
                owner, name = body.pr_repo.split("/", 1)
                github = {"owner": owner, "repo": name}
        else:
            raise HTTPException(422, "give issue_title (and issue_body) or issue_url")
        if not repo:
            raise HTTPException(422, "give repo")
        return {"run_id": store.start(repo, issue, body.mode, github)}

    @app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
    def run_detail(run_id: str) -> dict[str, Any]:
        return get(run_id)

    @app.get("/api/runs/{run_id}/events", dependencies=[Depends(auth)])
    def run_events(run_id: str, after: int = 0) -> list[dict[str, Any]]:
        get(run_id)
        return read_events(store.run_dir(run_id), after)

    @app.get("/api/runs/{run_id}/stream", dependencies=[Depends(auth)])
    async def stream(run_id: str, request: Request, after: int = Query(0),
                     last_event_id: str | None = Header(None)) -> StreamingResponse:  # fmt: skip
        get(run_id)
        run_dir = store.run_dir(run_id)
        cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

        async def gen() -> AsyncIterator[str]:
            nonlocal cursor
            idle = 0
            while not await request.is_disconnected():
                events = await asyncio.to_thread(read_events, run_dir, cursor)
                for e in events:
                    cursor = e["seq"]
                    yield f"id: {e['seq']}\nevent: {e['type']}\ndata: {json.dumps(e, default=str)}\n\n"
                if events:
                    idle = 0
                else:
                    idle += 1
                    if idle % 30 == 0:
                        yield ": keep-alive\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})  # fmt: skip

    @app.post("/api/runs/{run_id}/approval", status_code=202, dependencies=[Depends(auth)])
    def approve(run_id: str, decision: Decision) -> dict[str, str]:
        run = get(run_id)
        if run["status"] != "awaiting_approval":
            raise HTTPException(409, f"run is {run['status']}, not awaiting approval")
        try:
            store.resume(
                run_id, {"approved": decision.approved, "comment": decision.comment, "by": "web"}
            )
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        return {"status": "resuming"}

    @app.post("/api/runs/{run_id}/resume", status_code=202, dependencies=[Depends(auth)])
    def resume(run_id: str) -> dict[str, str]:
        run = get(run_id)
        if run["status"] != "interrupted" or run.get("mode") != "planner_reviewer":
            raise HTTPException(
                409,
                f"only interrupted planner_reviewer runs can be resumed (run is {run['status']})",
            )
        try:
            store.resume(run_id, None)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        return {"status": "resuming"}

    if WEB_DIST.is_dir():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "not found")
            target = (WEB_DIST / path).resolve()
            if path and target.is_file() and target.is_relative_to(WEB_DIST):
                return FileResponse(target)
            return FileResponse(WEB_DIST / "index.html")

    return app


def __getattr__(name: str) -> Any:  # lazy `app` for `uvicorn patchpilot.api.app:app`
    if name == "app":
        return create_app()
    raise AttributeError(name)
