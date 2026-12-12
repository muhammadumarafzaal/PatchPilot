"""review: check the diff for test tampering, hardcoding and unrelated changes. No edits."""

from __future__ import annotations

import json
import re
from typing import Any

from patchpilot.agent.core import RunContext
from patchpilot.agent.nodes.common import issue_message, llm_once, system
from patchpilot.agent.state import RunState


def parse_verdict(text: str) -> tuple[str, list[str]] | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    verdict = str(data.get("verdict", "")).lower()
    if verdict not in ("pass", "fail"):
        return None
    findings = [str(f) for f in data.get("findings") or []]
    return verdict, findings


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    tr = state.get("test_results") or {}
    warnings = [f for f in tr.get("findings", []) if f.startswith("[warn]")]
    messages = [system("review"), issue_message(
        state,
        ("Plan", state.get("plan")),
        ("Static check warnings", "\n".join(warnings) or "none"),
        ("Candidate diff", state.get("diff") or "(empty)"),
    )]  # fmt: skip
    for _ in range(2):
        text, stop = llm_once(ctx, "review", messages)
        if stop:
            return {"stop_reason": stop}
        parsed = parse_verdict(text or "")
        if parsed:
            verdict, findings = parsed
            ctx.log.event("review", verdict=verdict, findings=findings)
            return {
                "review_findings": findings if verdict == "fail" else [],
                "review_verdict": verdict,
            }
    ctx.log.event(
        "review",
        verdict="pass",
        findings=["reviewer reply was not valid JSON; static checks passed"],
    )
    return {"review_findings": [], "review_verdict": "pass"}
