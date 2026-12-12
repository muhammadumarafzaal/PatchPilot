from collections.abc import Callable

from patchpilot.config import LimitsConfig
from patchpilot.tools import git
from patchpilot.tools.registry import TOOLS, call_tool, schemas
from patchpilot.tools.run import parse_pytest
from patchpilot.tools.workspace import Workspace, truncate

MakeWs = Callable[..., Workspace]


def test_list_and_read(make_ws: MakeWs) -> None:
    ws = make_ws()
    files = call_tool(ws, "list_files", {"pattern": "*.py"}).output.splitlines()
    assert "textkit/strings.py" in files and "tests/test_wrap.py" in files
    res = call_tool(ws, "read_file", {"path": "textkit/strings.py", "start": 12, "end": 13})
    assert res.ok and "   12| def truncate" in res.output and "[lines 12-13 of" in res.output


def test_read_rejects_escape(make_ws: MakeWs) -> None:
    res = call_tool(make_ws(), "read_file", {"path": "../../etc/passwd"})
    assert not res.ok and "escapes" in (res.error or "")


def test_replace_exactly_once(make_ws: MakeWs) -> None:
    ws = make_ws()
    missing = call_tool(
        ws, "replace_in_file", {"path": "textkit/strings.py", "old": "nope", "new": "x"}
    )
    assert not missing.ok and "not found" in (missing.error or "")
    multi = call_tool(
        ws, "replace_in_file", {"path": "textkit/strings.py", "old": "text", "new": "t"}
    )
    assert not multi.ok and "matches" in (multi.error or "")
    ok = call_tool(
        ws,
        "replace_in_file",
        {
            "path": "textkit/strings.py",
            "old": "return text[:width] + suffix",
            "new": "return text[: width - len(suffix)] + suffix",
        },
    )
    assert ok.ok
    assert "width - len(suffix)" in (ws.root / "textkit/strings.py").read_text()


def test_protected_edit_refused(make_ws: MakeWs) -> None:
    ws = make_ws()
    res = call_tool(
        ws,
        "replace_in_file",
        {"path": "tests/test_wrap.py", "old": "from textkit import wrap", "new": ""},
    )
    assert not res.ok and "existing test file" in (res.error or "")
    res = call_tool(ws, "create_file", {"path": "conftest.py", "content": "import pytest\n"})
    assert not res.ok and "protected" in (res.error or "")
    res = call_tool(ws, "create_file", {"path": ".git/hooks/pre-commit", "content": "x"})
    assert not res.ok


def test_create_and_diff_includes_new_file(make_ws: MakeWs) -> None:
    ws = make_ws()
    assert call_tool(
        ws,
        "create_file",
        {"path": "tests/test_repro.py", "content": "def test_x():\n    assert 1\n"},
    ).ok
    assert not call_tool(ws, "create_file", {"path": "tests/test_repro.py", "content": ""}).ok
    d = call_tool(ws, "git_diff", {}).output
    assert "tests/test_repro.py" in d and "new file mode" in d
    assert "tests/test_repro.py" not in git.diff(
        ws.root, ws.base_commit, exclude=["tests/test_repro.py"]
    )


def test_search_and_symbol(make_ws: MakeWs) -> None:
    ws = make_ws()
    res = call_tool(ws, "search_code", {"query": "def wrap"})
    assert res.ok and "textkit/wrap.py:1:def wrap" in res.output
    sym = call_tool(ws, "find_symbol", {"name": "truncate"})
    assert "textkit/strings.py:12: def truncate" in sym.output


def test_run_tests_and_command(make_ws: MakeWs) -> None:
    ws = make_ws()
    res = call_tool(ws, "run_tests", {"tests": ["tests/test_wrap.py"]})
    assert res.ok and "2 passed" in res.output
    cmd = call_tool(ws, "run_command", {"command": 'python -c "print(21*2)"'})
    assert cmd.ok and "42" in cmd.output


def test_command_timeout(make_ws: MakeWs) -> None:
    ws = make_ws(limits=LimitsConfig(command_timeout_seconds=2))
    res = call_tool(
        ws, "run_command", {"command": 'python -c "import time; time.sleep(30)"', "timeout": 60}
    )
    assert not res.ok and "timed out after 2s" in (res.error or "")


def test_bad_calls_do_not_raise(make_ws: MakeWs) -> None:
    ws = make_ws()
    assert "unknown tool" in (call_tool(ws, "rm_rf", {}).error or "")
    assert "valid JSON" in (call_tool(ws, "read_file", "{bad").error or "")
    assert "missing" in (call_tool(ws, "read_file", {}).error or "")
    assert "unknown arguments" in (call_tool(ws, "read_file", {"path": "a", "evil": 1}).error or "")


def test_truncate_keeps_head_and_tail() -> None:
    text, cut = truncate("A" * 100 + "B" * 100, 60)
    assert cut and text.startswith("A") and text.endswith("B")


def test_parse_pytest() -> None:
    out = "FAILED tests/test_a.py::test_x - assert 1 == 2\n1 failed, 3 passed in 0.1s\n"
    rep = parse_pytest(out, 1)
    assert (rep.passed, rep.failed, rep.failed_ids) == (3, 1, ["tests/test_a.py::test_x"])


def test_schemas_valid() -> None:
    assert len(schemas()) == len(TOOLS) == 9
    for s in schemas():
        assert s["function"]["parameters"]["type"] == "object"
