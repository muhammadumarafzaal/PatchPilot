"""Code search with ripgrep (Python fallback) and symbol lookup with tree-sitter."""

from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from typing import Any

from patchpilot.safety.paths import PathViolation
from patchpilot.tools import git
from patchpilot.tools.workspace import ToolResult, Workspace

MAX_MATCHES = 80


def search_code(ws: Workspace, query: str, path: str = ".", regex: bool = False) -> ToolResult:
    try:
        rel = ws.policy.relative(path or ".")
    except PathViolation as e:
        return ws.result(False, error=str(e))
    rg = shutil.which("rg")
    if rg:
        args = [
            rg,
            "--line-number",
            "--no-heading",
            "--color=never",
            "--max-columns=200",
            "--max-count=20",
            "--glob=!.git",
        ]
        if not regex:
            args.append("--fixed-strings")
        args += ["--", query, rel]
        proc = subprocess.run(
            args,
            cwd=ws.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode not in (0, 1):
            return ws.result(False, error=proc.stderr.strip()[:500])
        lines = []
        for ln in proc.stdout.splitlines():
            fpath, _, rest = ln.partition(":")
            lines.append(fpath.replace("\\", "/").removeprefix("./") + ":" + rest)
    else:
        lines = _py_search(ws, query, rel, regex)
    total = len(lines)
    lines = sorted(lines)[:MAX_MATCHES]
    more = f"\n[{total - MAX_MATCHES} more matches not shown]" if total > MAX_MATCHES else ""
    return ws.result(True, ("\n".join(lines) or "(no matches)") + more)


def _py_search(ws: Workspace, query: str, rel: str, regex: bool) -> list[str]:
    pat = re.compile(query if regex else re.escape(query))
    out: list[str] = []
    for f in git.tracked_files(ws.root):
        if rel != "." and not f.startswith(rel.rstrip("/") + "/") and f != rel:
            continue
        try:
            text = (ws.root / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pat.search(line):
                out.append(f"{f}:{i}:{line[:200]}")
    return out


@lru_cache(maxsize=1)
def _parser() -> Any:
    import tree_sitter_python as tspython
    from tree_sitter import Language, Parser

    return Parser(Language(tspython.language()))


def _definitions(source: bytes) -> list[tuple[str, str, int, str]]:
    """(kind, qualified name, line, signature line) for classes and functions."""
    tree = _parser().parse(source)
    lines = source.decode("utf-8", "replace").splitlines()
    found: list[tuple[str, str, int, str]] = []

    def walk(node: Any, scope: list[str]) -> None:
        for child in node.children:
            target = child
            if child.type == "decorated_definition":
                target = child.child_by_field_name("definition") or child
            if target.type in ("function_definition", "class_definition"):
                name_node = target.child_by_field_name("name")
                if name_node is None:
                    continue
                name = name_node.text.decode()
                row = target.start_point[0]
                kind = "class" if target.type == "class_definition" else "def"
                found.append((kind, ".".join([*scope, name]), row + 1, lines[row].strip()))
                body = target.child_by_field_name("body")
                if body is not None:
                    walk(body, [*scope, name])
            elif child.type in ("block", "if_statement", "try_statement", "module"):
                walk(child, scope)

    walk(tree.root_node, [])
    return found


def find_symbol(ws: Workspace, name: str) -> ToolResult:
    """Find class/function definitions named ``name`` (or ``Class.method``) plus usages."""
    short = name.rsplit(".", 1)[-1]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", short):
        return ws.result(False, error="name must be a Python identifier, optionally Class.method")
    defs: list[str] = []
    candidates = [f for f in git.tracked_files(ws.root) if f.endswith(".py")]
    pat = re.compile(rf"\b{short}\b")
    for f in candidates:
        try:
            data = (ws.root / f).read_bytes()
        except OSError:
            continue
        if not pat.search(data.decode("utf-8", "replace")):
            continue
        for kind, qual, line, sig in _definitions(data):
            if qual == name or qual.endswith("." + name) or qual.rsplit(".", 1)[-1] == name:
                defs.append(f"{f}:{line}: {kind} {qual}  |  {sig}")
    usages = search_code(ws, short, ".", regex=False).output.splitlines()[:20]
    out = (
        "Definitions:\n"
        + ("\n".join(defs) or "(none found)")
        + "\n\nUsages (first 20):\n"
        + "\n".join(usages)
    )
    return ws.result(True, out)
