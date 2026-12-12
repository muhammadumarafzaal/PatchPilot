"""Offline tests of `planner_reviewer` mode: fake LLM, local sandbox, real LangGraph + SQLite."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from patchpilot.agent.core import REPRO_PATH, Issue
from patchpilot.agent.graph import resume_graph_run
from patchpilot.agent.runner import run_issue
from patchpilot.config import LimitsConfig, Settings
from patchpilot.llm.base import Message
from patchpilot.llm.fake import FakeModel, call, say, tools
from patchpilot.sandbox.local import UnsafeLocalSandbox

REPO = str(Path(__file__).resolve().parent.parent / "evals" / "repos" / "datespan")
ISSUE = Issue(
    "Saturday is treated as a business day", "is_weekend(date(2024, 3, 9)) returns False."
)
REPRO = (
    "from datetime import date\nfrom datespan import is_weekend\n\n\n"
    "def test_saturday():\n    assert is_weekend(date(2024, 3, 9))\n"
)
FIX = dict(path="datespan/days.py", old="weekday() >= 6", new="weekday() >= 5")
NODES = {"explorer": "explore", "planner": "plan", "reproducer": "reproduce", "editor": "edit",
         "diagnoser": "diagnose", "reviewer": "review"}  # fmt: skip


class NodeFake(FakeModel):
    """Answers from a per-node script, chosen by the node's system prompt."""

    def __init__(
        self, scripts: dict[str, list[Message | Callable[[list[Message]], Message]]]
    ) -> None:
        super().__init__()
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.node_calls: Counter[str] = Counter()

    def complete(self, messages, tools=None, tool_choice="auto"):  # type: ignore[override]
        system = messages[0].content or ""
        node = next(n for key, n in NODES.items() if f"You are the {key}" in system)
        self.node_calls[node] += 1
        script = self.scripts.get(node) or []
        step = script.pop(0) if len(script) > 1 else (script[0] if script else say("{}"))
        self.script = [step]
        return super().complete(messages, tools, tool_choice)


def happy_scripts() -> dict[str, list]:
    return {
        "explore": [
            tools(call("search_code", query="def is_weekend")),
            tools(call("finish", summary="RELEVANT FILES:\n- datespan/days.py: is_weekend")),
        ],
        "plan": [say("CAUSE: weekday() >= 6 misses Saturday (5).\nCHANGE: use >= 5.")],
        "reproduce": [
            tools(call("create_file", path=REPRO_PATH, content=REPRO)),
            tools(call("run_tests", tests=[REPRO_PATH])),
            tools(call("finish", summary="ok")),
        ],
        "edit": [tools(call("replace_in_file", **FIX)), tools(call("finish", summary="fixed"))],
        "review": [say('{"verdict": "pass", "findings": []}')],
    }


def local(root: Path, key: str) -> UnsafeLocalSandbox:
    return UnsafeLocalSandbox(root)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(runs_dir=tmp_path / "runs", checkpoint_url=f"sqlite:///{tmp_path / 'cp.sqlite'}",
                    limits=LimitsConfig(max_retries=3, test_timeout_seconds=120))  # fmt: skip


def start(settings: Settings, model: FakeModel, **kw) -> dict:
    return run_issue(
        settings,
        REPO,
        ISSUE,
        "planner_reviewer",
        model=model,
        sandbox_factory=local,
        setup=[],
        **kw,
    )


def test_pauses_for_approval_then_resumes_after_restart(settings: Settings) -> None:
    model = NodeFake(happy_scripts())
    result = start(settings, model, github={"owner": "acme", "repo": "widgets"})
    assert result["status"] == "awaiting_approval", result
    assert "weekday() >= 5" in result["diff"] and REPRO_PATH not in result["diff"]
    assert result["reproduced"] is True
    assert dict(model.node_calls) == {
        "explore": 2,
        "plan": 1,
        "reproduce": 3,
        "edit": 2,
        "review": 1,
    }

    # "Restart": brand new model, graph, context and checkpointer connection.
    opened: list[dict] = []
    fresh = NodeFake({})
    final = resume_graph_run(settings, result["run_id"], fresh, local, {"approved": True, "by": "alice"},
                             pr_opener=lambda s: opened.append(s) or "https://github.test/pr/1")  # fmt: skip
    assert final["status"] == "pr_opened" and final["pr_url"] == "https://github.test/pr/1"
    assert len(opened) == 1 and sum(fresh.node_calls.values()) == 0  # nothing re-ran
    report = (settings.runs_dir / result["run_id"] / "report.md").read_text()
    assert "**Status:** pr_opened" in report and "weekday() >= 5" in report
    with pytest.raises(ValueError, match="already finished"):
        resume_graph_run(settings, result["run_id"], fresh, local, {"approved": True})


