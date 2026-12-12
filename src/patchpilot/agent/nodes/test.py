"""test: run the repro test, then the suite. No LLM."""

from __future__ import annotations

import hashlib
from typing import Any

from patchpilot.agent.core import REPRO_PATH, RunContext, verify
from patchpilot.agent.state import RunState


def run(state: RunState, ctx: RunContext) -> dict[str, Any]:
    repro = state.get("repro_test") or {}
    path = ctx.ws.root / REPRO_PATH
    content = repro.get("content")
    if content:
        # Integrity: whatever happened during edit, test against the test the reproducer wrote.
        path.write_text(content, encoding="utf-8", newline="")
    elif path.exists():
        path.unlink()
    v = verify(
        ctx,
        state.get("attempt", 1),
        state.get("relevant_files"),
        require_repro=bool(repro.get("content")),
    )
    digest = hashlib.sha256(v.diff.encode()).hexdigest()[:16]
    failed = list(state.get("failed_diffs") or [])
    results = v.to_dict()
    if not v.passed:
        if digest in failed:
            results["reason"] += " (identical to an earlier failed patch)"
        else:
            failed.append(digest)
    return {"test_results": results, "diff": v.diff, "failed_diffs": failed}
