"""Command-line interface."""

from __future__ import annotations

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


if __name__ == "__main__":
    app()
