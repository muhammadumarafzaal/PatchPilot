"""Path policy: every tool path must resolve inside the workspace and writes must avoid
protected files (git metadata, existing tests, pytest/CI config, env files)."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable
from pathlib import Path, PurePosixPath


class PathViolation(Exception):
    """A path resolves outside the workspace."""


class ProtectedPathError(Exception):
    """A write targets a protected path."""


# Matched against the workspace-relative POSIX path and against the file name.
PROTECTED_PATTERNS: tuple[str, ...] = (
    ".git",
    ".git/*",
    "conftest.py",
    "*/conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
    "noxfile.py",
    ".coveragerc",
    ".github/*",
    ".gitlab-ci.yml",
    ".circleci/*",
    ".env",
    ".env.*",
    "*/.env",
    "*/.env.*",
)


def is_test_path(rel: str) -> bool:
    """Heuristic for pytest test files."""
    p = PurePosixPath(rel)
    name = p.name
    if not name.endswith(".py"):
        return False
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or any(part in ("tests", "test") for part in p.parts[:-1])
    )


class PathPolicy:
    def __init__(self, root: Path, existing_tests: Iterable[str] = ()) -> None:
        self.root = root.resolve()
        self.existing_tests = {self._norm(t) for t in existing_tests}

    @staticmethod
    def _norm(rel: str) -> str:
        return PurePosixPath(rel.replace("\\", "/")).as_posix()  # drops a leading "./"

    def resolve(self, path: str) -> Path:
        """Resolve ``path`` (relative to the workspace) following symlinks; reject escapes."""
        if not path or "\x00" in path:
            raise PathViolation("empty or invalid path")
        candidate = Path(path)
        if candidate.is_absolute() or candidate.drive or path.startswith(("/", "\\")):
            raise PathViolation(f"absolute paths are not allowed: {path}")
        resolved = (self.root / candidate).resolve()
        if resolved != self.root and not resolved.is_relative_to(self.root):
            raise PathViolation(f"path escapes the workspace: {path}")
        return resolved

    def relative(self, path: str) -> str:
        resolved = self.resolve(path)
        return resolved.relative_to(self.root).as_posix() or "."

    def protected_reason(self, rel: str) -> str | None:
        rel = self._norm(rel)
        name = PurePosixPath(rel).name
        for pat in PROTECTED_PATTERNS:
            if fnmatch.fnmatch(rel, pat) or (
                "/" not in pat and "*" not in pat and name == pat and pat != ".git"
            ):
                return f"protected file ({pat})"
        if rel.split("/")[0] == ".git":
            return "protected file (.git)"
        if rel in self.existing_tests:
            return "existing test file"
        return None

    def check_writable(self, path: str) -> Path:
        resolved = self.resolve(path)
        rel = resolved.relative_to(self.root).as_posix()
        reason = self.protected_reason(rel)
        if reason:
            raise ProtectedPathError(f"refusing to modify {rel}: {reason}")
        return resolved
