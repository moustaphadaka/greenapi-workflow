"""Run lock (P10-T01): one run at a time per port map.

The lock file holds the process id and the start time. A lock whose process
no longer exists is reclaimed with a notice.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from greenapi.errors import EnvironmentProblem
from greenapi.observers.containers import pid_alive, user_cache_dir


def port_map(config: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "target": str((config.get("target") or {}).get("url")),
        "ports": dict(sorted(((config.get("services") or {}).get("ports") or {}).items())),
        "bind": str((config.get("safety") or {}).get("bind")),
    }


def lock_path(config: Mapping[str, Any], root: Path | None = None) -> Path:
    digest = hashlib.sha256(json.dumps(port_map(config), sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return (root or user_cache_dir()) / "locks" / f"run-{digest}.lock"


class RunLock:
    def __init__(self, path: Path, *, run_id: str) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self.held = False

    def _write(self) -> None:
        descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "pid": os.getpid(),
                    "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "run": self.run_id,
                },
                handle,
            )
        self.held = True

    def holder(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def acquire(self) -> str | None:
        """Take the lock; return a notice when a stale lock was reclaimed."""

        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._write()
            return None
        except FileExistsError:
            pass
        holder = self.holder() or {}
        pid = int(holder.get("pid") or 0)
        if pid and pid != os.getpid() and pid_alive(pid):
            raise EnvironmentProblem(
                f"Another greenapi run (pid {pid}, started {holder.get('started_at')}, run {holder.get('run')}) "
                "uses the same target and ports.",
                fix=f"Wait for it to finish, or stop it; the lock is {self.path}.",
            )
        self.path.unlink(missing_ok=True)
        self._write()
        return f"Reclaimed the lock of an earlier run that no longer exists (pid {pid or 'unknown'})."

    def release(self) -> None:
        if not self.held:
            return
        holder = self.holder() or {}
        if int(holder.get("pid") or 0) == os.getpid():
            self.path.unlink(missing_ok=True)
        self.held = False

    def __enter__(self) -> "RunLock":
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
