"""Phase 5: issue fetch, draft PR, approval gating. GitHub API is faked; the git remote is a
local bare repository, so pushes are real."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest

from patchpilot.agent.core import REPRO_PATH
from patchpilot.agent.graph import resume_graph_run
from patchpilot.agent.runner import run_issue
from patchpilot.config import LimitsConfig, Settings
from patchpilot.github.client import GitHubClient, GitHubError, IssueRef, PROpener, _auth_env
from tests.test_graph import ISSUE, REPO, NodeFake, happy_scripts, local


class FakeGitHub:
    def __init__(self) -> None:
        self.prs: list[dict] = []
        self.requests: list[tuple[str, str]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        self.requests.append((req.method, path))
        if path == "/repos/acme/widgets/issues/7":
            return httpx.Response(
                200,
                json={
                    "title": "Saturday bug",
                    "body": "details",
                    "html_url": "https://github.com/acme/widgets/issues/7",
                },
            )
        if path == "/repos/acme/widgets/issues/8":
            return httpx.Response(
                200, json={"title": "a PR", "body": "", "html_url": "x", "pull_request": {}}
            )
        if path == "/repos/acme/widgets":
            return httpx.Response(200, json={"default_branch": "main"})
        if path == "/repos/acme/widgets/pulls" and req.method == "GET":
            head = req.url.params["head"].split(":", 1)[1]
            return httpx.Response(200, json=[p for p in self.prs if p["head"] == head])
        if path == "/repos/acme/widgets/pulls" and req.method == "POST":
            body = json.loads(req.content)
            pr = {**body, "html_url": f"https://github.com/acme/widgets/pull/{len(self.prs) + 1}"}
            self.prs.append(pr)
            return httpx.Response(201, json=pr)
        return httpx.Response(404, json={"message": "not found"})


@pytest.fixture
def gh() -> FakeGitHub:
    return FakeGitHub()


def client(gh: FakeGitHub) -> GitHubClient:
    return GitHubClient(
        "ghp_" + "x" * 36,
        "https://api.github.test",
        httpx.Client(transport=httpx.MockTransport(gh)),
    )


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    return bare


def branches(bare: Path) -> list[str]:
    out = subprocess.run(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=bare,
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    return out.split()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(runs_dir=tmp_path / "runs", checkpoint_url=f"sqlite:///{tmp_path / 'cp.sqlite'}",
                    limits=LimitsConfig(test_timeout_seconds=120))  # fmt: skip


def test_issue_fetch(gh: FakeGitHub) -> None:
    ref = IssueRef.parse("https://github.com/acme/widgets/issues/7")
    issue = client(gh).get_issue(ref)
    assert (issue.title, issue.number) == ("Saturday bug", 7)
    with pytest.raises(GitHubError, match="pull request"):
        client(gh).get_issue(IssueRef("acme", "widgets", 8))
    with pytest.raises(GitHubError):
        IssueRef.parse("https://example.com/acme/widgets/issues/7")


def test_token_goes_through_env_not_argv() -> None:
    env = _auth_env("ghp_secret_token_value")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert "ghp_secret_token_value" not in env["GIT_CONFIG_VALUE_0"]  # base64-encoded header


def run_to_approval(settings: Settings, gh: FakeGitHub, remote: Path) -> tuple[dict, PROpener]:
    opener = PROpener(client(gh), settings.runs_dir, remote_url=str(remote))
    target = {"owner": "acme", "repo": "widgets", "issue_number": 7}
    result = run_issue(settings, REPO, ISSUE, "planner_reviewer", model=NodeFake(happy_scripts()),
                       sandbox_factory=local, setup=[], pr_opener=opener, github=target)  # fmt: skip
    assert result["status"] == "awaiting_approval"
    return result, opener


def test_approved_run_opens_exactly_one_draft_pr(
    settings: Settings, gh: FakeGitHub, remote: Path
) -> None:
    result, opener = run_to_approval(settings, gh, remote)
    assert branches(remote) == [] and not gh.prs  # nothing before approval
    final = resume_graph_run(
        settings, result["run_id"], NodeFake({}), local, {"approved": True}, pr_opener=opener
    )
    assert final["status"] == "pr_opened" and final["pr_url"].endswith("/pull/1")
    (pr,) = gh.prs
    assert (
        pr["draft"] is True
        and pr["base"] == "main"
        and pr["head"] == f"patchpilot/{result['run_id']}"
    )
    assert pr["body"].startswith("Fixes #7")
    assert branches(remote) == [f"patchpilot/{result['run_id']}"]
    files = subprocess.run(["git", "show", "--name-only", "--format=", pr["head"]], cwd=remote,
                           capture_output=True, text=True, check=True).stdout.split()  # fmt: skip
    assert files == ["datespan/days.py"]  # the fix only; the repro test is not pushed
    # The opener is idempotent even if called again for the same run.
    assert (
        opener({"run_id": result["run_id"], "github": {"owner": "acme", "repo": "widgets"}})
        == final["pr_url"]
    )
    assert len(gh.prs) == 1


def test_rejected_run_pushes_nothing(settings: Settings, gh: FakeGitHub, remote: Path) -> None:
    result, opener = run_to_approval(settings, gh, remote)
    final = resume_graph_run(settings, result["run_id"], NodeFake({}), local,
                             {"approved": False, "comment": "wrong approach"}, pr_opener=opener)  # fmt: skip
    assert final["status"] == "rejected"
    assert branches(remote) == [] and not gh.prs
    assert not any(m == "POST" for m, _ in gh.requests)
    ws = settings.runs_dir / result["run_id"] / "workspace"
    assert (ws / REPRO_PATH).exists()  # local workspace kept for inspection
