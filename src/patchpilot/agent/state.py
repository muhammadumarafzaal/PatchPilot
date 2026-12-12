"""Typed graph state. Large logs live on disk; the state keeps paths and short excerpts."""

from __future__ import annotations

from typing import Any, Required, TypedDict


class ReproTest(TypedDict, total=False):
    path: str
    content: str
    reproduced: bool | None  # failed on the base commit
    note: str


class RunState(TypedDict, total=False):
    run_id: Required[str]
    mode: Required[str]
    issue: Required[dict[str, Any]]  # Issue as a dict
    repo_ref: Required[str]
    base_commit: Required[str]
    setup: list[str]
    baseline_failures: list[str]
    explore_summary: str
    plan: str
    relevant_files: list[str]
    repro_test: ReproTest
    diff: str
    test_results: dict[str, Any]  # last Verification.to_dict()
    attempt: int
    failed_diffs: list[str]  # hashes of diffs that already failed
    diagnosis: str
    review_findings: list[str]
    review_verdict: str  # pass | fail
    tokens: int
    cost_usd: float
    steps: int
    elapsed_s: float
    stop_reason: str  # budget / llm error that ends the run
    approval: dict[str, Any]
    pr_url: str
    github: dict[str, Any]  # draft-PR target: owner, repo, base, issue_number
    status: str  # running | awaiting_approval | approved | rejected | pr_opened | failed | error
    message: str
