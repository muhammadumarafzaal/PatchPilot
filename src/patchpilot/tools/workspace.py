"""The context every tool runs in, and the structured result every tool returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from patchpilot.config import LimitsConfig
from patchpilot.safety.paths import PathPolicy, is_test_path
from patchpilot.sandbox.base import Sandbox
from patchpilot.tools import git


@dataclass
class ToolResult:
    ok: bool
    output: str = ""
    error: str | None = None
    truncated: bool = False

    def for_model(self) -> str:
        head = "OK" if self.ok else f"ERROR: {self.error}"
        note = "\n[output truncated]" if self.truncated else ""
        return f"{head}\n{self.output}{note}".strip()


def truncate(text: str, limit: int) -> tuple[str, bool]:
    """Keep the head and tail; failures in test logs are usually near the end."""
    if len(text) <= limit:
        return text, False
    head = limit // 3
    tail = limit - head
    cut = len(text) - limit
    return f"{text[:head]}\n... [{cut} chars cut] ...\n{text[-tail:]}", True


@dataclass
class Workspace:
    root: Path
    sandbox: Sandbox
    base_commit: str
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    policy: PathPolicy = field(init=False)

    def __post_init__(self) -> None:
        self.root = self.root.resolve()
        existing_tests = [p for p in git.tracked_files(self.root) if is_test_path(p)]
        self.policy = PathPolicy(self.root, existing_tests)

    def result(self, ok: bool, output: str = "", error: str | None = None) -> ToolResult:
        text, cut = truncate(output, self.limits.max_output_chars)
        return ToolResult(ok=ok, output=text, error=error, truncated=cut)
