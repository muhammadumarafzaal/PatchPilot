from pathlib import Path

import pytest
from typer.testing import CliRunner

from patchpilot.cli import app
from patchpilot.config import load_settings


def test_defaults() -> None:
    s = load_settings()
    assert s.limits.max_retries == 3
    assert [p.name for p in s.llm.providers][:1] == ["groq"]


def test_env_overrides_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "pp.yaml"
    cfg.write_text("limits:\n  max_retries: 5\n  max_steps: 7\n", encoding="utf-8")
    monkeypatch.setenv("PATCHPILOT_LIMITS__MAX_RETRIES", "2")
    s = load_settings(cfg)
    assert s.limits.max_retries == 2  # env wins
    assert s.limits.max_steps == 7  # yaml kept


def test_cli_config_has_no_secret_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_supersecretvalue")
    result = CliRunner().invoke(app, ["config"])
    assert result.exit_code == 0
    assert "GROQ_API_KEY" in result.output
    assert "gsk_supersecretvalue" not in result.output
