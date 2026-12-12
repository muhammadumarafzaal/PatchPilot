"""Sandbox interface. File reads and edits happen on the host workspace copy under the path
policy; commands run inside the sandbox with that workspace mounted at ``/workspace``."""

from __future__ import annotations

import abc
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType


@dataclass
class ExecResult:
    exit_code: int
    output: str  # stdout and stderr, interleaved
    timed_out: bool
    duration_s: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


def plain_path(path: Path) -> Path:
    """Resolved path without the Windows extended-length prefix. ``resolve()`` sometimes returns
    ``\\\\?\\C:\\...`` (for example while another process holds a file open), and Docker rejects
    that as a bind-mount source."""
    text = str(path.resolve())
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif text.startswith("\\\\?\\"):
        text = text[4:]
    return Path(text)


class SandboxError(Exception):
    """Infrastructure failure (not an agent failure)."""


class Sandbox(abc.ABC):
    workdir = "/workspace"

    def __init__(self, workspace: Path) -> None:
        self.workspace = plain_path(workspace)

    @abc.abstractmethod
    def start(self, setup: list[str] | None = None) -> None:
        """Install dependencies (network allowed), then start the isolated runtime."""

    @abc.abstractmethod
    def exec(self, command: str, timeout: int) -> ExecResult:
        """Run a shell command in the workspace with no network."""

    @abc.abstractmethod
    def stop(self) -> None:
        """Destroy the runtime. Safe to call twice."""

    def __enter__(self) -> Sandbox:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()


def default_setup(workspace: Path) -> list[str]:
    """Best-effort dependency install for a Python repo using pytest."""
    cmds = ["pip install --no-cache-dir --quiet --disable-pip-version-check pytest"]
    for req in ("requirements.txt", "requirements-dev.txt", "requirements_test.txt"):
        if (workspace / req).is_file():
            cmds.append(f"pip install --no-cache-dir --quiet -r {req}")
    if (workspace / "pyproject.toml").is_file() or (workspace / "setup.py").is_file():
        cmds.append(
            "pip install --no-cache-dir --quiet -e . || pip install --no-cache-dir --quiet ."
        )
    return cmds
