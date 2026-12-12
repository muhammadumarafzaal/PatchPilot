"""UNSAFE host-process sandbox with no isolation. For offline unit tests only; the CLI and API
never select it."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from patchpilot.sandbox.base import ExecResult, Sandbox


class UnsafeLocalSandbox(Sandbox):
    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace)
        env = dict(os.environ)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Do not leak credentials into test subprocesses.
        self._env = {k: v for k, v in env.items() if not k.endswith(("_API_KEY", "_TOKEN"))}

    def start(self, setup: list[str] | None = None) -> None:
        return None

    def exec(self, command: str, timeout: int) -> ExecResult:
        start = time.monotonic()
        proc = subprocess.Popen(
            command,
            shell=True,
            cwd=self.workspace,
            env=self._env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=os.name != "nt",
        )
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._kill_tree(proc)
            out, _ = proc.communicate()
            return ExecResult(124, out or "", True, time.monotonic() - start)
        return ExecResult(proc.returncode, out, False, time.monotonic() - start)

    @staticmethod
    def _kill_tree(proc: subprocess.Popen[str]) -> None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)

    def stop(self) -> None:
        return None
