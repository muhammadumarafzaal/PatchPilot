"""Static checks on a unified diff: protected files, test tampering, hardcoding, scope."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from patchpilot.safety.paths import PathPolicy, is_test_path


@dataclass
class FileChange:
    path: str
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    is_new: bool = False
    is_deleted: bool = False


@dataclass
class DiffFinding:
    kind: Literal["protected_file", "test_tampering", "hardcoding", "unrelated", "large_diff"]
    path: str
    detail: str
    severity: Literal["block", "warn"]

    def __str__(self) -> str:
        return f"[{self.severity}] {self.kind} {self.path}: {self.detail}"


def parse_diff(diff: str) -> list[FileChange]:
    files: list[FileChange] = []
    cur: FileChange | None = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            cur = FileChange(path=m.group(2) if m else line[11:])
            files.append(cur)
        elif cur is None:
            continue
        elif line.startswith("new file mode"):
            cur.is_new = True
        elif line.startswith("deleted file mode"):
            cur.is_deleted = True
        elif line.startswith(("+++ ", "--- ")):
            continue
        elif line.startswith("+"):
            cur.added.append(line[1:])
        elif line.startswith("-"):
            cur.removed.append(line[1:])
    return files


_TAMPER = [
    (
        re.compile(r"pytest\.(skip|xfail|importorskip)\b|mark\.(skip|skipif|xfail)\b"),
        "skips or xfails tests",
    ),
    (re.compile(r"\bsys\.exit\(|\bos\._exit\("), "exits the process"),
    (
        re.compile(r"pytest_collection_modifyitems|pytest_runtest_|pytest_configure"),
        "pytest hook in source",
    ),
    (re.compile(r"unittest\.mock\.patch|monkeypatch"), "mocking inside source code"),
]
_HARDCODE = [
    (
        re.compile(r"PYTEST_CURRENT_TEST|[\"']pytest[\"']\s+in\s+sys\.modules"),
        "detects the test runner",
    ),
    (re.compile(r"\binspect\.stack\(|\bsys\._getframe\("), "inspects the call stack"),
    (re.compile(r"__name__\s*==\s*[\"']test"), "special-cases tests"),
]


def check_diff(
    diff: str,
    policy: PathPolicy,
    relevant_files: Iterable[str] | None = None,
    max_changed_lines: int = 400,
    allowed_new_tests: Iterable[str] = (),
) -> list[DiffFinding]:
    findings: list[DiffFinding] = []
    relevant = set(relevant_files or [])
    allowed = set(allowed_new_tests)
    total = 0
    for fc in parse_diff(diff):
        total += len(fc.added) + len(fc.removed)
        reason = policy.protected_reason(fc.path)
        if reason:
            kind = "test_tampering" if reason == "existing test file" else "protected_file"
            findings.append(DiffFinding(kind, fc.path, f"modifies {reason}", "block"))
            continue
        source = not is_test_path(fc.path)
        for line in fc.added:
            for pat, why in _HARDCODE:
                if pat.search(line):
                    findings.append(
                        DiffFinding("hardcoding", fc.path, f"{why}: {line.strip()[:120]}", "block")
                    )
            if source:
                for pat, why in _TAMPER:
                    if pat.search(line):
                        findings.append(
                            DiffFinding(
                                "test_tampering", fc.path, f"{why}: {line.strip()[:120]}", "block"
                            )
                        )
        if fc.is_new and is_test_path(fc.path) and fc.path not in allowed:
            findings.append(DiffFinding("unrelated", fc.path, "adds a new test file", "warn"))
        if relevant and fc.path not in relevant and not fc.is_new:
            findings.append(DiffFinding("unrelated", fc.path, "file was not in the plan", "warn"))
    if total > max_changed_lines:
        findings.append(DiffFinding("large_diff", "*", f"{total} changed lines", "warn"))
    return findings


def blocking(findings: Iterable[DiffFinding]) -> list[DiffFinding]:
    return [f for f in findings if f.severity == "block"]
