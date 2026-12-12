"""Command-line interface."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from patchpilot import __version__
from patchpilot.config import load_settings

app = typer.Typer(no_args_is_help=True, add_completion=False, help="PatchPilot command line.")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command("config")
def show_config() -> None:
    """Print the effective configuration (no secrets: only env var names)."""
    typer.echo(load_settings().model_dump_json(indent=2))


@app.command("check-patch")
def check_patch(
    repo: str = typer.Option(..., help="Local path or git URL of the repository."),
    patch: Path = typer.Option(..., exists=True, dir_okay=False, help="Unified diff to apply."),
    base: str | None = typer.Option(None, help="Base commit (defaults to HEAD)."),
    tests: list[str] = typer.Option([], help="Test ids to run (default: whole suite)."),
) -> None:
    """Apply a patch in the Docker sandbox and report test results before and after."""
    from patchpilot.sandbox.base import default_setup
    from patchpilot.sandbox.docker import DockerSandbox
    from patchpilot.tools import git
    from patchpilot.tools.run import pytest_report
    from patchpilot.tools.workspace import Workspace

    settings = load_settings()
    with tempfile.TemporaryDirectory(prefix="patchpilot-") as tmp:
        root = Path(tmp) / "ws"
        base_sha = git.prepare_workspace(repo, root, base)
        with DockerSandbox(root, settings.sandbox) as sbx:
            sbx.start(default_setup(root))
            ws = Workspace(root, sbx, base_sha, settings.limits)
            before, _ = pytest_report(ws, tests)
            git.apply_patch(root, patch.read_text(encoding="utf-8"))
            after, _ = pytest_report(ws, tests)
    result = {
        "base_commit": base_sha,
        "before": {"ok": before.ok, "summary": before.summary()},
        "after": {"ok": after.ok, "summary": after.summary(), "failed": after.failed_ids},
    }
    typer.echo(json.dumps(result, indent=2))
    raise typer.Exit(0 if after.ok else 1)


@app.command("run")
def run(
    repo: str | None = typer.Option(
        None, help="Local path or git URL (default: the issue's GitHub repo)."
    ),
    issue: Path | None = typer.Option(
        None, exists=True, dir_okay=False, help="Issue text file (first line is the title)."
    ),
    issue_url: str | None = typer.Option(
        None, help="GitHub issue URL. The issue is fetched; a draft PR can be opened."
    ),
    pr_repo: str | None = typer.Option(
        None, help="owner/name for the draft PR (default: the issue's repo)."
    ),
    mode: str = typer.Option("planner_reviewer", help="planner_reviewer | single"),
    base: str | None = typer.Option(None, help="Base commit (defaults to HEAD)."),
    approve: str = typer.Option(
        "ask", help="ask: prompt here; later: stop and use `patchpilot resume`; auto: approve."
    ),
    max_retries: int | None = typer.Option(None, help="Override limits.max_retries."),
    config: Path | None = typer.Option(None, exists=True, help="YAML config file."),
) -> None:
    """Fix an issue in a repository inside the sandbox and write a report under runs/."""
    from patchpilot.agent.core import Issue
    from patchpilot.agent.runner import run_issue

    settings = load_settings(config)
    if max_retries is not None:
        settings.limits.max_retries = max_retries
    github: dict[str, Any] | None = None
    if issue_url:
        from patchpilot.github.client import GitHubClient, IssueRef

        ref = IssueRef.parse(issue_url)
        the_issue = GitHubClient(settings.github.token, settings.github.api_url).get_issue(ref)
        owner, name = (pr_repo or ref.slug).split("/", 1)
        github = {"owner": owner, "repo": name, "issue_number": ref.number, "issue_url": issue_url}
        repo = repo or f"https://github.com/{ref.slug}.git"
    elif issue:
        the_issue = Issue.from_text(issue.read_text(encoding="utf-8"))
        if pr_repo:
            owner, name = pr_repo.split("/", 1)
            github = {"owner": owner, "repo": name}
    else:
        raise typer.BadParameter("give --issue or --issue-url")
    if not repo:
        raise typer.BadParameter("give --repo")
    result = run_issue(settings, repo, the_issue, mode, base_commit=base, auto_approve=approve == "auto",
                       pr_opener=_pr_opener(settings), github=github)  # fmt: skip
    if result["status"] == "awaiting_approval" and approve == "ask":
        result = _ask_and_resume(settings, config, result)
    _finish(settings, result)


@app.command("resume")
def resume(
    run_id: str = typer.Argument(..., help="Run id (folder name under runs/)."),
    approve: bool = typer.Option(False, "--approve", help="Approve the fix waiting for review."),
    reject: bool = typer.Option(False, "--reject", help="Reject the fix waiting for review."),
    comment: str = typer.Option("", help="Comment recorded with the decision."),
    config: Path | None = typer.Option(None, exists=True, help="YAML config file."),
) -> None:
    """Continue a planner_reviewer run after a restart, or answer its approval request."""
    from patchpilot.agent.core import docker_factory
    from patchpilot.agent.graph import resume_graph_run
    from patchpilot.llm.fallback import build_model
    from patchpilot.tracing.langsmith import maybe_trace

    if approve and reject:
        raise typer.BadParameter("use only one of --approve and --reject")
    settings = load_settings(config)
    decision = (
        {"approved": approve, "comment": comment, "by": "cli"} if (approve or reject) else None
    )
    model = maybe_trace(build_model(settings.llm))
    try:
        result = resume_graph_run(settings, run_id, model, docker_factory(settings), decision,
                                  pr_opener=_pr_opener(settings))  # fmt: skip
    except ValueError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    _finish(settings, result)


def _pr_opener(settings: object) -> Callable[[dict[str, Any]], str] | None:
    from patchpilot.config import Settings
    from patchpilot.github.client import pr_opener_from_settings

    assert isinstance(settings, Settings)
    return pr_opener_from_settings(settings)


def _ask_and_resume(
    settings: object, config: Path | None, result: dict[str, object]
) -> dict[str, object]:
    from patchpilot.agent.core import docker_factory
    from patchpilot.agent.graph import resume_graph_run
    from patchpilot.config import Settings
    from patchpilot.llm.fallback import build_model

    assert isinstance(settings, Settings)
    typer.echo("\n" + "=" * 72 + "\nProposed fix (tests pass, reviewer approved):\n")
    typer.echo(str(result.get("diff") or "(empty diff)"))
    verification = result.get("verification") or {}
    if isinstance(verification, dict):
        typer.echo(
            f"Tests: {verification.get('suite_summary')}   reproduced on base: {result.get('reproduced')}"
        )
    approved = typer.confirm(
        "Approve this fix and open a draft PR (if a GitHub target is configured)?", default=False
    )
    comment = "" if approved else typer.prompt("Reason (optional)", default="", show_default=False)
    run_id = str(result["run_id"])
    return resume_graph_run(settings, run_id, build_model(settings.llm), docker_factory(settings),
                            {"approved": approved, "comment": comment, "by": "cli"},
                            pr_opener=_pr_opener(settings))  # fmt: skip


def _finish(settings: object, result: dict[str, object]) -> None:
    _print_result(settings, result)
    if result["status"] == "awaiting_approval":
        typer.echo(f"next:    patchpilot resume {result['run_id']} --approve   (or --reject)")
    ok = ("succeeded", "awaiting_approval", "approved", "pr_opened", "rejected")
    raise typer.Exit(0 if result["status"] in ok else 1)


@app.command("mcp")
def mcp(
    repo: str = typer.Option(..., help="Local path or git URL of the repository."),
    workdir: Path | None = typer.Option(
        None, help="Where to put the disposable copy (default: runs/mcp-<time>)."
    ),
    in_place: bool = typer.Option(
        False, help="Work on --repo directly instead of a copy (it must be a git repo)."
    ),
) -> None:
    """Serve PatchPilot's tools over MCP (stdio)."""
    import time

    from patchpilot.mcp_server import serve

    serve(repo, workdir or Path("runs") / f"mcp-{time.strftime('%Y%m%d-%H%M%S')}", in_place)


