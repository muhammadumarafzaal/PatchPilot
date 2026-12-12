"""API: start a run, follow it, see plan/diff/events, approve it. Real runs with a fake LLM."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from patchpilot.agent.core import Issue
from patchpilot.agent.graph import resume_graph_run
from patchpilot.agent.runner import run_issue
from patchpilot.api.app import create_app
from patchpilot.config import LimitsConfig, Settings
from tests.test_graph import REPO, NodeFake, happy_scripts, local


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(runs_dir=tmp_path / "runs", checkpoint_url=f"sqlite:///{tmp_path / 'cp.sqlite'}",
                    limits=LimitsConfig(test_timeout_seconds=120))  # fmt: skip


@pytest.fixture
def client(settings: Settings) -> TestClient:
    def launch(
        repo: str, issue: Issue, mode: str, run_id: str, github: dict[str, Any] | None
    ) -> dict:
        return run_issue(settings, repo, issue, mode, model=NodeFake(happy_scripts()), sandbox_factory=local,
                         setup=[], run_id=run_id, github=github)  # fmt: skip

    def resume(run_id: str, decision: dict | None) -> dict:
        return resume_graph_run(settings, run_id, NodeFake({}), local, decision)

    return TestClient(create_app(settings, launch, resume))


def wait_for(client: TestClient, run_id: str, statuses: set[str], timeout: float = 240) -> dict:
    deadline = time.time() + timeout
    run: dict = {}
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in statuses:
            return run
        time.sleep(0.5)
    raise AssertionError(f"run stuck in {run.get('status')}")


def test_full_flow(client: TestClient) -> None:
    assert client.get("/api/health").json()["ok"]
    resp = client.post("/api/runs", json={"repo": REPO, "issue_title": "Saturday is not weekend",
                                          "issue_body": "is_weekend(date(2024, 3, 9)) is False"})  # fmt: skip
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    run = wait_for(client, run_id, {"awaiting_approval", "failed", "error"})
    assert run["status"] == "awaiting_approval"
    assert "weekday() >= 5" in run["diff"] and run["plan"].startswith("CAUSE")
    assert run["reproduce"]["reproduced"] is True and run["verification"]["passed"] is True
    assert {"explore", "plan", "reproduce", "edit", "test", "review"} <= set(run["nodes_done"])
    assert [r["run_id"] for r in client.get("/api/runs").json()] == [run_id]

    events = client.get(f"/api/runs/{run_id}/events", params={"after": 0}).json()
    assert events[0]["type"] == "run_started" and any(
        e["type"] == "awaiting_approval" for e in events
    )
    later = client.get(f"/api/runs/{run_id}/events", params={"after": events[-2]["seq"]}).json()
    assert len(later) == 1

    assert client.post(f"/api/runs/{run_id}/resume").status_code == 409  # waiting, not interrupted
    assert client.post(f"/api/runs/{run_id}/approval", json={"approved": True}).status_code == 202
    run = wait_for(client, run_id, {"approved", "pr_opened", "failed", "error"})
    assert run["status"] == "approved" and "**Status:** approved" in run["report"]
    assert client.post(f"/api/runs/{run_id}/approval", json={"approved": True}).status_code == 409


def test_sse_stream_replays_events(client: TestClient, settings: Settings) -> None:
    run_id = client.post(
        "/api/runs", json={"repo": REPO, "issue_title": "t", "issue_body": "b"}
    ).json()["run_id"]
    wait_for(client, run_id, {"awaiting_approval", "failed", "error"})
    seen: list[str] = []
    with client.stream("GET", f"/api/runs/{run_id}/stream") as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        for line in resp.iter_lines():
            if line.startswith("event: "):
                seen.append(line[7:])
                if seen[-1] == "awaiting_approval":
                    break
    assert seen[0] == "run_started" and "llm_call" in seen and "verify" in seen


def test_validation_and_404(client: TestClient) -> None:
    assert client.post("/api/runs", json={"repo": REPO}).status_code == 422
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/..%2F..%2Fetc").status_code == 404


def test_token_auth(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATCHPILOT_API_TOKEN", "s3cret")
    c = TestClient(create_app(settings, lambda **k: {}, lambda **k: {}))
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/runs").status_code == 401
    assert c.get("/api/runs", headers={"Authorization": "Bearer s3cret"}).status_code == 200
