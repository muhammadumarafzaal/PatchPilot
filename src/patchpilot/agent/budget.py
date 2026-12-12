"""Per-run caps on steps, tokens, cost and wall-clock time."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from patchpilot.config import LimitsConfig
from patchpilot.llm.base import LLMResponse


class BudgetExceeded(Exception):
    pass


@dataclass
class Budget:
    limits: LimitsConfig
    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    started: float = field(default_factory=time.time)
    elapsed_offset: float = 0.0  # time used before a resume

    @property
    def elapsed(self) -> float:
        return self.elapsed_offset + time.time() - self.started

    def charge(self, resp: LLMResponse) -> None:
        self.steps += 1
        self.tokens += resp.usage.total
        self.cost_usd += resp.cost_usd

    def exceeded(self) -> str | None:
        lim = self.limits
        if self.steps >= lim.max_steps:
            return f"step limit reached ({self.steps}/{lim.max_steps})"
        if self.tokens >= lim.max_tokens:
            return f"token limit reached ({self.tokens}/{lim.max_tokens})"
        if self.cost_usd >= lim.max_cost_usd:
            return f"cost limit reached (${self.cost_usd:.4f}/${lim.max_cost_usd:.2f})"
        if self.elapsed >= lim.max_wall_seconds:
            return f"time limit reached ({self.elapsed:.0f}s/{lim.max_wall_seconds}s)"
        return None

    def check(self) -> None:
        reason = self.exceeded()
        if reason:
            raise BudgetExceeded(reason)

    def snapshot(self) -> dict[str, float | int]:
        return {
            "steps": self.steps,
            "tokens": self.tokens,
            "cost_usd": round(self.cost_usd, 6),
            "elapsed_s": round(self.elapsed, 1),
        }