@app.command("serve")
def serve(
    host: str = typer.Option(
        "127.0.0.1", help="Bind address. Set PATCHPILOT_API_TOKEN before exposing it."
    ),
    port: int = typer.Option(8000),
) -> None:
    """Start the API and web UI."""
    import uvicorn

    from patchpilot.api.app import create_app

    uvicorn.run(create_app(), host=host, port=port, log_level="info")


evals_app = typer.Typer(no_args_is_help=True, help="Evaluation harness.")
app.add_typer(evals_app, name="evals")
TASKS_DIR = Path("evals/tasks")


@evals_app.command("validate")
def evals_validate(
    tasks_dir: Path = typer.Option(TASKS_DIR, help="Directory of task folders."),
    task: list[str] = typer.Option([], help="Only these task ids."),
) -> None:
    """Check every task: fail_to_pass fails on base and passes with reference.patch,
    pass_to_pass passes both times."""
    from patchpilot.evals.grading import validate
    from patchpilot.evals.tasks import load_tasks
    from patchpilot.sandbox.docker import DockerSandbox

    settings = load_settings()
    bad = 0
    for t in load_tasks(tasks_dir, "all", task or None):
        v = validate(t, lambda root: DockerSandbox(root, settings.sandbox))
        typer.echo(f"{'VALID  ' if v.valid else 'INVALID'} {t.id}")
        for p in v.problems:
            bad += 1
            typer.echo("    - " + p.replace("\n", "\n      "))
    raise typer.Exit(1 if bad else 0)


