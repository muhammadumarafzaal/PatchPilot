"""GitHub: fetch an issue, push a branch and open a draft PR. Runs on the host only; the token
never enters the sandbox and never appears in command-line arguments."""

from __future__ import annotations

import base64
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from patchpilot.agent.core import REPRO_PATH, Issue
from patchpilot.safety.redact import redact
from patchpilot.tools import git

ISSUE_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/issues/(\d+)")


class GitHubError(Exception):
    pass


@dataclass
class IssueRef:
    owner: str
    repo: str
    number: int

    @classmethod
    def parse(cls, url: str) -> IssueRef:
        m = ISSUE_URL.match(url.strip())
        if not m:
            raise GitHubError(f"not a GitHub issue URL: {url}")
        return cls(m.group(1), m.group(2), int(m.group(3)))

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"


class GitHubClient:
    def __init__(
        self,
        token: str | None,
        api_url: str = "https://api.github.com",
        client: httpx.Client | None = None,
    ) -> None:
        self.token = token
        self.api_url = api_url.rstrip("/")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "patchpilot"}  # fmt: skip
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = client or httpx.Client(timeout=30)
        self.http.headers.update(headers)

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        resp = self.http.request(method, f"{self.api_url}{path}", **kw)
        if resp.status_code >= 400:
            raise GitHubError(
                f"GitHub {method} {path}: HTTP {resp.status_code}: {redact(resp.text[:300])}"
            )
        return resp.json() if resp.content else None

    def get_issue(self, ref: IssueRef) -> Issue:
        data = self._req("GET", f"/repos/{ref.slug}/issues/{ref.number}")
        if "pull_request" in data:
            raise GitHubError(f"{ref.slug}#{ref.number} is a pull request, not an issue")
        return Issue(
            title=data["title"],
            body=data.get("body") or "",
            url=data["html_url"],
            number=ref.number,
        )

    def default_branch(self, owner: str, repo: str) -> str:
        return self._req("GET", f"/repos/{owner}/{repo}")["default_branch"]

    def find_open_pr(self, owner: str, repo: str, branch: str) -> str | None:
        prs = self._req(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={"head": f"{owner}:{branch}", "state": "open"},
        )
        return prs[0]["html_url"] if prs else None

    def create_draft_pr(
        self, owner: str, repo: str, branch: str, base: str, title: str, body: str
    ) -> str:
        data = self._req("POST", f"/repos/{owner}/{repo}/pulls",
                         json={"title": title, "head": branch, "base": base, "body": body, "draft": True})  # fmt: skip
        return data["html_url"]


def _auth_env(token: str) -> dict[str, str]:
    """Pass the token to git as an HTTP header through the environment, not argv."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = dict(os.environ)
    env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}", "GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
    return env


def commit_fix(workspace: Path, branch: str, message: str) -> str:
    """Commit the source changes (never the repro test) on a new branch. Idempotent."""
    git.git(workspace, "checkout", "-q", "-B", branch)
    git.git(workspace, "add", "-A", "--", ".", f":(exclude){REPRO_PATH}")
    if _has_staged(workspace):
        git.git(workspace, "commit", "-q", "-m", message)
    return git.git(workspace, "rev-parse", "HEAD").strip()


def _has_staged(workspace: Path) -> bool:
    proc = subprocess.run([*git.SAFE_GIT, "diff", "--cached", "--quiet"], cwd=workspace)
    return proc.returncode == 1


def push_branch(workspace: Path, remote_url: str, branch: str, token: str | None) -> None:
    env = _auth_env(token) if token else dict(os.environ)
    proc = subprocess.run([*git.SAFE_GIT, "push", "--force-with-lease", remote_url, f"HEAD:refs/heads/{branch}"],
                          cwd=workspace, env=env, capture_output=True, timeout=300)  # fmt: skip
    if proc.returncode != 0:
        raise GitHubError(
            "git push failed: " + redact(proc.stderr.decode("utf-8", "replace")[-800:])
        )


def pr_body(state: dict[str, Any]) -> str:
    issue = state.get("issue") or {}
    tr = state.get("test_results") or {}
    repro = state.get("repro_test") or {}
    gh = state.get("github") or {}
    lines = []
    if gh.get("issue_number"):
        lines.append(f"Fixes #{gh['issue_number']}")
        lines.append("")
    lines += [
        f"**Issue:** {issue.get('title', '')}",
        "",
        "### Plan",
        "",
        (state.get("plan") or "").strip(),
        "",
        "### Verification",
        "",
        f"- Test suite: {tr.get('suite_summary', 'n/a')}",
        f"- Reproduction test failed before the fix: {repro.get('reproduced')}",
        f"- Attempts: {state.get('attempt')}",
        "",
        "<details><summary>Reproduction test (not included in this PR)</summary>",
        "",
        "```python",
        (repro.get("content") or "(none)").strip(),
        "```",
        "",
        "</details>",
        "",
        f"Draft opened by PatchPilot (run `{state.get('run_id')}`) after human approval. Please review before merging.",
    ]
    return redact("\n".join(lines))


class PROpener:
    """Callable used by the open_pr node. Reads the target from ``state["github"]``."""

    def __init__(self, client: GitHubClient, runs_dir: Path, remote_url: str | None = None) -> None:
        self.client = client
        self.runs_dir = runs_dir
        self.remote_url = remote_url  # tests point this at a local bare repo

    def __call__(self, state: dict[str, Any]) -> str:
        gh = state.get("github") or {}
        owner, repo = gh.get("owner"), gh.get("repo")
        if not owner or not repo:
            raise GitHubError("run has no GitHub target")
        branch = f"patchpilot/{state['run_id']}"
        existing = self.client.find_open_pr(owner, repo, branch)
        if existing:  # never open a second PR for the same run
            return existing
        workspace = (self.runs_dir / state["run_id"] / "workspace").resolve()
        title = f"Fix: {(state.get('issue') or {}).get('title', 'issue')}"[:120]
        commit_fix(workspace, branch, title + "\n\nGenerated by PatchPilot after human approval.")
        remote = self.remote_url or f"https://github.com/{owner}/{repo}.git"
        push_branch(workspace, remote, branch, self.client.token)
        base = gh.get("base") or self.client.default_branch(owner, repo)
        return self.client.create_draft_pr(owner, repo, branch, base, title, pr_body(state))


def pr_opener_from_settings(settings: Any) -> PROpener | None:
    """The draft-PR opener for runs, if a GitHub token is configured."""
    token = settings.github.token
    if not token:
        return None
    return PROpener(GitHubClient(token, settings.github.api_url), settings.runs_dir)
