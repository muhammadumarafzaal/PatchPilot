"""reproduce: write a test that fails on the base commit. Kept out of the final diff."""

from __future__ import annotations

from typing import Any

from patchpilot.agent.core import REPRO_PATH, RunContext, tool_loop
from patchpilot.agent.nodes.common import issue_message, loop_stop, only_repro, system
from patchpilot.agent.state import RunState
from patchpilot.tools.run import pytest_report

TOOLS = [
    "list_files",
    "search_code",
    "find_symbol",
    "read_file",
    "create_file",
    "replace_in_file",
    "run_tests",
]


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    messages = [system("reproduce"), issue_message(state, ("Plan", state.get("plan")),
                                                   ("Explorer findings", state.get("explore_summary")))]  # fmt: skip
    loop = tool_loop(ctx, messages, TOOLS, node="reproduce", max_steps=10, write_guard=only_repro)
    path = ctx.ws.root / REPRO_PATH
    if not path.is_file():
        repro = {
            "path": REPRO_PATH,
            "content": "",
            "reproduced": None,
            "note": "no reproduction test was written",
        }
    else:
        rep, _ = pytest_report(ctx.ws, [REPRO_PATH])  # no source edits yet: this is the base commit
        reproduced = not rep.ok and not rep.collected_none
        note = (
            f"fails on base: {rep.summary()}"
            if reproduced
            else f"does NOT fail on base: {rep.summary()}"
        )
        repro = {
            "path": REPRO_PATH,
            "content": path.read_text(encoding="utf-8"),
            "reproduced": reproduced,
            "note": note,
        }
    ctx.log.event("reproduce", reproduced=repro["reproduced"], note=repro["note"])
    return {"repro_test": repro, **loop_stop(loop.reason, loop.summary)}
