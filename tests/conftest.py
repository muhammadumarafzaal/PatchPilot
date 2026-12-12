from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from patchpilot.config import LimitsConfig
from patchpilot.sandbox.local import UnsafeLocalSandbox
from patchpilot.tools import git
from patchpilot.tools.workspace import Workspace

REPOS = Path(__file__).resolve().parent.parent / "evals" / "repos"


@pytest.fixture
def make_ws(tmp_path: Path) -> Callable[..., Workspace]:
    def _make(repo: str = "textkit", limits: LimitsConfig | None = None) -> Workspace:
        root = tmp_path / "ws"
        base = git.prepare_workspace(str(REPOS / repo), root)
        return Workspace(root, UnsafeLocalSandbox(root), base, limits or LimitsConfig())

    return _make
