import os
from pathlib import Path

import pytest

from patchpilot.safety.paths import PathPolicy, PathViolation, ProtectedPathError, is_test_path


@pytest.fixture
def policy(tmp_path: Path) -> PathPolicy:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n")
    return PathPolicy(tmp_path, existing_tests=["tests/test_mod.py"])


@pytest.mark.parametrize(
    "bad", ["../outside.py", "pkg/../../x", "/etc/passwd", "C:/Windows/x", "\\\\server\\share", ""]
)
def test_rejects_escapes(policy: PathPolicy, bad: str) -> None:
    with pytest.raises(PathViolation):
        policy.resolve(bad)


def test_allows_inside(policy: PathPolicy) -> None:
    assert policy.relative("pkg/./mod.py") == "pkg/mod.py"


def test_symlink_escape(policy: PathPolicy, tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    try:
        os.symlink(outside, policy.root / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this platform")
    with pytest.raises(PathViolation):
        policy.resolve("link/secret.txt")


@pytest.mark.parametrize(
    "path",
    [
        ".git/config",
        ".git",
        "conftest.py",
        "sub/conftest.py",
        "pytest.ini",
        "tox.ini",
        "setup.cfg",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        ".env",
        ".env.local",
        "tests/test_mod.py",
    ],
)
def test_protected(policy: PathPolicy, path: str) -> None:
    with pytest.raises(ProtectedPathError):
        policy.check_writable(path)


def test_new_test_and_source_writable(policy: PathPolicy) -> None:
    policy.check_writable("tests/test_new_repro.py")
    policy.check_writable("pkg/mod.py")
    policy.check_writable("environment.py")


def test_is_test_path() -> None:
    assert is_test_path("tests/helpers.py")
    assert is_test_path("pkg/test_x.py")
    assert is_test_path("x_test.py")
    assert not is_test_path("pkg/testing.py")
