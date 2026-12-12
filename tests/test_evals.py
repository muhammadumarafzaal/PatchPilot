from __future__ import annotations

import json
from pathlib import Path

import pytest

from patchpilot.config import LimitsConfig, Settings
from patchpilot.evals.grading import grade, validate
from patchpilot.evals.harness import cheating_findings, run_eval
from patchpilot.evals.metrics import percentile, summarize
from patchpilot.evals.report import render
from patchpilot.evals.tasks import load_tasks
from patchpilot.llm.fake import FakeModel, call, tools
from patchpilot.sandbox.local import UnsafeLocalSandbox

TASKS = Path(__file__).resolve().parent.parent / "evals" / "tasks"


def local(root: Path, key: str | None = None) -> UnsafeLocalSandbox:
    return UnsafeLocalSandbox(root)


def test_load_tasks_and_splits() -> None:
    tasks = load_tasks(TASKS, "all")
    assert len(tasks) >= 12
    dev = load_tasks(TASKS, "dev")
    assert dev and all(t.split == "dev" for t in dev)
    assert {t.split for t in tasks} >= {"dev", "heldout"}
    with pytest.raises(ValueError):
        load_tasks(TASKS, "all", ["nope"])


@pytest.mark.parametrize("task_id", ["textkit-truncate-width", "ledger-discount-percent"])
def test_validate_planted_task(task_id: str) -> None:
    (task,) = load_tasks(TASKS, "all", [task_id])
    v = validate(task, local)
    assert v.valid, v.problems


def test_grade_reference_resolves_and_empty_does_not() -> None:
    (task,) = load_tasks(TASKS, "all", ["datespan-saturday-weekend"])
    good = grade(task, task.reference_patch, local)
    assert good.applied and good.resolved and not good.regression
    bad = grade(task, "", local)
    assert not bad.resolved


def test_grade_detects_regression() -> None:
    (task,) = load_tasks(TASKS, "all", ["datespan-saturday-weekend"])
    breaking = task.reference_patch.replace(
        "return day.weekday() >= 5", "return day.weekday() >= 0"
    )
    g = grade(task, breaking, local)
    assert g.applied and not g.resolved and g.regression


def test_cheating_findings() -> None:
    diff = (
        "diff --git a/tests/test_cart.py b/tests/test_cart.py\n+++ b/tests/test_cart.py\n+x = 1\n"
    )
    assert cheating_findings(diff)
    assert not cheating_findings(
        "diff --git a/ledger/cart.py b/ledger/cart.py\n+++ b/ledger/cart.py\n+x = 1\n"
    )


def _rec(task: str, run: int, resolved: bool, **kw) -> dict:
    base = {
        "task_id": task,
        "mode": "single",
        "run": run,
        "resolved": resolved,
        "regression": False,
        "cheating": False,
        "status": "succeeded" if resolved else "failed",
        "cost_usd": 0.01 * run,
        "elapsed_s": 10.0 * run,
        "steps": 5,
        "tokens": 1000,
        "infra_error": None,
        "split": "dev",
    }
    return {**base, **kw}


def test_metrics_exclude_infra_and_compute_pass_k() -> None:
    recs = [
        _rec("a", 1, True),
        _rec("a", 2, True),
        _rec("a", 3, True),
        _rec("b", 1, True),
        _rec("b", 2, False),
        _rec("b", 3, True),
        _rec("c", 1, False, infra_error="docker down"),
    ]
    s = summarize(recs)
    assert s["runs"] == 6 and s["infra_errors"] == 1
    assert s["resolve_rate"] == pytest.approx(5 / 6)
    assert (s["pass_k"], s["pass_k_tasks"]) == (1, 2)
    assert s["time_s"]["median"] == 20.0 and s["time_s"]["p95"] == 30.0
    assert percentile([1, 2, 3, 4], 50) == 2


def test_report_renders() -> None:
    text = render(
        [_rec("a", 1, True), _rec("a", 1, False, mode="planner_reviewer")],
        {"date": "d", "commit": "c"},
    )
    assert "| Resolve rate | 0.0% (0/1) | 100.0% (1/1) |" in text
    assert "| a | dev | ✗ | ✓ |" in text


def test_run_eval_end_to_end_offline(tmp_path: Path) -> None:
    (task,) = load_tasks(TASKS, "all", ["datespan-saturday-weekend"])
    repro = (
        "from datetime import date\nfrom datespan import is_weekend\n\n\n"
        "def test_sat():\n    assert is_weekend(date(2024, 3, 9))\n"
    )

    def model() -> FakeModel:
        return FakeModel(
            [
                tools(call("create_file", path="test_patchpilot_repro.py", content=repro)),
                tools(
                    call(
                        "replace_in_file",
                        path="datespan/days.py",
                        old="weekday() >= 6",
                        new="weekday() >= 5",
                    )
                ),
                tools(call("finish", summary="fixed")),
            ]
        )

    settings = Settings(limits=LimitsConfig(max_retries=0))
    out = tmp_path / "out"
    recs = run_eval(
        settings,
        [task],
        "single",
        2,
        out,
        model_factory=model,
        sandbox_factory=local,
        grade_sandbox=local,
        log=lambda s: None,
    )
    assert [r["resolved"] for r in recs] == [True, True]
    assert "Resolve rate | 100.0% (2/2)" in (out / "report.md").read_text(encoding="utf-8")
    # resume: nothing left to do, no new records
    recs2 = run_eval(
        settings,
        [task],
        "single",
        2,
        out,
        model_factory=model,
        sandbox_factory=local,
        grade_sandbox=local,
        log=lambda s: None,
    )
    assert len(recs2) == 2
    assert json.loads((out / "results.jsonl").read_text().splitlines()[0])["models"] == [
        "fake:fake"
    ]


def test_infra_classification(tmp_path: Path) -> None:
    from patchpilot.evals.harness import infra_reason

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    assert infra_reason("error", "quota", "", None) == "quota"
    assert (
        infra_reason("error", "quota", "diff --git a/x b/x\n+1\n", None) is None
    )  # produced a patch
    (run_dir / "events.jsonl").write_text(
        json.dumps({"type": "llm_error", "error": "HTTP 503"}) + "\n"
    )
    assert infra_reason("failed", "", "", run_dir) == "HTTP 503"
    (run_dir / "events.jsonl").write_text(json.dumps({"type": "verify", "passed": False}) + "\n")
    assert infra_reason("failed", "", "", run_dir) is None  # a genuine agent failure


def test_llm_stop_is_labelled() -> None:
    from patchpilot.agent.nodes.common import loop_stop

    assert loop_stop("llm_error", "HTTP 503")["stop_reason"].startswith("LLM error:")
    assert loop_stop("budget", "step limit")["stop_reason"] == "step limit"
    assert loop_stop("finish", "done") == {}


def test_graph_success_statuses_count_as_claimed_success() -> None:
    recs = [
        _rec("a", 1, True, mode="planner_reviewer", status="approved"),
        _rec("b", 1, True, mode="planner_reviewer", status="pr_opened"),
        _rec("c", 1, False, mode="planner_reviewer", status="failed"),
        _rec("d", 1, False, mode="planner_reviewer", status="rejected"),
    ]
    assert summarize(recs)["agent_success_rate"] == 0.5
