"""Host-side git helpers. Git runs with hooks and fsmonitor disabled so repository config
cannot execute code on the host."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

SAFE_GIT = [
    "git",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "protocol.file.allow=always",
    "-c",
    "core.autocrlf=false",
    "-c",
    "user.name=PatchPilot",
    "-c",
    "user.email=patchpilot@localhost",
    "-c",
    "commit.gpgsign=false",
]

# Build and test artifacts that must never show up in a diff.
EXCLUDES = [
    "__pycache__/",
    "*.py[cod]",
    "*.egg-info/",
    ".pytest_cache/",
    ".venv/",
    "build/",
    ".eggs/",
    ".coverage",
]


class GitError(Exception):
    pass


def git(
    cwd: Path, *args: str, check: bool = True, input: str | None = None, timeout: int = 300
) -> str:
    # Bytes, not text mode: text mode on Windows rewrites line endings and corrupts patches.
    proc = subprocess.run(
        [*SAFE_GIT, *args],
        cwd=cwd,
        capture_output=True,
        input=input.encode("utf-8") if input is not None else None,
        timeout=timeout,
    )
    stderr = proc.stderr.decode("utf-8", "replace")
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args[:2])} failed: {stderr.strip()[-1500:]}")
    return proc.stdout.decode("utf-8", "replace")


def prepare_workspace(source: str, dest: Path, base_commit: str | None = None) -> str:
    """Make a disposable copy of ``source`` (local path or git URL) at ``dest``.

    Returns the base commit SHA. A local directory that is not a git repo is committed as-is.
    """
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    src_path = Path(source)
    if src_path.is_dir() and not (src_path / ".git").exists():
        shutil.copytree(
            src_path, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
        )
        git(dest, "init", "-q", "-b", "main")
        git(dest, "add", "-A")
        git(dest, "commit", "-q", "-m", "base")
    else:
        git(dest.parent, "clone", "-q", "--no-hardlinks", source, dest.name)
        if base_commit:
            git(dest, "checkout", "-q", "--detach", base_commit)
    exclude = dest / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as fh:
        fh.write("\n" + "\n".join(EXCLUDES) + "\n")
    return git(dest, "rev-parse", "HEAD").strip()


def tracked_files(root: Path) -> list[str]:
    return [line for line in git(root, "ls-files", "-z").split("\0") if line]


def diff(root: Path, base: str, exclude: list[str] | None = None) -> str:
    """Working tree (including new untracked files) against ``base``."""
    git(root, "add", "-A", "-N")
    spec = ["--", "."] + [f":(exclude){p}" for p in exclude or []]
    return git(root, "diff", "--no-color", "--no-ext-diff", base, *spec)


def apply_patch(root: Path, patch: str) -> None:
    if not patch.strip():
        return
    if not patch.endswith("\n"):
        patch += "\n"
    git(root, "apply", "--whitespace=nowarn", "--recount", "-", input=patch)


def reset_hard(root: Path, base: str) -> None:
    git(root, "reset", "-q", "--hard", base)
    git(root, "clean", "-q", "-fd")
