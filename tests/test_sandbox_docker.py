"""Sandbox safety tests against a real Docker daemon. Run with: pytest -m docker"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from patchpilot.config import LimitsConfig, SandboxConfig
from patchpilot.sandbox.base import default_setup
from patchpilot.sandbox.docker import DockerSandbox, docker_available
from patchpilot.tools import git
from patchpilot.tools.registry import call_tool
from patchpilot.tools.workspace import Workspace

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon not available"),
]

REPO = Path(__file__).resolve().parent.parent / "evals" / "repos" / "textkit"


@pytest.fixture(scope="module")
def ws(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workspace]:
    root = tmp_path_factory.mktemp("dock") / "ws"
    base = git.prepare_workspace(str(REPO), root)
    sbx = DockerSandbox(root, SandboxConfig(memory="256m", pids_limit=64))
    sbx.start(default_setup(root))
    try:
        yield Workspace(root, sbx, base, LimitsConfig(command_timeout_seconds=20))
    finally:
        sbx.stop()


def test_tests_run_in_container(ws: Workspace) -> None:
    res = call_tool(ws, "run_tests", {})
    assert res.ok, res.output
    assert "6 passed" in res.output


def test_no_network(ws: Workspace) -> None:
    code = "import socket; socket.create_connection(('1.1.1.1', 53), timeout=5)"
    res = call_tool(ws, "run_command", {"command": f'python -c "{code}"'})
    assert not res.ok
    assert "Network is unreachable" in res.output or "Errno" in res.output


def test_non_root_and_no_caps(ws: Workspace) -> None:
    res = call_tool(ws, "run_command", {"command": "id -u; grep CapEff /proc/self/status"})
    assert res.ok
    lines = res.output.splitlines()
    assert "0" not in [ln.strip() for ln in lines[1:2]]  # uid is not root
    assert "CapEff:\t0000000000000000" in res.output


def test_root_fs_read_only(ws: Workspace) -> None:
    res = call_tool(ws, "run_command", {"command": "touch /usr/evil"})
    assert not res.ok and "Read-only file system" in res.output


def test_no_secrets_in_env(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    res = call_tool(ws, "run_command", {"command": "env"})
    assert "API_KEY" not in res.output and "TOKEN" not in res.output


def test_timeout_kills_command(ws: Workspace) -> None:
    res = call_tool(ws, "run_command", {"command": "sleep 60", "timeout": 3})
    assert not res.ok and "timed out" in (res.error or "")


def test_memory_limit(ws: Workspace) -> None:
    res = call_tool(ws, "run_command", {"command": 'python -c "x = bytearray(1024 * 1024 * 1024)"'})
    assert not res.ok  # OOM-killed (exit 137) or MemoryError under the 256m cap


def test_process_limit(ws: Workspace) -> None:
    cmd = "python -c \"import subprocess as s; ps=[s.Popen(['sleep','5']) for _ in range(200)]\""
    res = call_tool(ws, "run_command", {"command": cmd})
    assert not res.ok and (
        "Resource temporarily unavailable" in res.output or "BlockingIOError" in res.output
    )


def test_apply_reference_patch_and_test(ws: Workspace) -> None:
    patch = git.diff(ws.root, ws.base_commit)
    assert patch == ""
    fix = (
        "diff --git a/textkit/strings.py b/textkit/strings.py\n"
        "--- a/textkit/strings.py\n+++ b/textkit/strings.py\n"
        '@@ -14,4 +14,4 @@ def truncate(text: str, width: int, suffix: str = "...") -> str:\n'
        "     if len(text) <= width:\n         return text\n"
        "-    return text[:width] + suffix\n+    return text[: max(0, width - len(suffix))] + suffix\n \n"
    )
    git.apply_patch(ws.root, fix)
    res = call_tool(
        ws,
        "run_command",
        {
            "command": "python -c \"from textkit import truncate; print(len(truncate('abcdefghij', 6)))\""
        },
    )
    assert res.ok and res.output.strip().endswith("6")
    git.reset_hard(ws.root, ws.base_commit)
