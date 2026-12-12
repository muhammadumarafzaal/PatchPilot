"""Read run state from disk and launch or resume runs in background threads.

The run directory is the source of truth (events.jsonl, result.json, final.diff), so the API
shows runs started from the CLI too, and survives restarts.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from patchpilot.agent.core import Issue, new_run_id
from patchpilot.config import Settings
from patchpilot.tracing.events import read_events

Launcher = Callable[..., dict[str, Any]]
Resumer = Callable[..., dict[str, Any]]

STALE_AFTER_S = 900  # an LLM call on a slow free tier can take minutes

NODES = ["intake", "explore", "plan", "reproduce", "edit", "test", "diagnose", "review",
         "human_approval", "open_pr", "report_success", "report_failure"]  # fmt: skip


class RunStore:
    def __init__(
        self, settings: Settings, launcher: Launcher, resumer: Resumer, workers: int = 2
    ) -> None:
        self.settings = settings
        self.launcher = launcher
        self.resumer = resumer
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="patchpilot-run")
        self.active: dict[str, str] = {}  # run_id -> "running" | "resuming"
        self.errors: dict[str, str] = {}
        self.lock = threading.Lock()

    @property
    def runs_dir(self) -> Path:
        return self.settings.runs_dir

    def run_dir(self, run_id: str) -> Path:
        path = (self.runs_dir / run_id).resolve()
        if path.parent != self.runs_dir.resolve() or not (path / "events.jsonl").exists():
            raise KeyError(run_id)
        return path

    # ------------------------------------------------------------------ launching
    def start(
        self, repo: str, issue: Issue, mode: str, github: dict[str, Any] | None = None
    ) -> str:
        run_id = new_run_id()
        with self.lock:
            self.active[run_id] = "running"
        self.pool.submit(self._guard, run_id, self.launcher, repo=repo, issue=issue, mode=mode,
                         run_id=run_id, github=github)  # fmt: skip
        return run_id

    def resume(self, run_id: str, decision: dict[str, Any] | None) -> None:
        with self.lock:
            if self.active.get(run_id):
                raise RuntimeError("run is already active")
            self.active[run_id] = "resuming"
        self.pool.submit(self._guard, run_id, self.resumer, run_id=run_id, decision=decision)

    def _guard(self, key: str, fn: Callable[..., Any], **kw: Any) -> None:
        try:
            fn(**kw)
        except Exception as e:  # surfaced through the API, never crashes the server
            self.errors[key] = f"{type(e).__name__}: {e}"
        finally:
            with self.lock:
                self.active.pop(key, None)

    # -------------------------------------------------------------------- reading
    def list(self) -> list[dict[str, Any]]:
        if not self.runs_dir.exists():
            return []
        out = []
        for d in self.runs_dir.iterdir():
            if (d / "events.jsonl").exists():
                try:
                    out.append(self.summary(d.name, light=True))
                except (KeyError, OSError, json.JSONDecodeError):
                    continue
        return sorted(out, key=lambda r: r.get("started_at") or 0, reverse=True)

    def summary(self, run_id: str, light: bool = False) -> dict[str, Any]:
        if run_id in self.active and not (self.runs_dir / run_id / "events.jsonl").exists():
            return {
                "run_id": run_id,
                "status": "starting",
                "nodes_done": [],
                "diff": "",
                "started_at": None,
            }
        if run_id in self.errors and not (self.runs_dir / run_id / "events.jsonl").exists():
            return {
                "run_id": run_id,
                "status": "error",
                "error": self.errors[run_id],
                "nodes_done": [],
                "diff": "",
            }
        d = self.run_dir(run_id)
        events = read_events(d)
        first = events[0] if events else {}
        result = (
            json.loads((d / "result.json").read_text(encoding="utf-8"))
            if (d / "result.json").exists()
            else None
        )
        status = self._status(run_id, events, result)
        s: dict[str, Any] = {
            "run_id": run_id,
            "status": status,
            "mode": first.get("mode"),
            "title": first.get("issue_title"),
            "repo": first.get("repo"),
            "model": first.get("model"),
            "started_at": first.get("ts"),
            "updated_at": events[-1]["ts"] if events else None,
            "budget": _last(events, "llm_call", "budget") or (result or {}).get("budget"),
            "error": self.errors.get(run_id),
        }
        if light:
            return s
        node_events = [e for e in events if e["type"] in ("node_started", "node_finished")]
        s.update({
            "current_node": next((e["node"] for e in reversed(node_events) if e["type"] == "node_started"), None),
            "nodes_done": [e["node"] for e in node_events if e["type"] == "node_finished" and not e.get("stop_reason")],
            "stopped_at": next((e["node"] for e in node_events if e["type"] == "node_finished" and e.get("stop_reason")), None),
            "plan": _last(events, "node_finished", "plan"),
            "relevant_files": _last(events, "node_finished", "relevant_files"),
            "reproduce": next(({"reproduced": e.get("reproduced"), "note": e.get("note")}
                               for e in reversed(events) if e["type"] == "reproduce"), None),
            "verification": next(({k: v for k, v in e.items() if k not in ("seq", "ts", "run_id", "type")}
                                  for e in reversed(events) if e["type"] == "verify"), None),
            "review": next(({"verdict": e.get("verdict"), "findings": e.get("findings")}
                            for e in reversed(events) if e["type"] == "review"), None),
            "diff": self._diff(d, events),
            "result": result,
            "report": (d / "report.md").read_text(encoding="utf-8") if (d / "report.md").exists() else None,
            "pr_url": (result or {}).get("pr_url") or _last(events, "pr_opened", "url"),
        })  # fmt: skip
        return s

    def _status(
        self, run_id: str, events: list[dict[str, Any]], result: dict[str, Any] | None
    ) -> str:
        if run_id in self.active:
            return self.active[run_id]
        if result:
            return result.get("status", "unknown")
        types = [e["type"] for e in events]
        if "awaiting_approval" in types:
            last_wait = len(types) - 1 - types[::-1].index("awaiting_approval")
            if "run_resumed" not in types[last_wait:]:
                return "awaiting_approval"
        # Another process (CLI, eval) may own the run: recent activity means it is still running.
        if events and time.time() - events[-1]["ts"] < STALE_AFTER_S:
            return "running"
        return "interrupted"  # no worker, no result, no recent events: the process stopped

    @staticmethod
    def _diff(d: Path, events: list[dict[str, Any]]) -> str:
        if (d / "final.diff").exists():
            return (d / "final.diff").read_text(encoding="utf-8")
        waiting = _last(events, "awaiting_approval", "diff")
        return waiting or ""


def _last(events: list[dict[str, Any]], type_: str, key: str) -> Any:
    for e in reversed(events):
        if e["type"] == type_ and e.get(key) is not None:
            return e[key]
    return None
