"""Target wiring without code change (P04-T05, NFR-001, PRM-02).

The observed service only gets environment variables: each dependency's base
URL points to its egress route on the recorder, and ``JAVA_TOOL_OPTIONS``
attaches the OpenTelemetry Java agent. With ``target.start.command`` the tool
starts the process itself; otherwise it prints the environment lines in
PowerShell and POSIX syntax and waits for the health URL.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from importlib.resources import files
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO

import yaml

from greenapi.errors import EnvironmentProblem
from greenapi.safety import LOOPBACK

Probe = Callable[[str], bool]


def agent_environment(
    *,
    agent_jar: Path | str,
    endpoint: str,
    service: str,
    run_id: str,
    existing_java_tool_options: str | None = None,
) -> dict[str, str]:
    template = yaml.safe_load(files("greenapi.resources").joinpath("otel-agent-env.yaml").read_text(encoding="utf-8"))
    values = {"agent_jar": str(agent_jar), "endpoint": endpoint, "service": service, "run_id": run_id}
    environment = {name: str(value).format(**values) for name, value in template.items()}
    if existing_java_tool_options:
        environment["JAVA_TOOL_OPTIONS"] = f"{existing_java_tool_options} {environment['JAVA_TOOL_OPTIONS']}"
    return environment


def target_environment(
    config: Mapping[str, Any],
    egress_urls: Mapping[str, str],
    agent_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    environment: dict[str, str] = {}
    for dependency in config.get("dependencies") or []:
        name, env_name = dependency.get("name"), dependency.get("env")
        if env_name and name in egress_urls:
            environment[str(env_name)] = egress_urls[name]
    environment.update({str(k): str(v) for k, v in ((config.get("target") or {}).get("start") or {}).get("env", {}).items()})
    if agent_env:
        environment.update(agent_env)
    return environment


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _posix_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def env_lines(environment: Mapping[str, str], shell: str) -> list[str]:
    if shell == "powershell":
        return [f"$env:{name} = {_powershell_quote(value)}" for name, value in sorted(environment.items())]
    return [f"export {name}={_posix_quote(value)}" for name, value in sorted(environment.items())]


def http_ok(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, method="GET"), timeout=2) as response:
            return 200 <= response.status < 400
    except urllib.error.HTTPError as error:
        return 200 <= error.code < 400
    except (OSError, urllib.error.URLError, ValueError):
        return False


def health_url(config: Mapping[str, Any]) -> str:
    target = config.get("target") or {}
    health = ((target.get("start") or {}).get("health")) or "/"
    return str(target.get("url", "")).rstrip("/") + "/" + str(health).lstrip("/")


class TargetProcess:
    """A target started from ``target.start.command``, stopped as a process tree."""

    def __init__(self, command: str, environment: Mapping[str, str], log_path: Path, cwd: Path | None = None) -> None:
        self.command = command
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log: TextIO = self.log_path.open("a", encoding="utf-8")
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        else:
            kwargs["start_new_session"] = True
        try:
            self.process = subprocess.Popen(
                command, shell=True, cwd=str(cwd) if cwd else None, env={**os.environ, **environment},
                stdout=self._log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs,
            )
        except OSError as error:
            self._log.close()
            raise EnvironmentProblem(f"Cannot start the target with {command!r}: {error}") from error

    def running(self) -> bool:
        return self.process.poll() is None

    def stop(self, timeout_s: float = 15.0) -> None:
        if self.process.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True, timeout=30)
                else:
                    os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=timeout_s)
            except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
                pass
            if self.process.poll() is None:
                try:
                    if os.name == "nt":
                        self.process.kill()
                    else:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    self.process.wait(timeout=5)
                except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
                    pass
        if not self._log.closed:
            self._log.close()

    def log_tail(self, lines: int = 20) -> str:
        try:
            return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
        except OSError:
            return ""


class TargetWiring:
    """Starts or waits for the target; idempotent so any stage can call it."""

    def __init__(
        self,
        config: Mapping[str, Any],
        *,
        run_dir: Path,
        egress_urls: Mapping[str, str],
        agent_env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
        probe: Probe = http_ok,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        out: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.run_dir = Path(run_dir)
        self.environment = target_environment(config, egress_urls, agent_env)
        self.cwd = cwd
        self.probe = probe
        self.sleep = sleep
        self.clock = clock
        self.out = out or (lambda line: print(line, file=sys.stderr))
        self.process: TargetProcess | None = None
        self.status: str | None = None

    @property
    def timeout_s(self) -> float:
        return float(((self.config.get("target") or {}).get("start") or {}).get("timeout_s") or 90)

    def ensure_started(self) -> str:
        if self.status is not None and (self.process is None or self.process.running()):
            return self.status
        url = health_url(self.config)
        command = ((self.config.get("target") or {}).get("start") or {}).get("command")
        if self.probe(url):
            self.status = "external"
            if command:
                self.out(
                    f"The target already answers on {url}; greenapi did not start it, so its dependency base URLs "
                    "may not point to the recorder."
                )
            return self.status
        if command:
            self.process = TargetProcess(str(command), self.environment, self.run_dir / "logs" / "target.log", self.cwd)
            self._wait(url, started=True)
            self.status = "started"
            return self.status
        self.out("Start the target with these variables, then greenapi continues when it answers:")
        self.out("  PowerShell:")
        for line in env_lines(self.environment, "powershell"):
            self.out(f"    {line}")
        self.out("  POSIX shell:")
        for line in env_lines(self.environment, "posix"):
            self.out(f"    {line}")
        self._wait(url, started=False)
        self.status = "waited"
        return self.status

    def _wait(self, url: str, *, started: bool) -> None:
        deadline = self.clock() + self.timeout_s
        while not self.probe(url):
            if self.process is not None and not self.process.running():
                tail = self.process.log_tail()
                raise EnvironmentProblem(
                    f"The target exited with code {self.process.process.returncode} before answering on {url}.\n{tail}",
                    fix="Check logs/target.log and target.start.command.",
                )
            if self.clock() > deadline:
                tail = self.process.log_tail() if self.process else ""
                self.stop()
                raise EnvironmentProblem(
                    f"The target did not answer on {url} within {self.timeout_s:.0f} s." + (f"\n{tail}" if tail else ""),
                    fix="Raise target.start.timeout_s or check target.url and target.start.health.",
                )
            self.sleep(0.5)

    def stop(self) -> None:
        if self.process is not None:
            self.process.stop()
        self.process = None
        self.status = None


def is_local(url: str) -> bool:
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").lower() in LOOPBACK
