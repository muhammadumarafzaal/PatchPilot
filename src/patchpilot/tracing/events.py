"""Per-run JSONL event log. Every record is redacted before it is written."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from patchpilot.safety.redact import redact


class RunLogger:
    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.run_dir = run_dir
        self.run_id = run_id
        self.path = run_dir / "events.jsonl"
        run_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = sum(1 for _ in self.path.open(encoding="utf-8")) if self.path.exists() else 0

    def event(self, type: str, **data: Any) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            record = {
                "seq": self._seq,
                "ts": time.time(),
                "run_id": self.run_id,
                "type": type,
                **data,
            }
            line = redact(json.dumps(record, default=str, ensure_ascii=False))
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return record

    def write_file(self, rel: str, content: str) -> Path:
        path = self.run_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(redact(content), encoding="utf-8", newline="\n")
        return path


def read_events(run_dir: Path, after: int = 0) -> list[dict[str, Any]]:
    path = run_dir / "events.jsonl"
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("seq", 0) > after:
                out.append(rec)
    return out
