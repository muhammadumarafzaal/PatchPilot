"""Tool registry: JSON schemas (for LLM tool calling and MCP) and dispatch."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from patchpilot.tools import fs, run, search
from patchpilot.tools import git as gitmod
from patchpilot.tools.workspace import ToolResult, Workspace


def git_diff(ws: Workspace) -> ToolResult:
    return ws.result(True, gitmod.diff(ws.root, ws.base_commit) or "(no changes)")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., ToolResult]
    writes: bool = False

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


_S = {"type": "string"}
_I = {"type": "integer"}

TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec(
            "list_files",
            "List repository files, optionally under a directory and filtered by a glob like '*.py'.",
            _obj({"path": _S, "pattern": _S}, []),
            fs.list_files,
        ),
        ToolSpec(
            "search_code",
            "Search file contents (ripgrep). Returns path:line:text. Set regex=true for a regular expression.",
            _obj({"query": _S, "path": _S, "regex": {"type": "boolean"}}, ["query"]),
            search.search_code,
        ),
        ToolSpec(
            "find_symbol",
            "Find where a Python class or function (or Class.method) is defined, and where it is used.",
            _obj({"name": _S}, ["name"]),
            search.find_symbol,
        ),
        ToolSpec(
            "read_file",
            "Read a file with line numbers. Use start/end (1-based, inclusive) for large files; max 400 lines.",
            _obj({"path": _S, "start": _I, "end": _I}, ["path"]),
            fs.read_file,
        ),
        ToolSpec(
            "replace_in_file",
            "Replace an exact snippet of a file. `old` must match exactly once, including indentation. "
            "Keep edits small. Existing tests, conftest.py, config and .git are protected.",
            _obj({"path": _S, "old": _S, "new": _S}, ["path", "old", "new"]),
            fs.replace_in_file,
            writes=True,
        ),
        ToolSpec(
            "create_file",
            "Create a new file. Fails if it exists.",
            _obj({"path": _S, "content": _S}, ["path", "content"]),
            fs.create_file,
            writes=True,
        ),
        ToolSpec(
            "run_command",
            "Run a shell command in the sandbox (no network). Use for quick checks like `python -c ...`.",
            _obj({"command": _S, "timeout": _I}, ["command"]),
            run.run_command,
        ),
        ToolSpec(
            "run_tests",
            "Run pytest in the sandbox. Pass test ids or paths in `tests`, or none for the whole suite.",
            _obj({"tests": {"type": "array", "items": _S}}, []),
            run.run_tests,
        ),
        ToolSpec(
            "git_diff", "Show the current diff against the base commit.", _obj({}, []), git_diff
        ),
    ]
}


def call_tool(ws: Workspace, name: str, arguments: dict[str, Any] | str) -> ToolResult:
    """Dispatch a tool call. Never raises for bad input: errors become a failed ToolResult."""
    spec = TOOLS.get(name)
    if spec is None:
        return ToolResult(False, error=f"unknown tool {name!r}; available: {', '.join(TOOLS)}")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as e:
            return ToolResult(False, error=f"arguments are not valid JSON: {e}")
    if not isinstance(arguments, dict):
        return ToolResult(False, error="arguments must be a JSON object")
    allowed = set(spec.parameters["properties"])
    unknown = set(arguments) - allowed
    if unknown:
        return ToolResult(
            False, error=f"unknown arguments {sorted(unknown)}; allowed: {sorted(allowed)}"
        )
    missing = [r for r in spec.parameters["required"] if r not in arguments]
    if missing:
        return ToolResult(False, error=f"missing arguments {missing}")
    try:
        return spec.fn(ws, **arguments)
    except TypeError as e:
        return ToolResult(False, error=f"bad arguments: {e}")
    except Exception as e:  # tool bugs must not crash the run
        return ToolResult(False, error=f"{type(e).__name__}: {e}")


def schemas(names: list[str] | None = None) -> list[dict[str, Any]]:
    return [t.openai_schema() for n, t in TOOLS.items() if names is None or n in names]
