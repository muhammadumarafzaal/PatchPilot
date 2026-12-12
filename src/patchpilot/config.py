"""Configuration, loaded from defaults, an optional YAML file, then environment variables.

Environment variables use the ``PATCHPILOT_`` prefix and ``__`` for nesting, for example
``PATCHPILOT_LIMITS__MAX_RETRIES=2``. Secrets (API keys, tokens) are never stored in
config; config only names the environment variable that holds them.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProviderConfig(BaseModel):
    """One OpenAI-compatible chat endpoint. Providers are tried in order (fallback)."""

    name: str
    base_url: str
    model: str
    api_key_env: str
    # USD per million tokens. Check the provider's pricing page; these are used for budgets.
    input_cost_per_mtok: float = 0.0
    output_cost_per_mtok: float = 0.0
    extra_body: dict[str, Any] = Field(default_factory=dict)
    # Gemini needs a thought signature on every function call in the history. Calls made by
    # another provider (after a fallback) have none, so this documented dummy is sent instead.
    thought_signature_fallback: str | None = None

    @property
    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) or None


def _default_providers() -> list[ProviderConfig]:
    """Fallback chain. Prices are USD per million tokens as configured here; check each
    provider's pricing page. Free-tier usage is not billed but is still costed for budgets.
    Gemma on the Gemini API is free-only, so it is costed at 0."""
    groq = "https://api.groq.com/openai/v1"
    gemini = "https://generativelanguage.googleapis.com/v1beta/openai"
    sig = "skip_thought_signature_validator"
    return [
        ProviderConfig(name="groq", base_url=groq, model="openai/gpt-oss-120b",
                       api_key_env="GROQ_API_KEY", input_cost_per_mtok=0.15, output_cost_per_mtok=0.60),
        ProviderConfig(name="gemini", base_url=gemini, model="gemma-4-31b-it",
                       api_key_env="GEMINI_API_KEY", thought_signature_fallback=sig),
        ProviderConfig(name="groq-qwen", base_url=groq, model="qwen/qwen3.8-27b",
                       api_key_env="GROQ_API_KEY"),
        ProviderConfig(name="gemini-flash", base_url=gemini, model="gemini-flash-latest",
                       api_key_env="GEMINI_API_KEY", input_cost_per_mtok=0.30,
                       output_cost_per_mtok=2.50, thought_signature_fallback=sig),
    ]  # fmt: skip


class LLMConfig(BaseModel):
    providers: list[ProviderConfig] = Field(default_factory=_default_providers)
    temperature: float = 0.2
    max_output_tokens: int = 4096
    request_timeout_seconds: float = 120.0
    max_request_retries: int = 4  # per provider, for rate limits and 5xx, before falling back
    max_retry_wait_seconds: float = 60.0  # longer rate-limit waits fall back immediately


class LimitsConfig(BaseModel):
    max_retries: int = 3  # retries after the first attempt
    max_steps: int = 60  # LLM calls per run
    max_tokens: int = 600_000  # prompt + completion tokens per run
    max_cost_usd: float = 1.00
    max_wall_seconds: int = 1800
    command_timeout_seconds: int = 120
    test_timeout_seconds: int = 600  # full suite
    max_output_chars: int = 6000  # tool output kept for the model


class SandboxConfig(BaseModel):
    backend: Literal["docker"] = "docker"
    base_image: str = "python:3.12-slim"
    cpus: float = 2.0
    memory: str = "2g"
    pids_limit: int = 256
    setup_timeout_seconds: int = 600
    # Reuse the dependency image across runs when the base image, setup commands and
    # dependency files (requirements*, pyproject.toml, setup.py, setup.cfg) are identical.
    cache_setup: bool = True
    # Map a path prefix inside this process to the path the Docker daemon sees, for when
    # PatchPilot itself runs in a container: "/app/runs=/home/me/patchpilot/runs".
    host_path_map: str | None = None


class GitHubConfig(BaseModel):
    token_env: str = "GITHUB_TOKEN"
    api_url: str = "https://api.github.com"

    @property
    def token(self) -> str | None:
        return os.environ.get(self.token_env) or None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PATCHPILOT_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    runs_dir: Path = Path("runs")
    checkpoint_url: str = "sqlite:///runs/checkpoints.sqlite"
    mode: Literal["single", "planner_reviewer"] = "planner_reviewer"
    llm: LLMConfig = Field(default_factory=LLMConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    github: GitHubConfig = Field(default_factory=GitHubConfig)


def load_dotenv(path: Path = Path(".env")) -> None:
    """Load KEY=VALUE lines into os.environ without overriding existing values."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(config_file: Path | None = None, **overrides: Any) -> Settings:
    """Defaults < YAML file < environment < explicit overrides."""
    load_dotenv()
    data: dict[str, Any] = {}
    path = config_file or (Path("patchpilot.yaml") if Path("patchpilot.yaml").is_file() else None)
    if path is not None:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    env_settings = Settings()
    merged = _deep_merge(data, env_settings.model_dump(exclude_unset=True))
    merged = _deep_merge(merged, overrides)
    return Settings.model_validate(merged)


def _deep_merge(base: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in top.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out