@evals_app.command("run")
def evals_run(
    mode: str = typer.Option("single", help="single | planner_reviewer"),
    runs: int = typer.Option(3, help="Runs per task."),
    split: str = typer.Option("dev", help="dev | heldout | external | all"),
    task: list[str] = typer.Option([], help="Only these task ids."),
    tasks_dir: Path = typer.Option(TASKS_DIR),
    out: Path | None = typer.Option(None, help="Output directory (re-use it to resume)."),
    config: Path | None = typer.Option(None, exists=True, help="YAML config file."),
    parallel: int = typer.Option(1, help="Runs in parallel."),
    retry_infra: bool = typer.Option(
        False, help="Re-run runs that ended in an infrastructure error."
    ),
) -> None:
    """Run the agent on eval tasks, grade with hidden tests, and write a Markdown report."""
    import time

    from patchpilot.evals.harness import run_eval
    from patchpilot.evals.tasks import load_tasks

    settings = load_settings(config)
    tasks = load_tasks(tasks_dir, split, task or None)
    out = out or Path("evals/results") / f"{time.strftime('%Y%m%d-%H%M')}-{mode}"
    meta = {"name": f"{mode}, {runs} runs", "config": str(config) if config else None,
            "split": split, "tasks": len(tasks),
            "model": " -> ".join(p.model for p in settings.llm.providers)}  # fmt: skip
    run_eval(
        settings,
        tasks,
        mode,
        runs,
        out,
        meta=meta,
        log=typer.echo,
        parallel=parallel,
        retry_infra=retry_infra,
    )
    typer.echo(f"report: {out / 'report.md'}")


@evals_app.command("report")
def evals_report(
    results: list[Path] = typer.Argument(..., help="results.jsonl files or result directories."),
    out: Path | None = typer.Option(None, help="Write the report here instead of stdout."),
) -> None:
    """Render one combined report (e.g. to compare modes) from existing results."""
    import json
    import time

    from patchpilot.evals.harness import git_commit
    from patchpilot.evals.report import render

    records = []
    configs = set()
    for r in results:
        path = r / "results.jsonl" if r.is_dir() else r
        records += [json.loads(line) for line in path.open(encoding="utf-8")]
        meta_path = path.parent / "meta.json"
        if meta_path.exists():
            configs.add(str(json.loads(meta_path.read_text()).get("config")))
    meta = {"name": "comparison", "date": time.strftime("%Y-%m-%d %H:%M"), "commit": git_commit(),
            "config": ", ".join(sorted(configs)), "tasks": len({r["task_id"] for r in records}),
            "split": ", ".join(sorted({r.get("split", "") for r in records}))}  # fmt: skip
    text = render(records, meta)
    if out:
        out.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


def _print_result(settings: object, result: dict[str, object]) -> None:
    run_id = result.get("run_id")
    typer.echo(f"status:  {result['status']}")
    typer.echo(f"message: {result.get('message', '')}")
    if run_id:
        runs_dir = getattr(settings, "runs_dir", Path("runs"))
        typer.echo(f"report:  {Path(runs_dir) / str(run_id) / 'report.md'}")


if __name__ == "__main__":
    app()
