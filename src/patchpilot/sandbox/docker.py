"""Docker sandbox.

Lifecycle:
1. ``setup``: a throwaway container with network installs dependencies into the image
   (the workspace is mounted so ``pip install -e .`` works), then is committed to an image.
2. ``runtime``: a long-lived container from that image with ``--network none``, a non-root
   user, all capabilities dropped, ``no-new-privileges``, a read-only root filesystem and
   CPU, memory and process limits. Commands run through ``docker exec`` with a timeout.

No credentials, Docker socket or host home directory are ever passed in.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
import uuid
from pathlib import Path

from patchpilot.config import SandboxConfig
from patchpilot.sandbox.base import ExecResult, Sandbox, SandboxError


def _docker(
    *args: str, timeout: float = 120, check: bool = True
) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as e:
        raise SandboxError("docker CLI not found") from e
    except subprocess.TimeoutExpired as e:
        raise SandboxError(f"docker {args[0]} timed out") from e
    if check and proc.returncode != 0:
        raise SandboxError(f"docker {args[0]} failed: {(proc.stderr or proc.stdout)[-2000:]}")
    return proc


def docker_available() -> bool:
    try:
        return _docker("info", "--format", "{{.OSType}}", timeout=20, check=False).returncode == 0
    except SandboxError:
        return False


class DockerSandbox(Sandbox):
    def __init__(
        self,
        workspace: Path,
        config: SandboxConfig | None = None,
        key: str | None = None,
        keep_image: bool = False,
    ) -> None:
        super().__init__(workspace)
        self.config = config or SandboxConfig()
        self.key = (key or uuid.uuid4().hex[:12]).lower()
        self.image = f"patchpilot-sbx:{self.key}"
        self.container = f"patchpilot-run-{self.key}"
        self.keep_image = keep_image
        self._shared_image = False
        self._started = False

    # -- helpers ---------------------------------------------------------------
    def _mount_source(self) -> str:
        src = str(self.workspace)
        if self.config.host_path_map:
            inner, _, outer = self.config.host_path_map.partition("=")
            if src.startswith(inner):
                src = outer + src[len(inner) :]
        return src

    @staticmethod
    def _user() -> str:
        getuid = getattr(os, "getuid", None)
        getgid = getattr(os, "getgid", None)
        if getuid and getgid and getuid() != 0:
            return f"{getuid()}:{getgid()}"
        return "1000:1000"

    def _image_exists(self) -> bool:
        return _docker("image", "inspect", self.image, check=False, timeout=30).returncode == 0

    def _limits(self) -> list[str]:
        c = self.config
        return [
            "--cpus",
            str(c.cpus),
            "--memory",
            c.memory,
            "--memory-swap",
            c.memory,
            "--pids-limit",
            str(c.pids_limit),
        ]

    # -- lifecycle -------------------------------------------------------------
    def start(self, setup: list[str] | None = None) -> None:
        if self._started:
            return
        _docker("rm", "-f", self.container, check=False)
        if self.config.cache_setup:
            self.image = f"patchpilot-cache:{self._setup_hash(setup or [])}"
            self._shared_image = True
        if not self._image_exists():
            self._build(setup or [])
        _docker(
            "run",
            "-d",
            "--name",
            self.container,
            "--init",
            "--network",
            "none",
            # The keeper runs as "nobody"; commands run as another user, so they cannot kill it.
            "--user",
            "65534:65534",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,exec,size=256m",
            *self._limits(),
            "-e",
            "HOME=/tmp",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PIP_NO_INDEX=1",
            "-v",
            f"{self._mount_source()}:{self.workdir}",
            "-w",
            self.workdir,
            "--label",
            "patchpilot=runtime",
            self.image,
            "sleep",
            "infinity",
        )
        self._started = True

    def _setup_hash(self, setup: list[str]) -> str:
        h = hashlib.sha256(self.config.base_image.encode())
        h.update("\n".join(setup).encode())
        for name in sorted(os.listdir(self.workspace)):
            if name.startswith("requirements") or name in (
                "pyproject.toml",
                "setup.py",
                "setup.cfg",
            ):
                path = self.workspace / name
                if path.is_file():
                    h.update(name.encode() + b"\0" + path.read_bytes())
        return h.hexdigest()[:16]

    def _build(self, setup: list[str]) -> None:
        setup_name = f"patchpilot-setup-{self.key}"
        _docker("rm", "-f", setup_name, check=False)
        script = "set -e\n" + "\n".join(setup) if setup else "true"
        proc = _docker(
            "run",
            "--name",
            setup_name,
            *self._limits(),
            "-e",
            "PIP_ROOT_USER_ACTION=ignore",
            "-v",
            f"{self._mount_source()}:{self.workdir}",
            "-w",
            self.workdir,
            "--label",
            "patchpilot=setup",
            self.config.base_image,
            "sh",
            "-c",
            script,
            timeout=self.config.setup_timeout_seconds,
            check=False,
        )
        try:
            if proc.returncode != 0:
                out = (proc.stdout + proc.stderr)[-3000:]
                raise SandboxError(f"setup failed (exit {proc.returncode}):\n{out}")
            _docker("commit", setup_name, self.image, timeout=300)
        finally:
            _docker("rm", "-f", setup_name, check=False)

    def exec(self, command: str, timeout: int) -> ExecResult:
        if not self._started:
            raise SandboxError("sandbox not started")
        start = time.monotonic()
        try:
            proc = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-u",
                    self._user(),
                    "-w",
                    self.workdir,
                    self.container,
                    "sh",
                    "-c",
                    # The outer shell survives the timeout and then kills every process the
                    # command left behind (kill -1 skips PID 1 and the caller).
                    'timeout -s KILL "$1" sh -c "$2"; rc=$?; kill -9 -1 2>/dev/null; exit $rc',
                    "_",
                    str(timeout),
                    command,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout + 30,
            )
        except subprocess.TimeoutExpired as e:
            raw = e.output or ""
            output = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
            self._reap()
            return ExecResult(137, output, True, time.monotonic() - start)
        duration = time.monotonic() - start
        if "No such container" in proc.stdout and proc.returncode != 0:
            raise SandboxError("sandbox container disappeared")
        timed_out = proc.returncode in (124, 137) and duration >= timeout - 1
        return ExecResult(proc.returncode, proc.stdout, timed_out, duration)

    def _reap(self) -> None:
        """Kill processes a command left behind. kill(-1) never signals PID 1 (the keeper)."""
        _docker(
            "exec",
            "-u",
            self._user(),
            self.container,
            "sh",
            "-c",
            "kill -9 -1 2>/dev/null; true",
            check=False,
            timeout=30,
        )

    def stop(self) -> None:
        _docker("rm", "-f", self.container, check=False)
        if not self.keep_image and not self._shared_image:
            _docker("rmi", "-f", self.image, check=False, timeout=120)
        self._started = False
