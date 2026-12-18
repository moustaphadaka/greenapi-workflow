"""Run-scoped containers and the artefact cache (P04-T01).

Microcks and the OpenTelemetry Collector run in containers labelled with the
run id, publish their ports on 127.0.0.1 (NFR-008), get a memory limit, write
their logs to the run's ``logs/`` folder and are removed in reverse order on
success, failure and Ctrl+C. Containers left by a crashed run are removed at
the next start. Images are pulled by digest and the Java agent is checked
against its pinned checksum (NFR-014).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from greenapi.errors import EnvironmentProblem

RUN_LABEL = "greenapi.run"
SERVICE_LABEL = "greenapi.service"
PID_LABEL = "greenapi.pid"
RUNTIME_FIX = (
    "Install and start Podman or Docker (Docker Desktop, Rancher Desktop, Podman Desktop), "
    "or set services.microcks.mode and services.collector.mode to 'url' or 'off'."
)

Runner = Callable[..., subprocess.CompletedProcess]


def load_versions() -> dict[str, Any]:
    return json.loads(files("greenapi.resources").joinpath("versions.lock.json").read_text(encoding="utf-8"))


def image_reference(pin: Mapping[str, Any]) -> str:
    """``name:tag@sha256:...``: the digest decides, the tag documents."""

    return f"{pin['image']}:{pin['tag']}@{pin['digest']}"


def user_cache_dir() -> Path:
    override = os.environ.get("GREENAPI_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "greenapi" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "greenapi"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "greenapi"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class ContainerRuntime:
    """A Docker or Podman command line, called with argument lists (no shell)."""

    def __init__(self, name: str, command: Sequence[str], runner: Runner = subprocess.run) -> None:
        self.name = name
        self.command = list(command)
        self._runner = runner

    def call(self, *args: str, timeout: float = 120, check: bool = True) -> subprocess.CompletedProcess:
        try:
            result = self._runner(
                [*self.command, *args], capture_output=True, text=True, timeout=timeout,
                encoding="utf-8", errors="replace",
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise EnvironmentProblem(f"{self.name} {' '.join(args[:2])} failed: {error}", fix=RUNTIME_FIX) from error
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            raise EnvironmentProblem(
                f"{self.name} {' '.join(args[:2])} failed (exit {result.returncode}): {detail[-1] if detail else 'no output'}"
            )
        return result

    def available(self) -> bool:
        try:
            return self.call("info", timeout=30, check=False).returncode == 0
        except EnvironmentProblem:
            return False

    def image_present(self, reference: str) -> bool:
        return self.call("image", "inspect", reference, check=False, timeout=60).returncode == 0

    def pull(self, reference: str) -> None:
        self.call("pull", reference, timeout=1800)

    def image_id(self, reference: str) -> str | None:
        result = self.call("image", "inspect", "--format", "{{.Id}}", reference, check=False, timeout=60)
        value = (result.stdout or "").strip().splitlines()
        return value[0].strip() if result.returncode == 0 and value else None

    def save(self, reference: str, path: Path) -> None:
        self.call("save", "-o", str(path), reference, timeout=1800)

    def load(self, path: Path) -> list[str]:
        """Names or IDs reported by ``load`` ("Loaded image: x", "Loaded image ID: sha256:...")."""

        result = self.call("load", "-i", str(path), timeout=1800)
        loaded = []
        for line in (result.stdout or "").splitlines():
            if ":" in line and line.lower().startswith("loaded image"):
                loaded.extend(part.strip() for part in line.split(":", 1)[1].split(","))
        return [item for item in loaded if item]

    def tag(self, source: str, target: str) -> None:
        self.call("tag", source, target, timeout=60)

    def labelled(self) -> list[dict[str, str]]:
        result = self.call(
            "ps", "-a", "--filter", f"label={RUN_LABEL}",
            "--format", "{{.ID}}\t{{.Names}}\t{{.Label \"" + RUN_LABEL + "\"}}\t{{.Label \"" + PID_LABEL + "\"}}",
            check=False,
        )
        rows = []
        for line in (result.stdout or "").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[0].strip():
                rows.append({"id": parts[0], "name": parts[1], "run": parts[2], "pid": parts[3] if len(parts) > 3 else ""})
        return rows

    def remove(self, name: str) -> bool:
        return self.call("rm", "-f", name, check=False, timeout=60).returncode == 0

    def logs(self, name: str) -> str:
        result = self.call("logs", name, check=False, timeout=60)
        return (result.stdout or "") + (result.stderr or "")


def detect_runtime(
    preference: str = "auto",
    *,
    which: Callable[[str], str | None] = shutil.which,
    runner: Runner = subprocess.run,
) -> ContainerRuntime | None:
    """Configuration first, then Podman, then Docker, as scripts/_container-runtime.sh does."""

    candidates = [preference] if preference in ("podman", "docker") else ["podman", "docker"]
    for name in candidates:
        path = which(name)
        if not path:
            continue
        runtime = ContainerRuntime(name, [path], runner)
        if runtime.available():
            return runtime
    return None


def require_runtime(preference: str = "auto", **kwargs: Any) -> ContainerRuntime:
    runtime = detect_runtime(preference, **kwargs)
    if runtime is None:
        wanted = preference if preference in ("podman", "docker") else "Podman or Docker"
        raise EnvironmentProblem(f"No working container runtime found ({wanted}).", fix=RUNTIME_FIX)
    return runtime


@dataclass
class Port:
    host_port: int
    container_port: int
    host_ip: str = "127.0.0.1"


@dataclass
class Mount:
    source: Path
    target: str
    read_only: bool = False


@dataclass
class ContainerSpec:
    service: str
    image: str
    ports: list[Port] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    mounts: list[Mount] = field(default_factory=list)
    memory: str | None = None
    args: list[str] = field(default_factory=list)
    ready: Callable[[], bool] | None = None
    ready_timeout_s: float = 90.0
    user: str | None = None


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            output = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=10
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return True
        return str(pid) in output
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class ServiceManager:
    """Starts labelled containers for one run and always tears them down."""

    def __init__(
        self,
        runtime: ContainerRuntime,
        run_id: str,
        logs_dir: Path,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.runtime = runtime
        self.run_id = run_id
        self.logs_dir = Path(logs_dir)
        self.started: list[ContainerSpec] = []
        self.names: dict[str, str] = {}
        self._sleep = sleep
        self._clock = clock

    def container_name(self, service: str) -> str:
        return f"greenapi-{self.run_id}-{service}".lower()

    def remove_orphans(self) -> list[str]:
        removed = []
        for row in self.runtime.labelled():
            if row["run"] == self.run_id:
                continue
            pid = int(row["pid"]) if row.get("pid", "").isdigit() else 0
            if pid and pid != os.getpid() and pid_alive(pid):
                continue
            if self.runtime.remove(row["id"]):
                removed.append(row["name"] or row["id"])
        return removed

    def run_arguments(self, spec: ContainerSpec) -> list[str]:
        name = self.container_name(spec.service)
        args = [
            "run", "-d", "--name", name,
            "--label", f"{RUN_LABEL}={self.run_id}",
            "--label", f"{SERVICE_LABEL}={spec.service}",
            "--label", f"{PID_LABEL}={os.getpid()}",
        ]
        if spec.memory:
            args += ["--memory", spec.memory]
        if spec.user:
            args += ["--user", spec.user]
        for port in spec.ports:
            args += ["-p", f"{port.host_ip}:{port.host_port}:{port.container_port}"]
        for key, value in sorted(spec.env.items()):
            args += ["-e", f"{key}={value}"]
        for mount in spec.mounts:
            option = f"type=bind,source={Path(mount.source).resolve()},target={mount.target}"
            args += ["--mount", option + (",readonly" if mount.read_only else "")]
        return [*args, spec.image, *spec.args]

    def start(self, spec: ContainerSpec) -> str:
        name = self.container_name(spec.service)
        self.runtime.remove(name)
        result = self.runtime.call(*self.run_arguments(spec), check=False, timeout=300)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            fix = None
            if "address already in use" in detail.lower() or "port is already allocated" in detail.lower():
                ports = ", ".join(str(p.host_port) for p in spec.ports)
                fix = f"Free port {ports} or choose another one with services.ports.{spec.service}."
            raise EnvironmentProblem(f"Cannot start {spec.service}: {detail.splitlines()[-1] if detail else 'no output'}", fix=fix)
        self.started.append(spec)
        self.names[spec.service] = name
        if spec.ready is not None:
            deadline = self._clock() + spec.ready_timeout_s
            while not spec.ready():
                if self._clock() > deadline:
                    self.save_logs(spec.service)
                    raise EnvironmentProblem(
                        f"{spec.service} was not ready after {spec.ready_timeout_s:.0f} s; see logs/{spec.service}.log."
                    )
                self._sleep(0.25)
        return name

    def save_logs(self, service: str) -> Path | None:
        name = self.names.get(service)
        if not name:
            return None
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        target = self.logs_dir / f"{service}.log"
        target.write_text(self.runtime.logs(name), encoding="utf-8")
        return target

    def teardown(self) -> list[str]:
        """Logs, then removal in reverse start order; never raises."""

        problems = []
        for spec in reversed(self.started):
            try:
                self.save_logs(spec.service)
            except (OSError, EnvironmentProblem) as error:
                problems.append(f"logs of {spec.service}: {error}")
            name = self.names.get(spec.service)
            if name and not self.runtime.remove(name):
                problems.append(f"could not remove container {name}")
        self.started.clear()
        return problems

    def __enter__(self) -> "ServiceManager":
        return self

    def __exit__(self, *exc: object) -> None:
        self.teardown()


class ArtefactCache:
    """Images pulled by digest and the Java agent checked by checksum (NFR-014)."""

    def __init__(
        self,
        root: Path | None = None,
        versions: Mapping[str, Any] | None = None,
        *,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.root = Path(root) if root else user_cache_dir()
        self.versions = dict(versions or load_versions())
        self._opener = opener or urllib.request.urlopen

    @property
    def agent_path(self) -> Path:
        agent = self.versions["java_agent"]
        return self.root / "agents" / f"{agent['name']}-{agent['version']}.jar"

    def agent_jar(self, *, download: bool = True) -> Path:
        agent = self.versions["java_agent"]
        target = self.agent_path
        if target.is_file() and sha256_file(target) == agent["sha256"]:
            return target
        if target.is_file():
            target.unlink()
        if not download:
            raise EnvironmentProblem(
                f"The OpenTelemetry Java agent {agent['version']} is not in the cache {self.root}.",
                fix="Run 'greenapi prefetch' while online, or import an offline bundle.",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        try:
            with self._opener(agent["url"], timeout=120) as response, partial.open("wb") as handle:
                shutil.copyfileobj(response, handle)
        except (OSError, urllib.error.URLError) as error:
            partial.unlink(missing_ok=True)
            raise EnvironmentProblem(
                f"Cannot download the OpenTelemetry Java agent from {agent['url']}: {error}",
                fix="Check the network or run 'greenapi prefetch --import <bundle>'.",
            ) from error
        actual = sha256_file(partial)
        if actual != agent["sha256"]:
            partial.unlink(missing_ok=True)
            raise EnvironmentProblem(
                f"The downloaded Java agent has checksum {actual}, expected {agent['sha256']} (NFR-014); it was deleted."
            )
        partial.replace(target)
        return target

    @property
    def state_path(self) -> Path:
        return self.root / "bundle.json"

    def state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"schema": "greenapi.cache-state/v1", "images": {}}

    def save_state(self, state: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        partial = self.state_path.with_suffix(".part")
        partial.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        partial.replace(self.state_path)

    def verified_alias(self, runtime: ContainerRuntime, service: str) -> str | None:
        """The local alias of an image restored from a bundle, if its ID still matches."""

        pin = self.versions["images"][service]
        entry = (self.state().get("images") or {}).get(service) or {}
        alias = entry.get("alias")
        if not alias or entry.get("digest") != pin["digest"] or not entry.get("image_id"):
            return None
        return alias if runtime.image_id(alias) == entry["image_id"] else None

    def ensure_image(self, runtime: ContainerRuntime, service: str, *, pull: bool = True) -> str:
        reference = image_reference(self.versions["images"][service])
        if runtime.image_present(reference):
            return reference
        alias = self.verified_alias(runtime, service)
        if alias:
            return alias
        if not pull:
            raise EnvironmentProblem(
                f"Image {reference} is not available locally.",
                fix="Run 'greenapi prefetch' while online, or import an offline bundle.",
            )
        runtime.pull(reference)
        return reference

    def memory_limit(self, service: str) -> str | None:
        return self.versions["images"].get(service, {}).get("memory_limit")
