"""explore: find relevant files by search and symbols (read-only)."""

from __future__ import annotations

import json
import re
from typing import Any

from patchpilot.agent.core import RunContext, tool_loop
from patchpilot.agent.nodes.common import issue_message, loop_stop, system
from patchpilot.agent.state import RunState
from patchpilot.llm.base import ToolCall
from patchpilot.safety.paths import is_test_path

TOOLS = ["list_files", "search_code", "find_symbol", "read_file"]


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    read: list[str] = []

    def track(tc: ToolCall, _result: str) -> None:
        if tc.name == "read_file":
            try:
                path = json.loads(tc.arguments).get("path")
            except (json.JSONDecodeError, AttributeError):
                return
            if path and path not in read:
                read.append(path)

    messages = [system("explore"), issue_message(state)]
    loop = tool_loop(ctx, messages, TOOLS, node="explore", max_steps=12, on_tool=track)
    summary = (
        loop.summary
        if loop.finished
        else "\n".join(m.content or "" for m in messages[-3:] if m.role == "assistant")
    )
    mentioned = re.findall(r"([\w./-]+\.py)", summary or "")
    relevant = []
    for p in mentioned + read:
        p = p.lstrip("./")
        if p not in relevant and (ctx.ws.root / p).is_file() and not is_test_path(p):
            relevant.append(p)
    return {"explore_summary": summary or "(explorer gave no summary)", "relevant_files": relevant[:10],
            **loop_stop(loop.reason, loop.summary)}  # fmt: skip
