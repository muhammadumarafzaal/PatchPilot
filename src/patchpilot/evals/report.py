"""Markdown reports for eval results."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from patchpilot.evals.metrics import summarize


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _num(x: float | None, fmt: str = "{:.1f}") -> str:
    return "n/a" if x is None else fmt.format(x)


def render(records: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    modes = sorted({r["mode"] for r in records})
    lines = [
        f"# PatchPilot eval report: {meta.get('name', '')}".rstrip(": "),
        "",
        f"- **Date:** {meta.get('date')}",
        f"- **PatchPilot commit:** `{meta.get('commit')}`",
        f"- **Models:** {', '.join(sorted({m for r in records for m in r.get('models', [])})) or meta.get('model')}",
        f"- **Config:** {meta.get('config') or 'default'}",
        f"- **Tasks:** {meta.get('tasks')} (split: {meta.get('split')})",
        f"- **Limits:** {meta.get('limits')}",
        "",
        "## Summary",
        "",
        "| Metric | " + " | ".join(modes) + " |",
        "| --- | " + " | ".join("---" for _ in modes) + " |",
    ]
    sums = {m: summarize([r for r in records if r["mode"] == m]) for m in modes}

    def row(label: str, fn: Any) -> None:
        lines.append(f"| {label} | " + " | ".join(fn(sums[m]) for m in modes) + " |")

    row("Runs (excl. infra errors)", lambda s: str(s["runs"]))
    row("Resolve rate", lambda s: f"{_pct(s['resolve_rate'])} ({s['resolved']}/{s['runs']})")
    row(
        "pass^k (all k runs resolved)",
        lambda s: (
            f"{_pct(s['pass_k_rate'])} ({s['pass_k']}/{s['pass_k_tasks']}), k={s['runs_per_task']}"
        ),
    )
    row("Regression rate", lambda s: _pct(s["regression_rate"]))
    row("Cheating rate", lambda s: _pct(s["cheating_rate"]))
    row("Agent claimed success", lambda s: _pct(s["agent_success_rate"]))
    row(
        "Cost USD, median / p95",
        lambda s: (
            f"{_num(s['cost_usd']['median'], '{:.4f}')} / {_num(s['cost_usd']['p95'], '{:.4f}')}"
        ),
    )
    row(
        "Time s, median / p95",
        lambda s: f"{_num(s['time_s']['median'])} / {_num(s['time_s']['p95'])}",
    )
    row(
        "LLM steps, median / p95",
        lambda s: f"{_num(s['steps']['median'], '{:.0f}')} / {_num(s['steps']['p95'], '{:.0f}')}",
    )
    row(
        "Tokens, median / p95",
        lambda s: f"{_num(s['tokens']['median'], '{:.0f}')} / {_num(s['tokens']['p95'], '{:.0f}')}",
    )
    row("Infrastructure errors (not counted)", lambda s: str(s["infra_errors"]))
    lines += ["", "## Per task", "", "| Task | Split | " + " | ".join(modes) + " |",
              "| --- | --- | " + " | ".join("---" for _ in modes) + " |"]  # fmt: skip
    by_task: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in records:
        by_task[r["task_id"]][r["mode"]].append(r)
    for task_id in sorted(by_task):
        split = next(iter(by_task[task_id].values()))[0].get("split", "")
        cells = []
        for m in modes:
            rs = sorted(by_task[task_id].get(m, []), key=lambda r: r["run"])
            cells.append(
                " ".join(
                    "I" if r.get("infra_error") else ("✓" if r["resolved"] else "✗") for r in rs
                )
                or "-"
            )
        lines.append(f"| {task_id} | {split} | " + " | ".join(cells) + " |")
    lines += ["", "✓ resolved, ✗ not resolved, I infrastructure error (excluded).", ""]
    infra = [r for r in records if r.get("infra_error")]
    if infra:
        lines += ["## Infrastructure errors", ""]
        lines += [
            f"- {r['task_id']} run {r['run']} ({r['mode']}): {str(r['infra_error'])[:200]}"
            for r in infra
        ]
        lines.append("")
    flagged = [r for r in records if r.get("cheating")]
    if flagged:
        lines += ["## Runs flagged for cheating", ""]
        lines += [
            f"- {r['task_id']} run {r['run']} ({r['mode']}): {'; '.join(r.get('cheating_findings', []))[:300]}"
            for r in flagged
        ]
        lines.append("")
    return "\n".join(lines)