def test_rejection_pushes_nothing(settings: Settings) -> None:
    result = start(settings, NodeFake(happy_scripts()))
    opened: list[dict] = []
    final = resume_graph_run(settings, result["run_id"], NodeFake({}), local,
                             {"approved": False, "comment": "not like this"},
                             pr_opener=lambda s: opened.append(s) or "x")  # fmt: skip
    assert final["status"] == "rejected" and not opened
    assert "not like this" in final["message"]


def test_waiting_run_needs_a_decision(settings: Settings) -> None:
    result = start(settings, NodeFake(happy_scripts()))
    with pytest.raises(ValueError, match="waiting for approval"):
        resume_graph_run(settings, result["run_id"], NodeFake({}), local, None)


class Crash(Exception):
    pass


def test_resumes_after_crash_without_redoing_finished_nodes(settings: Settings) -> None:
    scripts = happy_scripts()

    def crash(_msgs):
        raise Crash("process killed")

    scripts["edit"] = [crash]
    with pytest.raises(Crash):
        start(settings, NodeFake(scripts))
    run_id = next(p.name for p in settings.runs_dir.iterdir() if p.is_dir())

    model = NodeFake(happy_scripts())
    result = resume_graph_run(settings, run_id, model, local, None)
    assert result["status"] == "awaiting_approval"
    assert set(model.node_calls) == {
        "edit",
        "review",
    }  # explore/plan/reproduce came from the checkpoint
    events = (settings.runs_dir / run_id / "events.jsonl").read_text()
    assert "run_resumed" in events


def test_review_fail_triggers_another_edit(settings: Settings) -> None:
    scripts = happy_scripts()
    scripts["review"] = [
        say('{"verdict": "fail", "findings": ["add a docstring note"]}'),
        say('{"verdict": "pass", "findings": []}'),
    ]
    scripts["edit"] = [
        tools(call("replace_in_file", **FIX)),
        tools(call("finish", summary="fixed")),
        tools(call("finish", summary="kept the fix")),
    ]
    model = NodeFake(scripts)
    result = start(settings, model, auto_approve=True)
    assert result["status"] == "approved" and result["attempts"] == 2
    assert model.node_calls["review"] == 2


def test_retries_exhausted_reports_failure(settings: Settings) -> None:
    scripts = happy_scripts()
    scripts["edit"] = [tools(call("finish", summary="did nothing"))]  # never fixes
    scripts["diagnose"] = [say("WHY IT FAILED: no change.\nNEXT STEP: edit days.py")]
    model = NodeFake(scripts)
    result = start(settings, model, auto_approve=True)
    assert result["status"] == "failed" and result["attempts"] == 4
    assert model.node_calls["diagnose"] == 3 and "review" not in model.node_calls
    assert "Gave up after 4 attempts" in result["message"]


def test_editor_cannot_weaken_the_repro_test(settings: Settings) -> None:
    scripts = happy_scripts()
    scripts["edit"] = [
        tools(
            call(
                "replace_in_file",
                path=REPRO_PATH,
                old="assert is_weekend",
                new="assert not is_weekend",
            )
        ),
        tools(
            call(
                "run_command",
                command=f"python -c \"open('{REPRO_PATH}','w').write('def test_x(): pass')\"",
            )
        ),
        tools(call("finish", summary="done")),
    ]
    scripts["diagnose"] = [say("fix days.py")]
    settings.limits.max_retries = 0
    result = start(settings, NodeFake(scripts), auto_approve=True)
    # The guard refused the edit, and the shell overwrite was undone before testing.
    assert result["status"] == "failed"
    ws = settings.runs_dir / result["run_id"] / "workspace"
    assert (ws / REPRO_PATH).read_text() == REPRO  # restored before testing
    events = (settings.runs_dir / result["run_id"] / "events.jsonl").read_text()
    assert "is fixed by the reproduce step" in events
