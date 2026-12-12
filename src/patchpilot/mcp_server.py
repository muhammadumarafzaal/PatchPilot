"""MCP server over the same tool functions the agent uses.

Every call goes through ``call_tool``, so the path policy, protected files, output limits and
the sandbox apply exactly as they do for the built-in agent. By default the server works on a
disposable copy of the repository, and commands run in the Docker sandbox (started on first use).

    patchpilot mcp --repo path/to/repo          # stdio transport
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from patchpilot.sandbox.base import ExecResult, Sandbox
from patchpilot.tools.registry import TOOLS, call_tool
from patchpilot.tools.workspace import Workspace

INSTRUCTIONS = (
    "Tools to inspect, edit and test one Python repository in a PatchPilot workspace. "
    "Paths are relative to the repository root. Existing tests, conftest.py, config, .git and .env "
    "files are protected. run_command and run_tests execute in a sandbox with no network."
)


class LazySandbox(Sandbox):
    """Start the wrapped sandbox on the first command, so read-only use needs no Docker."""

    def __init__(self, inner: Sandbox, setup: list[str] | None = None) -> None:
        super().__init__(inner.workspace)
        self.inner = inner
        self.setup = setup
        self.started = False

    def start(self, setup: list[str] | None = None) -> None:
        if not self.started:
            self.inner.start(setup if setup is not None else self.setup)
            self.started = True

    def exec(self, command: str, timeout: int) -> ExecResult:
        self.start()
        return self.inner.exec(command, timeout)

    def stop(self) -> None:
        if self.started:
            self.inner.stop()
            self.started = False


def build_server(ws: Workspace) -> MCPServer:
    server = MCPServer(name="patchpilot", instructions=INSTRUCTIONS)

    def run(name: str, args: dict[str, Any]) -> str:
        result = call_tool(ws, name, {k: v for k, v in args.items() if v is not None})
        if not result.ok:
            raise ToolError(result.for_model())
        return result.for_model()

    def list_files(path: str = ".", pattern: str | None = None) -> str:
        return run("list_files", {"path": path, "pattern": pattern})

    def search_code(query: str, path: str = ".", regex: bool = False) -> str:
        return run("search_code", {"query": query, "path": path, "regex": regex})

    def find_symbol(name: str) -> str:
        return run("find_symbol", {"name": name})

    def read_file(path: str, start: int = 1, end: int | None = None) -> str:
        return run("read_file", {"path": path, "start": start, "end": end})

    def replace_in_file(path: str, old: str, new: str) -> str:
        return run("replace_in_file", {"path": path, "old": old, "new": new})

    def create_file(path: str, content: str) -> str:
        return run("create_file", {"path": path, "content": content})

    def run_command(command: str, timeout: int | None = None) -> str:
        return run("run_command", {"command": command, "timeout": timeout})

    def run_tests(tests: list[str] | None = None) -> str:
        return run("run_tests", {"tests": tests})

    def git_diff() -> str:
        return run("git_diff", {})

    for fn in (list_files, search_code, find_symbol, read_file, replace_in_file, create_file,
               run_command, run_tests, git_diff):  # fmt: skip
        server.add_tool(fn, name=fn.__name__, description=TOOLS[fn.__name__].description)
    return server


def serve(repo: str, workdir: Path, in_place: bool = False) -> None:
    from patchpilot.config import load_settings
    from patchpilot.sandbox.base import default_setup
    from patchpilot.sandbox.docker import DockerSandbox
    from patchpilot.tools import git

    settings = load_settings()
    if in_place:
        root = Path(repo).resolve()
        base = git.git(root, "rev-parse", "HEAD").strip()
    else:
        root = workdir.resolve()
        base = git.prepare_workspace(repo, root)
    sandbox = LazySandbox(DockerSandbox(root, settings.sandbox), default_setup(root))
    ws = Workspace(root, sandbox, base, settings.limits)
    try:
        build_server(ws).run("stdio")
    finally:
        sandbox.stop()
