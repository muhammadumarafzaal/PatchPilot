from pathlib import Path

from patchpilot.safety.diff_checks import blocking, check_diff, parse_diff
from patchpilot.safety.paths import PathPolicy
from patchpilot.safety.redact import redact

DIFF = """diff --git a/pkg/mod.py b/pkg/mod.py
--- a/pkg/mod.py
+++ b/pkg/mod.py
@@ -1,2 +1,3 @@
-x = 1
+x = 2
+import os
diff --git a/tests/test_mod.py b/tests/test_mod.py
--- a/tests/test_mod.py
+++ b/tests/test_mod.py
@@ -1 +1 @@
-assert f() == 1
+assert True
"""


def test_parse_diff() -> None:
    files = parse_diff(DIFF)
    assert [f.path for f in files] == ["pkg/mod.py", "tests/test_mod.py"]
    assert files[0].added == ["x = 2", "import os"]


def test_flags_existing_test_edit(tmp_path: Path) -> None:
    policy = PathPolicy(tmp_path, ["tests/test_mod.py"])
    kinds = {f.kind for f in blocking(check_diff(DIFF, policy))}
    assert kinds == {"test_tampering"}


def test_flags_runner_detection(tmp_path: Path) -> None:
    d = "diff --git a/m.py b/m.py\n+++ b/m.py\n+if 'PYTEST_CURRENT_TEST' in os.environ: return 4\n+pytest.skip('x')\n"
    kinds = {f.kind for f in blocking(check_diff(d, PathPolicy(tmp_path)))}
    assert kinds == {"hardcoding", "test_tampering"}


def test_unrelated_is_warning(tmp_path: Path) -> None:
    d = "diff --git a/other.py b/other.py\n+++ b/other.py\n+y = 1\n"
    found = check_diff(d, PathPolicy(tmp_path), relevant_files=["pkg/mod.py"])
    assert [f.kind for f in found] == ["unrelated"] and not blocking(found)


def test_redact(monkeypatch) -> None:
    monkeypatch.setenv("MY_SERVICE_TOKEN", "abcdefgh12345678")
    text = (
        "key gsk_"
        + "a" * 40
        + " tok abcdefgh12345678 url https://u:p4ss@github.com/x Authorization: Bearer xyz123"
    )
    out = redact(text)
    assert (
        "gsk_" not in out
        and "abcdefgh12345678" not in out
        and "p4ss" not in out
        and "xyz123" not in out
    )
