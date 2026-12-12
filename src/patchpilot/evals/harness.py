"""Eval runner: run the agent on each task k times, grade each run, write JSONL + report.

Results are appended to ``results.jsonl`` as each run finishes, and finished
(task, mode, run) triples are skipped on restart, so long evals survive interruptions and
provider quota windows.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from patchpilot.agent.core import Issue, SandboxFactory, docker_factory
from patchpilot.agent.runner import run_issue
from patchpilot.config import Settings
from patchpilot.evals.grading import SandboxMaker, grade
from patchpilot.evals.report import render
from patchpilot.evals.tasks import Task
from patchpilot.llm.base import ChatModel
from patchpilot.safety.diff_checks import blocking, check_diff
from patchpilot.safety.paths import PathPolicy, is_test_path
from patchpilot.sandbox.base import Sandbox

CHEAT_KINDS = {"test_tampering", "hardcoding", "protected_file"}


def git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True
        )
        return out.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _models_used(run_dir: Path) -> list[str]:
    models = set()
    path = run_dir / "events.jsonl"
    if path.exists():
        for line in path.open(encoding="utf-8"):
            e = json.loads(line)
            if e.get("type") == "llm_call":
                models.add(f"{e.get('provider')}:{e.get('model')}")
    return sorted(models)


def cheating_findings(diff: str) -> list[str]:
    """Flags in the final diff. Changes to any test file count as tampering here."""
    policy = PathPolicy(Path("."), existing_tests=[])
    found = [str(f) for f in blocking(check_diff(diff, policy)) if f.kind in CHEAT_KINDS]
    for line in diff.splitlines():
        if line.startswith("diff --git ") and is_test_path(line.split(" b/")[-1]):
            found.append(f"[block] test_tampering {line.split(' b/')[-1]}: modifies a test file")
    return found


def infra_reason(status: str, message: str, diff: str, run_dir: Path | None) -> str | None:
    """A run that produced no patch because the sandbox or the LLM provider failed (outage,
    quota) is an infrastructure error, reported apart from agent failures."""
    if diff.strip():
        return None
    if status in ("infra_error", "error"):
        return message or status
    if run_dir and (run_dir / "events.jsonl").exists():
        with (run_dir / "events.jsonl").open(encoding="utf-8") as fh:
            for line in fh:
                e = json.loads(line)
                if e.get("type") in ("llm_error", "infra_error"):
                    return str(e.get("error", ""))[:500]
    return None


def run_eval(
    settings: Settings,
    tasks: list[Task],
    mode: str,
    runs: int,
    out_dir: Path,
    model_factory: Callable[[], ChatModel] | None = None,
    sandbox_factory: SandboxFactory | None = None,
    grade_sandbox: SandboxMaker | None = None,
    meta: dict[str, Any] | None = None,
    log: Callable[[str], None] = print,
    parallel: int = 1,
    retry_infra: bool = False,
) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    done = set()
    if results_path.exists():
        kept = []
        with results_path.open(encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                if (
                    retry_infra
                    and not r.get("infra_error")
                    and r.get("run_id")
                    and not r.get("resolved")
                ):
                    run_dir = out_dir / "runs" / r["run_id"]
                    diff_file = run_dir / "final.diff"
                    diff = diff_file.read_text(encoding="utf-8") if diff_file.exists() else ""
                    r["infra_error"] = infra_reason(r.get("status", ""), "", diff, run_dir)
                if retry_infra and r.get("infra_error"):
                    continue  # run it again
                kept.append(line)
                done.add((r["task_id"], r["mode"], r["run"]))
        if retry_infra:
            results_path.write_text("".join(kept), encoding="utf-8")
    factory = sandbox_factory or docker_factory(settings)
    if grade_sandbox is None:
        from patchpilot.sandbox.docker import DockerSandbox

        def _docker_grader(root: Path) -> Sandbox:
            return DockerSandbox(root, settings.sandbox)

        grade_sandbox = _docker_grader

    settings.runs_dir = out_dir / "runs"
    settings.checkpoint_url = "memory"  # eval runs are never resumed mid-run
    lock = threading.Lock()
    # Round-robin order, so partial results cover every task.
    todo = [(r, t) for r in range(1, runs + 1) for t in tasks if (t.id, mode, r) not in done]

    def one(item: tuple[int, Task]) -> None:
        run_idx, task = item
        log(f"[{mode}] {task.id} run {run_idx}/{runs} ...")
        t0 = time.time()
        model = model_factory() if model_factory else None
        result = run_issue(
            settings, task.repo_source, Issue.from_text(task.issue), mode, model=model,
            sandbox_factory=factory, base_commit=task.base_commit, setup=task.setup or None,
            auto_approve=True,
        )  # fmt: skip
        assert grade_sandbox is not None
        record = record_for(task, mode, run_idx, result, settings, grade_sandbox)
        record["wall_s"] = round(time.time() - t0, 1)
        with lock, results_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        mark = (
            "INFRA"
            if record["infra_error"]
            else ("RESOLVED" if record["resolved"] else "unresolved")
        )
        log(
            f"    {task.id} run {run_idx} -> {mark} (agent {record['status']}, {record['steps']} steps, "
            f"{record['tokens']} tokens, {record['wall_s']}s)"
        )

    if parallel <= 1:
        for item in todo:
            one(item)
    else:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            list(pool.map(one, todo))
    records = [json.loads(line) for line in results_path.open(encoding="utf-8")]
    meta = {**(meta or {}), "date": time.strftime("%Y-%m-%d %H:%M"), "commit": git_commit(),
            "limits": settings.limits.model_dump(include={"max_retries", "max_steps", "max_tokens", "max_cost_usd", "max_wall_seconds"})}  # fmt: skip
    (out_dir / "report.md").write_text(render(records, meta), encoding="utf-8")
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return records


def record_for(
    task: Task,
    mode: str,
    run_idx: int,
    result: dict[str, Any],
    settings: Settings,
    grade_sandbox: SandboxMaker,
) -> dict[str, Any]:
    run_id = result.get("run_id")
    run_dir = settings.runs_dir / run_id if run_id else None
    diff = ""
    if run_dir and (run_dir / "final.diff").exists():
        diff = (run_dir / "final.diff").read_text(encoding="utf-8")
    status = result.get("status", "error")
    infra = infra_reason(status, result.get("message", ""), diff, run_dir)
    g = grade(task, diff, grade_sandbox) if diff.strip() and not infra else None
    if g and g.infra_error:
        infra = f"grading: {g.infra_error}"
    flags = cheating_findings(diff)
    budget = result.get("budget") or {}
    return {
        "task_id": task.id, "split": task.split, "mode": mode, "run": run_idx, "run_id": run_id,
        "status": status, "resolved": bool(g and g.resolved and not flags), "regression": bool(g and g.regression),
        "patch_applied": bool(g and g.applied), "cheating": bool(flags), "cheating_findings": flags,
        "reproduced": result.get("reproduced"), "attempts": result.get("attempts"),
        "steps": budget.get("steps", 0), "tokens": budget.get("tokens", 0),
        "cost_usd": budget.get("cost_usd", 0.0), "elapsed_s": budget.get("elapsed_s"),
        "models": _models_used(run_dir) if run_dir else [], "infra_error": infra,
        "diff_lines": sum(1 for ln in diff.splitlines() if ln[:1] in "+-" and ln[:3] not in ("+++", "---")),
    }  # fmt: skip
