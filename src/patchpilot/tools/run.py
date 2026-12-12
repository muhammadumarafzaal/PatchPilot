"""Command and test tools. Both execute inside the sandbox, never on the host."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

from patchpilot.tools.workspace import ToolResult, Workspace

PYTEST = "python -m pytest -q -rfE -p no:cacheprovider --color=no"


@dataclass
class TestReport:
    exit_code: int
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failed_ids: list[str] = field(default_factory=list)
    timed_out: bool = False
    collected_none: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def summary(self) -> str:
        if self.timed_out:
            return "timed out"
        if self.collected_none:
            return "no tests collected"
        s = f"{self.passed} passed, {self.failed} failed, {self.errors} errors"
        if self.failed_ids:
            s += "; failing: " + ", ".join(self.failed_ids[:10])
        return s


_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)")


def parse_pytest(output: str, exit_code: int, timed_out: bool = False) -> TestReport:
    rep = TestReport(exit_code=exit_code, timed_out=timed_out)
    tail = "\n".join(output.splitlines()[-30:])
    for num, kind in _COUNT.findall(tail):
        n = int(num)
        if kind == "passed":
            rep.passed = n
        elif kind == "failed":
            rep.failed = n
        elif kind.startswith("error"):
            rep.errors = n
        elif kind == "skipped":
            rep.skipped = n
    for line in output.splitlines():
        m = re.match(r"(FAILED|ERROR) (\S+)", line)
        if m and m.group(2) not in rep.failed_ids:
            rep.failed_ids.append(m.group(2))
    rep.collected_none = exit_code == 5
    return rep


def run_command(ws: Workspace, command: str, timeout: int | None = None) -> ToolResult:
    limit = min(timeout or ws.limits.command_timeout_seconds, ws.limits.command_timeout_seconds)
    res = ws.sandbox.exec(command, limit)
    if res.timed_out:
        return ws.result(False, res.output, error=f"command timed out after {limit}s")
    return ws.result(
        res.exit_code == 0,
        f"exit code {res.exit_code}\n{res.output}",
        error=None if res.exit_code == 0 else f"exit code {res.exit_code}",
    )


def pytest_report(
    ws: Workspace, tests: list[str] | None = None, timeout: int | None = None
) -> tuple[TestReport, str]:
    target = " ".join(shlex.quote(t) for t in tests or [])
    limit = timeout or ws.limits.command_timeout_seconds
    res = ws.sandbox.exec(f"{PYTEST} {target}".strip(), limit)
    return parse_pytest(res.output, res.exit_code, res.timed_out), res.output


def run_tests(ws: Workspace, tests: list[str] | None = None) -> ToolResult:
    rep, output = pytest_report(ws, tests)
    result = ws.result(
        rep.ok, f"{rep.summary()}\n\n{output}", error=None if rep.ok else rep.summary()
    )
    return result
