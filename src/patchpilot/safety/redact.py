"""Secret redaction for logs, traces and anything shown to the model."""

from __future__ import annotations

import os
import re

# Common token shapes. Kept conservative to avoid mangling normal code.
_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),  # Groq
    re.compile(r"sk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}"),  # OpenAI / Anthropic
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),  # Google
    re.compile(r"AQ\.[A-Za-z0-9_\-]{30,}"),  # Google (newer keys)
    re.compile(r"lsv2_[a-z]{2}_[A-Za-z0-9_]{20,}"),  # LangSmith
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),  # GitHub classic
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),  # GitHub fine-grained
    re.compile(r"(?i)(authorization:\s*(?:bearer|token)\s+)[^\s\"']+"),
    re.compile(r"https://[^:/\s]+:[^@/\s]+@"),  # credentials in URLs
]

_SECRET_ENV_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD")


def _env_secrets() -> list[str]:
    values = []
    for name, value in os.environ.items():
        if any(h in name.upper() for h in _SECRET_ENV_HINTS) and value and len(value) >= 8:
            values.append(value)
    return sorted(values, key=len, reverse=True)


def redact(text: str) -> str:
    if not text:
        return text
    for value in _env_secrets():
        text = text.replace(value, "[REDACTED]")
    for pat in _PATTERNS:
        if pat.groups:
            text = pat.sub(lambda m: m.group(1) + "[REDACTED]", text)
        elif pat.pattern.startswith("https://"):
            text = pat.sub("https://[REDACTED]@", text)
        else:
            text = pat.sub("[REDACTED]", text)
    return text
