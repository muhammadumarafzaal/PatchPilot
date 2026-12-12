"""The MCP server exposes the same tools with the same safety policy."""

from __future__ import annotations

from collections.abc import Callable

import anyio

from patchpilot.mcp_server import build_server
from patchpilot.tools.registry import TOOLS
from patchpilot.tools.workspace import Workspace


def test_mcp_tools(make_ws: Callable[..., Workspace]) -> None:
    from mcp import Client

    ws = make_ws()
    server = build_server(ws)

    async def main() -> dict:
        async with Client(server) as c:
            tools = await c.list_tools()
            read = await c.call_tool("read_file", {"path": "textkit/wrap.py", "start": 1, "end": 2})
            escape = await c.call_tool("read_file", {"path": "../../etc/passwd"})
            protected = await c.call_tool(
                "replace_in_file", {"path": "tests/test_wrap.py", "old": "wrap", "new": "x"}
            )
            tests = await c.call_tool("run_tests", {"tests": ["tests/test_wrap.py"]})
            return {"names": sorted(t.name for t in tools.tools), "read": read, "escape": escape,
                    "protected": protected, "tests": tests}  # fmt: skip

    out = anyio.run(main)
    assert out["names"] == sorted(TOOLS)

    def text(r) -> str:
        return "".join(getattr(c, "text", "") for c in r.content)

    assert not out["read"].is_error and "def wrap" in text(out["read"])
    assert out["escape"].is_error and "escapes the workspace" in text(out["escape"])
    assert out["protected"].is_error and "existing test file" in text(out["protected"])
    assert not out["tests"].is_error and "2 passed" in text(out["tests"])
