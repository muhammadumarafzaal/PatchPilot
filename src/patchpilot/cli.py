"""Command-line interface."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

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
    repo: str = typer.Option(..., help="Local path or git URL of the repository."),
    issue: Path = typer.Option(
        ..., exists=True, dir_okay=False, help="Issue text file (first line is the title)."
    ),
    mode: str = typer.Option("single", help="single | planner_reviewer"),
    base: str | None = typer.Option(None, help="Base commit (defaults to HEAD)."),
    max_retries: int | None = typer.Option(None, help="Override limits.max_retries."),
    config: Path | None = typer.Option(None, exists=True, help="YAML config file."),
) -> None:
    """Fix an issue in a repository inside the sandbox and write a report under runs/."""
    from patchpilot.agent.core import Issue
    from patchpilot.agent.runner import run_issue

    settings = load_settings(config)
    if max_retries is not None:
        settings.limits.max_retries = max_retries
    result = run_issue(
        settings, repo, Issue.from_text(issue.read_text(encoding="utf-8")), mode, base_commit=base
    )
    _print_result(settings, result)
    raise typer.Exit(
        0 if result["status"] in ("succeeded", "awaiting_approval", "pr_opened") else 1
    )


def _print_result(settings: object, result: dict[str, object]) -> None:
    run_id = result.get("run_id")
    typer.echo(f"status:  {result['status']}")
    typer.echo(f"message: {result.get('message', '')}")
    if run_id:
        runs_dir = getattr(settings, "runs_dir", Path("runs"))
        typer.echo(f"report:  {Path(runs_dir) / str(run_id) / 'report.md'}")


if __name__ == "__main__":
    app()
