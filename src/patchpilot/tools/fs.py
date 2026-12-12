"""File tools: list, read, exact replace, create."""

from __future__ import annotations

from patchpilot.safety.paths import PathViolation, ProtectedPathError
from patchpilot.tools import git
from patchpilot.tools.workspace import ToolResult, Workspace

MAX_READ_LINES = 400


def list_files(ws: Workspace, path: str = ".", pattern: str | None = None) -> ToolResult:
    try:
        rel = ws.policy.relative(path or ".")
    except PathViolation as e:
        return ws.result(False, error=str(e))
    files = git.tracked_files(ws.root)
    untracked = git.git(ws.root, "ls-files", "--others", "--exclude-standard").splitlines()
    files = sorted(set(files) | set(untracked))
    if rel != ".":
        prefix = rel.rstrip("/") + "/"
        files = [f for f in files if f.startswith(prefix)]
    if pattern:
        import fnmatch

        files = [
            f
            for f in files
            if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(f.rsplit("/", 1)[-1], pattern)
        ]
    return ws.result(True, "\n".join(files) or "(no files)")


def read_file(ws: Workspace, path: str, start: int = 1, end: int | None = None) -> ToolResult:
    try:
        target = ws.policy.resolve(path)
    except PathViolation as e:
        return ws.result(False, error=str(e))
    if not target.is_file():
        return ws.result(False, error=f"not a file: {path}")
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, start)
    end = min(len(lines), end if end is not None else start + MAX_READ_LINES - 1)
    if end - start + 1 > MAX_READ_LINES:
        end = start + MAX_READ_LINES - 1
    body = "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))
    footer = f"\n[lines {start}-{end} of {len(lines)}]"
    return ws.result(True, body + footer)


def replace_in_file(ws: Workspace, path: str, old: str, new: str) -> ToolResult:
    try:
        target = ws.policy.check_writable(path)
    except (PathViolation, ProtectedPathError) as e:
        return ws.result(False, error=str(e))
    if not target.is_file():
        return ws.result(False, error=f"not a file: {path}")
    if not old:
        return ws.result(False, error="old must not be empty")
    with target.open(encoding="utf-8", newline="") as fh:
        text = fh.read()
    if "\r\n" in text:  # keep the file's line endings
        old = old.replace("\r\n", "\n").replace("\n", "\r\n")
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old)
    if count != 1:
        hint = (
            "not found; read the file again and copy the text exactly"
            if count == 0
            else (f"matches {count} times; include more surrounding lines to make it unique")
        )
        return ws.result(False, error=f"old text {hint}")
    target.write_text(text.replace(old, new, 1), encoding="utf-8", newline="")
    return ws.result(True, f"replaced 1 occurrence in {ws.policy.relative(path)}")


def create_file(ws: Workspace, path: str, content: str) -> ToolResult:
    try:
        target = ws.policy.check_writable(path)
    except (PathViolation, ProtectedPathError) as e:
        return ws.result(False, error=str(e))
    if target.exists():
        return ws.result(False, error=f"{path} already exists; use replace_in_file")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="")
    return ws.result(True, f"created {ws.policy.relative(path)}")
