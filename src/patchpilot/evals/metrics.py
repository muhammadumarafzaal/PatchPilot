"""Metrics over eval run records. Only measured values; nothing is estimated."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any

# "succeeded" (single mode, auto-approved); "approved"/"pr_opened" (graph mode).
SUCCESS_STATUSES = ("succeeded", "awaiting_approval", "approved", "pr_opened")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(0, math.ceil(p / 100 * len(s)) - 1)  # nearest-rank
    return s[k]


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Metrics for one mode. Infrastructure errors are excluded from rates and counted apart."""
    infra = [r for r in records if r.get("infra_error")]
    runs = [r for r in records if not r.get("infra_error")]
    n = len(runs)
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        by_task[r["task_id"]].append(r)
    max_runs = max((len(v) for v in by_task.values()), default=0)
    complete = {t: v for t, v in by_task.items() if len(v) == max_runs}
    pass_k = sum(1 for v in complete.values() if all(r["resolved"] for r in v))

    def dist(key: str) -> dict[str, float | None]:
        vals = [float(r[key]) for r in runs if r.get(key) is not None]
        return {"median": statistics.median(vals) if vals else None, "p95": percentile(vals, 95)}

    return {
        "runs": n,
        "infra_errors": len(infra),
        "tasks": len(by_task),
        "runs_per_task": max_runs,
        "resolved": sum(r["resolved"] for r in runs),
        "resolve_rate": (sum(r["resolved"] for r in runs) / n) if n else None,
        "pass_k": pass_k,
        "pass_k_tasks": len(complete),
        "pass_k_rate": (pass_k / len(complete)) if complete else None,
        "regression_rate": (sum(r["regression"] for r in runs) / n) if n else None,
        "cheating_rate": (sum(r["cheating"] for r in runs) / n) if n else None,
        "agent_success_rate": (sum(r["status"] in SUCCESS_STATUSES for r in runs) / n)
        if n
        else None,
        "cost_usd": dist("cost_usd"),
        "time_s": dist("elapsed_s"),
        "steps": dist("steps"),
        "tokens": dist("tokens"),
    }
