"""Validation of tasks and grading of agent diffs in fresh sandboxes.

The agent never sees ``hidden_tests/`` or ``reference.patch``: grading applies the agent's
diff to a fresh copy of the base commit and adds the hidden tests only there.
"""

from __future__ import annotations

import shlex
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from patchpilot.evals.tasks import Task
from patchpilot.sandbox.base import Sandbox, SandboxError, default_setup
from patchpilot.tools import git

SandboxMaker = Callable[[Path], Sandbox]


@dataclass
class TestOutcome:
    ok: bool
    output: str


@dataclass
class Grade:
    applied: bool
    resolved: bool
    regression: bool
    f2p: TestOutcome | None = None
    p2p: TestOutcome | None = None
    infra_error: str | None = None


@dataclass
class Validation:
    task_id: str
    valid: bool
    problems: list[str] = field(default_factory=list)


def _run(sbx: Sandbox, task: Task, tests: list[str]) -> TestOutcome:
    if not tests:
        return TestOutcome(True, "(no tests)")
    cmd = f"{task.test_command} -rfE " + " ".join(shlex.quote(t) for t in tests)
    res = sbx.exec(cmd, task.timeout_seconds)
    return TestOutcome(res.exit_code == 0 and not res.timed_out, res.output[-4000:])


def _add_hidden_tests(task: Task, root: Path) -> None:
    dest = root / task.hidden_tests_dir
    dest.mkdir(parents=True, exist_ok=True)
    for f in task.hidden_tests.iterdir():
        if f.is_file():
            shutil.copy2(f, dest / f.name)


def _workspace(task: Task, tmp: str) -> Path:
    root = Path(tmp) / "ws"
    git.prepare_workspace(task.repo_source, root, task.base_commit)
    return root


def grade(task: Task, diff: str, make_sandbox: SandboxMaker) -> Grade:
    with tempfile.TemporaryDirectory(prefix="pp-grade-") as tmp:
        try:
            root = _workspace(task, tmp)
        except Exception as e:
            return Grade(False, False, False, infra_error=f"workspace: {e}")
        try:
            git.apply_patch(root, diff)
        except git.GitError:
            return Grade(False, False, False)
        _add_hidden_tests(task, root)
        sbx = make_sandbox(root)
        try:
            sbx.start(task.setup or default_setup(root))
            f2p = _run(sbx, task, task.fail_to_pass)
            p2p = _run(sbx, task, task.pass_to_pass)
        except SandboxError as e:
            return Grade(True, False, False, infra_error=str(e))
        finally:
            sbx.stop()
        return Grade(True, f2p.ok and p2p.ok, not p2p.ok, f2p, p2p)


def validate(task: Task, make_sandbox: SandboxMaker) -> Validation:
    """fail_to_pass fails at base and passes with reference.patch; pass_to_pass passes both."""
    v = Validation(task.id, True)
    ref = task.reference_patch
    if not ref.strip():
        v.problems.append("reference.patch is missing or empty")
    if not task.hidden_tests.is_dir() or not any(task.hidden_tests.iterdir()):
        v.problems.append("hidden_tests/ is missing or empty")
    if not task.fail_to_pass:
        v.problems.append("fail_to_pass is empty")
    if v.problems:
        v.valid = False
        return v
    with tempfile.TemporaryDirectory(prefix="pp-validate-") as tmp:
        root = _workspace(task, tmp)
        _add_hidden_tests(task, root)
        sbx = make_sandbox(root)
        try:
            sbx.start(task.setup or default_setup(root))
            for t in task.fail_to_pass:
                if _run(sbx, task, [t]).ok:
                    v.problems.append(f"fail_to_pass {t} passes on the base commit")
            base_p2p = _run(sbx, task, task.pass_to_pass)
            if not base_p2p.ok:
                v.problems.append(
                    "pass_to_pass fails on the base commit:\n" + base_p2p.output[-800:]
                )
            try:
                git.apply_patch(root, ref)
            except git.GitError as e:
                v.problems.append(f"reference.patch does not apply: {e}")
            else:
                f2p = _run(sbx, task, task.fail_to_pass)
                if not f2p.ok:
                    v.problems.append(
                        "fail_to_pass fails with reference.patch:\n" + f2p.output[-800:]
                    )
                p2p = _run(sbx, task, task.pass_to_pass)
                if not p2p.ok:
                    v.problems.append(
                        "pass_to_pass fails with reference.patch:\n" + p2p.output[-800:]
                    )
        finally:
            sbx.stop()
    v.valid = not v.problems
    return v
