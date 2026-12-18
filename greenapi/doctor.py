"""``greenapi doctor`` and the preflight of ``greenapi run`` (P10-T02).

Checks live in a registry so the Lab kit adds its own (``greenapi doctor
--lab``). Each check returns pass, warn or fail with a one-line fix for
Windows, macOS and Linux. A failed required check gives exit 6 (5 when the
configuration itself is wrong).
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

from greenapi.errors import EnvironmentProblem, InputError
from greenapi.observers.containers import (
    ArtefactCache,
    ContainerRuntime,
    detect_runtime,
    image_reference,
    load_versions,
    sha256_file,
)
from greenapi.ports import port_in_use, port_owner
from greenapi.safety import host_allowed

MIN_HOST_MEMORY = 8 * 1024**3
MIN_RUNTIME_MEMORY = 4 * 1024**3
MIN_DISK = 2 * 1024**3
CRITICAL_DISK = 512 * 1024**2
SERVICE_STAGES = {"endpoints", "record", "mock", "replay", "simulate"}


@dataclass
class CheckResult:
    name: str
    status: str  # pass | warn | fail
    message: str
    fix: str | None = None
    exit_code: int = 6

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "message": self.message, "fix": self.fix}


@dataclass
class DoctorContext:
    config: Mapping[str, Any]
    stages: Sequence[str] = ()
    lab: bool = False
    which: Callable[[str], str | None] = shutil.which
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run
    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    system: str = field(default_factory=platform.system)
    port_busy: Callable[[int], bool] = port_in_use
    disk_free: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free
    host_memory: Callable[[], int | None] | None = None
    cache: ArtefactCache | None = None
    runtime: ContainerRuntime | None | bool = False
    versions: Mapping[str, Any] = field(default_factory=load_versions)

    def container_runtime(self) -> ContainerRuntime | None:
        if self.runtime is False:
            preference = str((self.config.get("services") or {}).get("runtime") or "auto")
            self.runtime = detect_runtime(preference, which=self.which, runner=self.runner)
        return self.runtime  # type: ignore[return-value]

    def artefacts(self) -> ArtefactCache:
        if self.cache is None:
            self.cache = ArtefactCache(versions=self.versions)
        return self.cache

    def needs_services(self) -> bool:
        return not self.stages or bool(SERVICE_STAGES & set(self.stages))

    def needs_containers(self) -> bool:
        services = self.config.get("services") or {}
        mocked = any((dep.get("mode") or "mock") == "mock" for dep in self.config.get("dependencies") or [])
        microcks = (services.get("microcks") or {}).get("mode", "auto") == "auto" and mocked
        collector = (services.get("collector") or {}).get("mode", "auto") == "auto"
        return self.needs_services() and (microcks or collector)

    def offline(self) -> bool:
        return bool((self.config.get("services") or {}).get("offline"))


def fix_for(context: DoctorContext, windows: str, macos: str, linux: str) -> str:
    return {"Windows": windows, "Darwin": macos}.get(context.system, linux)


Check = Callable[[DoctorContext], "CheckResult | None"]


class CheckRegistry:
    def __init__(self) -> None:
        self._checks: list[tuple[str, Check, bool, bool]] = []

    def register(self, name: str, check: Check, *, preflight: bool = False, lab_only: bool = False) -> None:
        if any(existing == name for existing, *_ in self._checks):
            raise ValueError(f"Doctor check {name!r} is already registered.")
        self._checks.append((name, check, preflight, lab_only))

    def names(self) -> list[str]:
        return [name for name, *_ in self._checks]

    def run(self, context: DoctorContext, *, preflight: bool = False) -> list[CheckResult]:
        if context.lab:
            import greenapi.lab  # noqa: F401 - the Lab kit registers its checks on import (P13-T01)
        results = []
        for name, check, in_preflight, lab_only in self._checks:
            if preflight and not in_preflight:
                continue
            if lab_only and not context.lab:
                continue
            try:
                result = check(context)
            except Exception as error:  # noqa: BLE001 - a broken check must not hide the others
                result = CheckResult(name, "warn", f"check could not run: {error}")
            if result is not None:
                results.append(result)
        return results


# -- built-in checks ---------------------------------------------------------------------------
def check_python(context: DoctorContext) -> CheckResult:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info >= (3, 10):
        return CheckResult("python", "pass", f"Python {version}")
    return CheckResult(
        "python", "fail", f"Python {version} is older than 3.10",
        fix_for(context, "winget install Python.Python.3.12", "brew install python@3.12", "Install python3.12 with your package manager"),
    )


def check_pyyaml(context: DoctorContext) -> CheckResult:
    try:
        import yaml
    except ImportError:
        return CheckResult("pyyaml", "fail", "PyYAML is not installed", "python -m pip install PyYAML")
    return CheckResult("pyyaml", "pass", f"PyYAML {getattr(yaml, '__version__', '?')}")


def check_configuration_files(context: DoctorContext) -> CheckResult:
    config = context.config
    missing = []
    for dependency in config.get("dependencies") or []:
        if dependency.get("contract") and not Path(dependency["contract"]).is_file():
            missing.append(f"dependencies[{dependency['name']}].contract")
    for journey in config.get("journeys") or []:
        for key in ("arazzo", "inputs"):
            if journey.get(key) and not Path(journey[key]).is_file():
                missing.append(f"journeys[{journey['id']}].{key}")
    openapi = (config.get("target") or {}).get("openapi")
    if openapi and "://" not in str(openapi) and not Path(openapi).is_file():
        missing.append("target.openapi")
    har = (config.get("record") or {}).get("har")
    if har and not Path(har).is_file():
        missing.append("record.har")
    if missing:
        return CheckResult("configuration files", "fail", "missing: " + ", ".join(missing),
                           "Fix the paths in greenapi.yaml (relative to the file).", exit_code=5)
    return CheckResult("configuration files", "pass", "every configured file exists")


def check_safety(context: DoctorContext) -> CheckResult:
    config = context.config
    allow = (config.get("safety") or {}).get("allow_hosts") or []
    refused = []
    target = str((config.get("target") or {}).get("url") or "")
    if target and not host_allowed(target, allow):
        refused.append(f"target {urlsplit(target).hostname}")
    for dependency in config.get("dependencies") or []:
        if (dependency.get("mode") or "mock") == "real" and dependency.get("url") and not host_allowed(str(dependency["url"]), allow):
            refused.append(f"dependency {dependency['name']} ({urlsplit(str(dependency['url'])).hostname})")
    if refused:
        return CheckResult("safety", "fail", "hosts outside safety.allow_hosts: " + ", ".join(refused),
                           "Add each host to safety.allow_hosts only if calling it is safe.", exit_code=5)
    return CheckResult("safety", "pass", f"target and real dependencies are in safety.allow_hosts ({', '.join(allow)})")


def check_container_runtime(context: DoctorContext) -> CheckResult:
    runtime = context.container_runtime()
    required = context.needs_containers()
    if runtime is not None:
        return CheckResult("container runtime", "pass", f"{runtime.name} answers")
    return CheckResult(
        "container runtime",
        "fail" if required else "warn",
        "no working Podman or Docker" + ("" if required else " (not needed by this configuration)"),
        fix_for(
            context,
            "Install and start Podman Desktop or Docker Desktop, or set services.microcks.mode and services.collector.mode to url or off",
            "brew install podman && podman machine init && podman machine start",
            "Install podman (or docker) with your package manager and start it",
        ),
    )


def _runtime_memory(runtime: ContainerRuntime) -> int | None:
    template = "{{.Host.MemTotal}}" if runtime.name == "podman" else "{{.MemTotal}}"
    result = runtime.call("info", "--format", template, check=False, timeout=30)
    text = (result.stdout or "").strip()
    return int(text) if text.isdigit() else None


def check_runtime_memory(context: DoctorContext) -> CheckResult | None:
    runtime = context.container_runtime()
    if runtime is None or not context.needs_containers():
        return None
    memory = _runtime_memory(runtime)
    if memory is None:
        return CheckResult("runtime memory", "warn", "the container runtime did not report its memory")
    gib = memory / 1024**3
    if memory < MIN_RUNTIME_MEMORY:
        return CheckResult(
            "runtime memory", "warn", f"{gib:.1f} GiB available to {runtime.name}, under the 4 GiB of NFR-011",
            fix_for(context, "Raise the memory of the Docker Desktop VM or of the Podman machine (podman machine set --memory 4096)",
                    "podman machine set --memory 4096 (or Docker Desktop > Resources)", "Free memory for the containers"),
        )
    return CheckResult("runtime memory", "pass", f"{gib:.1f} GiB available to {runtime.name}")


def _host_memory() -> int | None:
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
        elif sys.platform == "darwin":
            output = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout
            return int(output.strip())
        elif os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = Status()
            status.dwLength = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None
    return None


def check_host_memory(context: DoctorContext) -> CheckResult:
    memory = (context.host_memory or _host_memory)()
    if memory is None:
        return CheckResult("host memory", "warn", "could not read the host memory")
    gib = memory / 1024**3
    if memory < MIN_HOST_MEMORY:
        return CheckResult("host memory", "warn", f"{gib:.1f} GiB, under the 8 GiB the demo and the Lab expect",
                           "Close other applications; the demo stays within 4 GiB (NFR-011).")
    return CheckResult("host memory", "pass", f"{gib:.1f} GiB")


def check_disk(context: DoctorContext) -> CheckResult:
    report_dir = Path(str((context.config.get("report") or {}).get("dir") or "."))
    probe = report_dir if report_dir.exists() else Path.cwd()
    free = context.disk_free(probe)
    gib = free / 1024**3
    if free < CRITICAL_DISK:
        return CheckResult("disk space", "fail", f"{gib:.2f} GiB free", "Free disk space or run 'greenapi clean'.")
    if free < MIN_DISK:
        return CheckResult("disk space", "warn", f"{gib:.1f} GiB free (images need about 2 GiB)", "Free disk space or run 'greenapi clean'.")
    return CheckResult("disk space", "pass", f"{gib:.1f} GiB free")


def check_ports(context: DoctorContext) -> CheckResult | None:
    if not context.needs_services():
        return None
    config = context.config
    busy = []
    for key, port in sorted(((config.get("services") or {}).get("ports") or {}).items()):
        if port and context.port_busy(int(port)):
            owner = port_owner(int(port))
            busy.append(f"{key}={port}" + (f" ({owner})" if owner else ""))
    target = config.get("target") or {}
    if ((target.get("start") or {}).get("command")):
        port = urlsplit(str(target.get("url"))).port
        if port and context.port_busy(port):
            busy.append(f"target={port} (greenapi starts the target, but the port is taken)")
    if busy:
        return CheckResult("ports", "fail", "in use: " + ", ".join(busy),
                           "Stop the process holding the port, or change services.ports / target.url.")
    return CheckResult("ports", "pass", "the port map is free")


def check_images(context: DoctorContext) -> CheckResult | None:
    if not context.needs_containers():
        return None
    runtime = context.container_runtime()
    if runtime is None:
        return None
    services = context.config.get("services") or {}
    wanted = []
    if (services.get("microcks") or {}).get("mode", "auto") == "auto":
        wanted.append("microcks")
    if (services.get("collector") or {}).get("mode", "auto") == "auto":
        wanted.append("collector")
    missing = [name for name in wanted if not runtime.image_present(image_reference(context.versions["images"][name]))]
    if missing:
        offline = context.offline()
        return CheckResult(
            "images", "fail" if offline else "warn",
            f"not pulled yet: {', '.join(missing)}" + (" (offline profile)" if offline else " (pulled on first run)"),
            "Run 'greenapi prefetch' while online, or 'greenapi prefetch --import <bundle>'.",
        )
    return CheckResult("images", "pass", "pinned images are present: " + ", ".join(wanted))


def check_agent(context: DoctorContext) -> CheckResult | None:
    config = context.config
    collector = ((config.get("services") or {}).get("collector") or {}).get("mode", "auto")
    if not (config.get("target") or {}).get("java_agent") or collector == "off":
        return None
    cache = context.artefacts()
    path = cache.agent_path
    expected = context.versions["java_agent"]["sha256"]
    if path.is_file() and sha256_file(path) == expected:
        return CheckResult("java agent", "pass", f"{path.name} with a matching checksum")
    state = "has a wrong checksum" if path.is_file() else "is not cached"
    return CheckResult(
        "java agent", "fail" if context.offline() else "warn", f"the OpenTelemetry Java agent {state}",
        "Run 'greenapi prefetch' while online, or 'greenapi prefetch --import <bundle>'.",
    )


def _version_of(context: DoctorContext, command: list[str]) -> str | None:
    if not context.which(command[0]):
        return None
    try:
        result = context.runner(command, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    text = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()
    return text[0] if text else command[0]


def check_jdk(context: DoctorContext) -> CheckResult | None:
    if not context.lab and str(context.config.get("profile")) != "demo":
        return None
    java = _version_of(context, ["java", "-version"])
    maven = _version_of(context, ["mvn", "-v"])
    if java and maven:
        return CheckResult("jdk and maven", "pass", f"{java}; {maven}")
    return CheckResult(
        "jdk and maven", "warn",
        "JDK 17+ and Maven are needed to build the demo orchestrator (or use its prebuilt image)",
        fix_for(context, "winget install EclipseAdoptium.Temurin.17.JDK Apache.Maven", "brew install openjdk@17 maven",
                "Install openjdk-17-jdk and maven with your package manager"),
    )


def check_spectral(context: DoctorContext) -> CheckResult:
    if context.which("spectral"):
        return CheckResult("spectral", "pass", "spectral is on PATH (Arazzo and season-1 lint)")
    version = (context.versions.get("spectral") or {}).get("version", "6")
    return CheckResult("spectral", "warn", "spectral is not installed: lint is skipped (optional)",
                       f"npm install -g @stoplight/spectral-cli@{version}")


def check_season1(context: DoctorContext) -> CheckResult:
    from greenapi import season1

    try:
        analyzer = season1.season1_file(season1.ANALYZER)
    except Exception as error:  # noqa: BLE001
        return CheckResult("season-1 analyzer", "fail", str(error), "Reinstall greenapi from the repository.")
    if not analyzer.is_file():
        return CheckResult("season-1 analyzer", "fail", f"{analyzer} is missing", "Reinstall greenapi from the repository.")
    return CheckResult("season-1 analyzer", "pass", f"{analyzer.name} found")


def check_lab_sample(context: DoctorContext) -> CheckResult:
    from greenapi import season1

    sample = season1.season1_root() / "samples" / "journey-demo" / "greenapi.yaml"
    if sample.is_file():
        return CheckResult("lab sample", "pass", "samples/journey-demo is present")
    return CheckResult("lab sample", "fail", "samples/journey-demo/greenapi.yaml is missing", "Clone the Lab repository again.")


DEFAULT_REGISTRY = CheckRegistry()
for _name, _check, _preflight in (
    ("python", check_python, True),
    ("pyyaml", check_pyyaml, True),
    ("season-1 analyzer", check_season1, True),
    ("configuration files", check_configuration_files, True),
    ("safety", check_safety, True),
    ("container runtime", check_container_runtime, True),
    ("runtime memory", check_runtime_memory, False),
    ("host memory", check_host_memory, False),
    ("disk space", check_disk, True),
    ("ports", check_ports, True),
    ("images", check_images, True),
    ("java agent", check_agent, True),
    ("jdk and maven", check_jdk, False),
    ("spectral", check_spectral, False),
):
    DEFAULT_REGISTRY.register(_name, _check, preflight=_preflight)
DEFAULT_REGISTRY.register("lab sample", check_lab_sample, lab_only=True)


def overall(results: Sequence[CheckResult]) -> tuple[str, int]:
    failed = [result for result in results if result.status == "fail"]
    if failed:
        return "fail", 6
    if any(result.status == "warn" for result in results):
        return "warn", 0
    return "pass", 0


def render(results: Sequence[CheckResult]) -> str:
    lines = []
    for result in results:
        lines.append(f"[{result.status}] {result.name}: {result.message}")
        if result.fix and result.status != "pass":
            lines.append(f"       fix: {result.fix}")
    status, code = overall(results)
    lines.append(f"doctor: {status} (exit {code})")
    return "\n".join(lines)


def to_json(results: Sequence[CheckResult]) -> str:
    status, code = overall(results)
    return json.dumps({"status": status, "exit_code": code, "checks": [r.to_json() for r in results]}, indent=2)


def preflight(context: DoctorContext, registry: CheckRegistry = DEFAULT_REGISTRY) -> list[CheckResult]:
    """Checks relevant to the selected stages; raises on the first required failure."""

    results = registry.run(context, preflight=True)
    failed = [result for result in results if result.status == "fail"]
    if failed:
        first = failed[0]
        message = f"Preflight: {first.name}: {first.message}"
        if len(failed) > 1:
            message += f" (and {len(failed) - 1} more: run 'greenapi doctor')"
        error_type = InputError if first.exit_code == 5 else EnvironmentProblem
        raise error_type(message, fix=first.fix)
    return results
