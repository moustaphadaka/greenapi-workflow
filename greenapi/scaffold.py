"""``greenapi init``: a working greenapi.yaml for an existing API (P10-T04, FR-024, PRM-02).

The command looks at a project folder without running anything: OpenAPI and
Arazzo files, HAR recordings, a Spring Boot project (Maven or Gradle) and the
base-URL properties of its ``application`` files, Docker Compose files. Each
finding becomes a configuration entry with a comment naming where it was
found. Every detected dependency is written in ``mock`` mode: ``real`` mode is
an explicit edit (NFR-007). Only names, paths and base URLs stripped of
credentials, query and fragment are copied: never a value of a key that looks
like a secret.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

import yaml

SKIP_DIRS = frozenset({
    "node_modules", "target", "build", "dist", "out", "bin", "obj", "venv", "env", "__pycache__",
    "reports", "site-packages", "vendor", "coverage", "tmp",
})
MAX_BYTES = 5 * 1024 * 1024
MAX_FILES = 20000
COMPOSE_NAMES = frozenset({"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"})
SPRING_FILE = re.compile(r"^application(?:-(?P<profile>[\w.-]+))?\.(?:properties|ya?ml)$")
PLACEHOLDER = re.compile(r"^\$\{(?P<name>[^:}]+)(?::(?P<default>[^}]*))?\}$")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
URL_KEY = re.compile(r"(?:^|[.\-_])(?:url|uri|base-?url|baseurl|base-?uri|endpoint|address)$", re.IGNORECASE)
SPEC_KEY = re.compile(r'^\s*["\']?(openapi|swagger|arazzo)["\']?\s*:', re.MULTILINE)
JSON_SPEC_KEY = re.compile(r'"(openapi|swagger|arazzo)"\s*:')
GENERIC_TOKENS = frozenset({
    "url", "uri", "base", "baseurl", "baseuri", "endpoint", "endpoints", "address", "host", "app", "application",
    "config", "configuration", "external", "remote", "http", "https", "rest", "api", "apis", "service",
    "services", "integration", "integrations", "client", "webclient", "feign", "openfeign", "spring", "cloud",
    "target", "downstream", "backend", "backends", "properties", "settings", "com", "org", "fr", "io", "net",
})
INFRASTRUCTURE = (
    "spring.datasource", "spring.r2dbc", "spring.data", "spring.redis", "spring.kafka", "spring.rabbitmq",
    "spring.cloud.config", "spring.cloud.consul", "spring.boot.admin", "spring.jpa", "spring.flyway",
    "spring.liquibase", "spring.security", "spring.mail", "management.", "eureka.", "server.", "logging.",
    "otel.", "springdoc.", "info.",
)
SECRET_WORDS = ("password", "passwd", "secret", "token", "apikey", "api-key", "api_key", "credential", "private", "auth")
CONTRACT_DIRS = frozenset({"contracts", "contract", "clients", "external", "dependencies", "deps", "downstream", "providers", "partners"})
ADR_DIRS = ("docs/adr", "doc/adr", "adr", "docs/decisions", "architecture/decisions")
INGRESS_PORT = 18600
FIRST_EGRESS_PORT = 18601
COLLECTOR_PORT = 14318
RESERVED_NAMES = frozenset({"ingress", "microcks", "collector"})


@dataclass
class Spec:
    path: str
    kind: str  # openapi | arazzo
    title: str = ""
    workflows: list[str] = field(default_factory=list)


@dataclass
class BaseUrl:
    name: str
    key: str
    env: str
    url: str | None
    source: str


@dataclass
class SpringProject:
    build: str  # maven | gradle
    path: str
    directory: str
    name: str
    start: str
    build_hint: str
    jar: str | None = None
    port: int = 8080
    context_path: str = ""
    actuator: bool = False
    springdoc: str | None = None
    properties: list[str] = field(default_factory=list)


@dataclass
class ComposeService:
    file: str
    service: str
    builds: bool
    port: int | None


@dataclass
class Detection:
    root: Path
    openapi: list[Spec] = field(default_factory=list)
    arazzo: list[Spec] = field(default_factory=list)
    har: list[str] = field(default_factory=list)
    spring: SpringProject | None = None
    base_urls: list[BaseUrl] = field(default_factory=list)
    compose: list[ComposeService] = field(default_factory=list)
    adr_dir: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class InitResult:
    path: Path
    text: str
    detection: Detection
    config: dict[str, Any]
    environment: dict[str, str]
    findings: list[str]


# -- helpers ------------------------------------------------------------------------------------
def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _walk(root: Path) -> Iterator[Path]:
    count = 0
    for directory, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIP_DIRS and not name.startswith("."))
        for name in sorted(names):
            count += 1
            if count > MAX_FILES:
                return
            yield Path(directory) / name


def _read_text(path: Path, limit: int = MAX_BYTES) -> str | None:
    try:
        if path.stat().st_size > limit:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def clean_url(value: str | None) -> str | None:
    """Scheme, host, port and path only: credentials, query and fragment never leave the project."""

    if not value:
        return None
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


def relaxed_env_name(key: str) -> str:
    """Spring Boot relaxed binding: dots to underscores, dashes removed, upper case."""

    return re.sub(r"[^A-Z0-9_]", "", key.replace(".", "_").replace("-", "").upper())


def _tokens(text: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [token for token in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if token]


def dependency_name(key: str, url: str | None = None) -> str:
    """The last meaningful word of a base-URL key, else the host name."""

    tokens = [token for token in _tokens(key) if token not in GENERIC_TOKENS and not token.isdigit()]
    if tokens:
        return tokens[-1]
    host = urlsplit(url).hostname if url else None
    if host:
        words = [word for word in _tokens(host.split(".")[0]) if word not in GENERIC_TOKENS]
        if words:
            return "-".join(words)
    return "dependency"


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _secretish(key: str) -> bool:
    lowered = key.lower()
    return any(word in lowered for word in SECRET_WORDS)


# -- readers ------------------------------------------------------------------------------------
def parse_properties(text: str) -> list[tuple[str, str, int]]:
    """``key=value`` pairs of a Java properties file, with their line numbers."""

    pairs = []
    pending = ""
    start_line = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip() if not pending else raw.lstrip()
        if not pending:
            if not line or line.startswith(("#", "!")):
                continue
            start_line = number
        if line.endswith("\\") and not line.endswith("\\\\"):
            pending += line[:-1]
            continue
        line = pending + line
        pending = ""
        match = re.match(r"^((?:\\.|[^=:\s])+)\s*[=:\s]\s*(.*)$", line)
        if match:
            key = match.group(1).replace("\\", "")
            pairs.append((key, match.group(2).strip(), start_line))
        else:
            pairs.append((line.replace("\\", ""), "", start_line))
    return pairs


def _flatten(value: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield from _flatten(child, f"{prefix}.{key}" if prefix else str(key))
    elif not isinstance(value, list):
        yield prefix, value


def spring_values(path: Path) -> list[tuple[str, str, str]]:
    """(key, value, location) of an application.properties or application.yml file."""

    text = _read_text(path)
    if text is None:
        return []
    if path.suffix == ".properties":
        return [(key, value, f"{path.name}:{line}") for key, value, line in parse_properties(text)]
    values = []
    try:
        documents = [document for document in yaml.safe_load_all(text) if isinstance(document, Mapping)]
    except yaml.YAMLError:
        return []
    for document in documents:
        for key, value in _flatten(document):
            if value is not None and not isinstance(value, Mapping):
                values.append((key, str(value), path.name))
    return values


def _resolve(value: str) -> tuple[str | None, str | None]:
    """(environment variable, default) of ``${NAME:default}``; (None, value) otherwise."""

    match = PLACEHOLDER.match(value.strip())
    if not match:
        return None, value.strip()
    name = match.group("name").strip()
    return (name if ENV_NAME.match(name) else None), match.group("default")


def _port(value: str | None, default: int) -> int:
    _, resolved = _resolve(value or "")
    try:
        return int(str(resolved).strip())
    except (TypeError, ValueError):
        return default


def _sniff_spec(path: Path, root: Path) -> Spec | None:
    head = _read_text(path, limit=MAX_BYTES)
    pattern = JSON_SPEC_KEY if path.suffix == ".json" else SPEC_KEY
    if head is None or not pattern.search(head[:65536]):
        return None
    try:
        document = json.loads(head) if path.suffix == ".json" else yaml.safe_load(head)
    except (ValueError, yaml.YAMLError):
        return None
    if not isinstance(document, Mapping):
        return None
    info = document.get("info") if isinstance(document.get("info"), Mapping) else {}
    title = str(info.get("title") or "")
    if "arazzo" in document:
        workflows = [str(item.get("workflowId")) for item in document.get("workflows") or []
                     if isinstance(item, Mapping) and item.get("workflowId")]
        return Spec(_relative(path, root), "arazzo", title, workflows)
    if "openapi" in document or "swagger" in document:
        return Spec(_relative(path, root), "openapi", title)
    return None


def _xml_text(element: ET.Element | None, tag: str, ns: str) -> str | None:
    if element is None:
        return None
    child = element.find(f"{ns}{tag}")
    return child.text.strip() if child is not None and child.text else None


def _maven_project(path: Path, root: Path) -> SpringProject | None:
    try:
        tree = ET.parse(path)
    except (ET.ParseError, OSError):
        return None
    project = tree.getroot()
    ns = project.tag[: project.tag.index("}") + 1] if project.tag.startswith("{") else ""
    text = ET.tostring(project, encoding="unicode")
    if "org.springframework.boot" not in text:
        return None
    parent = project.find(f"{ns}parent")
    artifact = _xml_text(project, "artifactId", ns) or path.parent.name
    version = _xml_text(project, "version", ns) or _xml_text(parent, "version", ns)
    build = project.find(f"{ns}build")
    final_name = _xml_text(build, "finalName", ns)
    jar_name = final_name or (f"{artifact}-{version}" if version else artifact)
    directory = path.parent
    prefix = "" if directory == root else _relative(directory, root) + "/"
    wrapper = "./mvnw" if (directory / "mvnw").exists() or (root / "mvnw").exists() else "mvn"
    return SpringProject(
        build="maven",
        path=_relative(path, root),
        directory=_relative(directory, root) if directory != root else ".",
        name=artifact,
        start=f"java -jar {prefix}target/{jar_name}.jar",
        build_hint=f"{wrapper} -q -DskipTests package" + (f" -f {prefix}pom.xml" if prefix else ""),
        jar=f"{prefix}target/{jar_name}.jar",
        actuator="spring-boot-starter-actuator" in text,
        springdoc="/v3/api-docs" if "springdoc-openapi" in text else None,
    )


def _gradle_project(path: Path, root: Path) -> SpringProject | None:
    text = _read_text(path) or ""
    if "org.springframework.boot" not in text:
        return None
    directory = path.parent
    settings = next((directory / name for name in ("settings.gradle", "settings.gradle.kts") if (directory / name).is_file()), None)
    name = directory.name
    if settings is not None:
        match = re.search(r"rootProject\.name\s*=\s*['\"]([^'\"]+)['\"]", _read_text(settings) or "")
        if match:
            name = match.group(1)
    version = re.search(r"^\s*version\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    prefix = "" if directory == root else _relative(directory, root) + "/"
    wrapper = "./gradlew" if (directory / "gradlew").exists() else "gradle"
    jar = f"{prefix}build/libs/{name}-{version.group(1)}.jar" if version else None
    return SpringProject(
        build="gradle",
        path=_relative(path, root),
        directory=_relative(directory, root) if directory != root else ".",
        name=name,
        start=f"java -jar {jar}" if jar else f"{wrapper} -q bootRun",
        build_hint=f"{wrapper} -q bootJar",
        jar=jar,
        actuator="spring-boot-starter-actuator" in text,
        springdoc="/v3/api-docs" if "springdoc-openapi" in text else None,
    )


def _compose(path: Path, root: Path, detection: Detection) -> None:
    text = _read_text(path)
    try:
        document = yaml.safe_load(text or "") or {}
    except yaml.YAMLError:
        detection.notes.append(f"{_relative(path, root)} is not valid YAML; skipped.")
        return
    services = document.get("services") if isinstance(document, Mapping) else None
    if not isinstance(services, Mapping):
        return
    names = {str(name) for name in services}
    for name, service in services.items():
        if not isinstance(service, Mapping):
            continue
        port = None
        for mapping in service.get("ports") or []:
            if isinstance(mapping, Mapping) and mapping.get("published"):
                port = int(str(mapping["published"]).split("-")[0])
                break
            parts = str(mapping).split("/")[0].split(":")
            if len(parts) >= 2 and parts[-2].isdigit():
                port = int(parts[-2])
                break
        builds = "build" in service
        detection.compose.append(ComposeService(_relative(path, root), str(name), builds, port))
        if not builds:
            continue
        environment = service.get("environment") or {}
        if isinstance(environment, list):
            environment = dict(item.split("=", 1) for item in map(str, environment) if "=" in item)
        for key, value in environment.items():
            key = str(key)
            if _secretish(key) or value is None:
                continue
            url = clean_url(str(value))
            host = urlsplit(url).hostname if url else None
            if host in names and host != name:
                detection.base_urls.append(BaseUrl(
                    name=dependency_name(host),
                    key=key,
                    env=key if ENV_NAME.match(key) else relaxed_env_name(key),
                    url=url,
                    source=f"{_relative(path, root)} (service {name}, {key})",
                ))


# -- detection ----------------------------------------------------------------------------------
def detect(root: Path) -> Detection:
    root = Path(root).resolve()
    detection = Detection(root=root)
    spring_candidates: list[SpringProject] = []
    spring_files: list[Path] = []
    compose_files: list[Path] = []
    for path in _walk(root):
        name = path.name
        suffix = path.suffix.lower()
        if suffix == ".har":
            detection.har.append(_relative(path, root))
        elif name in COMPOSE_NAMES:
            compose_files.append(path)
        elif name == "pom.xml":
            project = _maven_project(path, root)
            if project:
                spring_candidates.append(project)
        elif name in ("build.gradle", "build.gradle.kts"):
            project = _gradle_project(path, root)
            if project:
                spring_candidates.append(project)
        elif SPRING_FILE.match(name) and path.parent.name in ("resources", "config"):
            spring_files.append(path)
        elif suffix in (".yaml", ".yml", ".json") and name not in ("greenapi.yaml", "package.json", "package-lock.json"):
            spec = _sniff_spec(path, root)
            if spec is not None:
                (detection.arazzo if spec.kind == "arazzo" else detection.openapi).append(spec)
    if spring_candidates:
        def rank(project: SpringProject) -> tuple[int, int]:
            directory = root / project.directory
            has_sources = (directory / "src" / "main").is_dir()
            return (0 if has_sources else 1, project.path.count("/"))

        detection.spring = sorted(spring_candidates, key=rank)[0]
        if len(spring_candidates) > 1:
            others = ", ".join(project.path for project in spring_candidates if project is not detection.spring)
            detection.notes.append(f"Other Spring Boot builds found: {others}.")
        _spring_properties(detection, spring_files)
    for path in compose_files:
        _compose(path, root, detection)
    _dedupe(detection)
    for candidate in ADR_DIRS:
        folder = root / candidate
        if folder.is_dir() and any(folder.glob("*.md")):
            detection.adr_dir = candidate
            break
    return detection


def _spring_properties(detection: Detection, files: Sequence[Path]) -> None:
    spring = detection.spring
    assert spring is not None
    root = detection.root
    base = root / spring.directory
    mine = [path for path in files if base in path.parents]

    def order(path: Path) -> tuple[int, str]:
        match = SPRING_FILE.match(path.name)
        return (1 if match and match.group("profile") else 0, path.name)

    values: dict[str, tuple[str, str]] = {}
    for path in sorted(mine, key=order):
        spring.properties.append(_relative(path, root))
        for key, value, location in spring_values(path):
            values.setdefault(key, (value, f"{_relative(path.parent, root)}/{location}"))
    spring.port = _port(values.get("server.port", ("",))[0], 8080)
    context = _resolve(values.get("server.servlet.context-path", ("",))[0])[1] or ""
    spring.context_path = "/" + context.strip("/") if context.strip("/") else ""
    application = _resolve(values.get("spring.application.name", ("",))[0])[1]
    if application:
        spring.name = application
    if spring.springdoc:
        docs = _resolve(values.get("springdoc.api-docs.path", ("",))[0])[1]
        spring.springdoc = docs or spring.springdoc
    for key, (value, location) in values.items():
        lowered = key.lower()
        if lowered.startswith(INFRASTRUCTURE) or _secretish(lowered) or not URL_KEY.search(key):
            continue
        env, resolved = _resolve(value)
        url = clean_url(resolved)
        if url is None and env is None:
            continue
        detection.base_urls.append(BaseUrl(
            name=dependency_name(key, url),
            key=key,
            env=env or relaxed_env_name(key),
            url=url,
            source=location,
        ))


def _dedupe(detection: Detection) -> None:
    seen: dict[str, BaseUrl] = {}
    envs: set[str] = set()
    for item in detection.base_urls:
        name = item.name if item.name not in RESERVED_NAMES else f"{item.name}-api"
        item.name = name
        if name in seen or item.env in envs:
            detection.notes.append(f"{item.key} ({item.source}) repeats dependency {name}; kept the first one.")
            continue
        seen[name] = item
        envs.add(item.env)
    detection.base_urls = list(seen.values())


# -- configuration --------------------------------------------------------------------------------
def _match_contract(name: str, specs: Sequence[Spec], used: set[str]) -> Spec | None:
    wanted = _normalise(name)
    if not wanted:
        return None
    candidates = []
    for spec in specs:
        if spec.path in used:
            continue
        stem = _normalise(Path(spec.path).name.split(".")[0])
        title = _normalise(spec.title)
        if wanted in stem or (title and wanted in title):
            in_contract_dir = any(part.lower() in CONTRACT_DIRS for part in Path(spec.path).parts[:-1])
            candidates.append((0 if in_contract_dir else 1, len(stem), spec.path, spec))
    return sorted(candidates)[0][3] if candidates else None


def _target_spec(detection: Detection, used: set[str]) -> tuple[str | None, str]:
    remaining = [spec for spec in detection.openapi if spec.path not in used]
    spring = detection.spring
    if spring is not None:
        prefix = "" if spring.directory == "." else spring.directory + "/"
        inside = [spec for spec in remaining if spec.path.startswith(prefix + "src/main/resources/")]
        if inside:
            return inside[0].path, f"{inside[0].path} (packaged with the Spring Boot application)"
    rooted = [spec for spec in remaining if "/" not in spec.path]
    if rooted:
        return rooted[0].path, f"{rooted[0].path} (at the project root)"
    outside = [spec for spec in remaining if not any(part.lower() in CONTRACT_DIRS for part in Path(spec.path).parts[:-1])]
    if len(outside) == 1:
        return outside[0].path, f"{outside[0].path} (the only OpenAPI file outside the contract folders)"
    if len(remaining) == 1 and not detection.base_urls:
        return remaining[0].path, f"{remaining[0].path} (the only OpenAPI file, and no dependency was detected)"
    if spring is not None and spring.springdoc:
        url = f"http://127.0.0.1:{spring.port}{spring.context_path}{spring.springdoc}"
        return url, f"{url} (springdoc serves the specification of the running application)"
    return None, ""


def _slug(text: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", text.lower())).strip("-") or "journey"


def build_config(detection: Detection) -> tuple[dict[str, Any], dict[str, list[str]], list[str]]:
    """The configuration, comments per entry, and the list of findings."""

    spring = detection.spring
    comments: dict[str, list[str]] = {}
    findings: list[str] = []
    project = spring.name if spring else detection.root.name
    target: dict[str, Any] = {
        "url": "http://127.0.0.1:8080",
        "openapi": None,
        "java_agent": bool(spring),
        "auth": {"bearer_env": None},
        "start": {"command": None, "env": {}, "health": "/", "timeout_s": 90},
    }
    if spring is not None:
        target["url"] = f"http://127.0.0.1:{spring.port}{spring.context_path}"
        target["start"].update({"command": spring.start, "health": "/actuator/health" if spring.actuator else "/", "timeout_s": 120})
        findings.append(f"Spring Boot ({spring.build}): {spring.path}, port {spring.port}" +
                        (f", context path {spring.context_path}" if spring.context_path else ""))
        comments["target"] = [
            f"Spring Boot project {spring.path} ({spring.build}); build it first: {spring.build_hint}",
            "greenapi starts it with target.start.command and sets the environment lines printed by greenapi init.",
        ]
        if not spring.actuator:
            comments["target"].append("No actuator dependency: the health check calls the root URL.")
    else:
        built = next((service for service in detection.compose if service.builds and service.port), None)
        if built is not None:
            target["url"] = f"http://127.0.0.1:{built.port}"
            findings.append(f"Docker Compose service {built.service} ({built.file}) publishes port {built.port}")
            comments["target"] = [
                f"Docker Compose service {built.service} ({built.file}) publishes port {built.port}.",
                "Start it yourself with the environment lines printed by greenapi init; inside a container,",
                "use host.docker.internal instead of 127.0.0.1 in those lines.",
            ]
        else:
            comments["target"] = ["No application build was detected: start your API yourself and set target.url."]
    used: set[str] = set()
    dependencies = []
    ports: dict[str, int] = {"ingress": INGRESS_PORT}
    for index, item in enumerate(detection.base_urls):
        contract = _match_contract(item.name, detection.openapi, used)
        if contract is not None:
            used.add(contract.path)
        entry = {"name": item.name, "contract": contract.path if contract else None, "mode": "mock", "url": None, "env": item.env}
        dependencies.append(entry)
        ports[item.name] = FIRST_EGRESS_PORT + index
        lines = [f"{item.name}: {item.key} in {item.source}"]
        if item.url:
            lines.append(f"real mode is an explicit edit: mode: real, url: {item.url} (its host must be in safety.allow_hosts)")
        if contract is None:
            lines.append("TODO: set contract to this dependency's OpenAPI file: Microcks needs it to mock the dependency.")
        comments[f"dependencies.{item.name}"] = lines
        findings.append(f"dependency {item.name}: {item.key} ({item.source})" + (f", contract {contract.path}" if contract else ", no contract found"))
    openapi, why = _target_spec(detection, used)
    target["openapi"] = openapi
    if openapi:
        comments["target.openapi"] = [f"Specification of the API: {why}"]
        findings.append(f"OpenAPI of the API: {why}")
    for spec in detection.openapi:
        if spec.path not in used and spec.path != openapi:
            findings.append(f"OpenAPI file not used: {spec.path}" + (f" ({spec.title})" if spec.title else ""))
    if target["java_agent"]:
        ports["collector"] = COLLECTOR_PORT
    journeys = []
    for spec in detection.arazzo:
        for workflow in spec.workflows:
            journeys.append({"id": workflow, "arazzo": spec.path, "inputs": None, "repeat": 3})
            findings.append(f"Arazzo workflow {workflow} ({spec.path})")
    if not journeys:
        journeys.append({"id": _slug(project), "arazzo": None, "inputs": None, "repeat": 3})
        comments["journeys"] = ["No Arazzo file found: the model stage writes the workflow from the recording."]
    record: dict[str, Any] = {"source": "auto", "command": None, "har": None, "timeout_s": 120}
    if detection.har:
        record.update({"source": "har", "har": detection.har[0]})
        findings.append(f"HAR recording: {detection.har[0]}")
        comments["record"] = [f"Recorded journey imported from {detection.har[0]}."]
        if len(detection.har) > 1:
            comments["record"].append("Other HAR files: " + ", ".join(detection.har[1:]))
    else:
        comments["record"] = [
            "No HAR file found: greenapi asks you to play the journey (manual source),",
            "or set source: command and command: to a script that plays it (Postman/Newman, k6, pytest...).",
        ]
    for service in detection.compose:
        findings.append(f"Docker Compose service {service.service} ({service.file})" + (f", port {service.port}" if service.port else ""))
    if detection.adr_dir:
        findings.append(f"ADR folder: {detection.adr_dir}")
    config: dict[str, Any] = {
        "version": 1,
        "profile": "local",
        "project": {"name": project},
        "target": target,
        "dependencies": dependencies,
        "journeys": journeys,
        "record": record,
        "endpoints": {"min_score": None, "repeat": 3, "spec_only": False, "adr_dir": detection.adr_dir},
        "services": {"runtime": "auto", "microcks": {"mode": "auto"}, "collector": {"mode": "auto" if target["java_agent"] else "off"}, "ports": ports},
        "report": {"dir": "reports/greenapi", "lang": "fr"},
        "safety": {"allow_hosts": ["127.0.0.1", "localhost"], "allow_writes": False, "capture_bodies": False},
    }
    if not target["java_agent"]:
        comments["services"] = ["No JVM detected: no Java agent and no collector; internal calls are seen by the recorder only."]
    comments["safety"] = [
        "A journey with POST, PUT, PATCH or DELETE steps needs allow_writes: true;",
        "decide it for your API (loopback hosts and synthetic data only).",
    ]
    comments["budgets"] = [
        "Journey budgets (FR-017), for example:",
        f"budgets:",
        f"  {journeys[0]['id']}:",
        "    max_calls: 10",
        "    max_wire_kb: 100",
        "    forbid: [n_plus_one]",
    ]
    return config, comments, findings


def _dump(value: Any) -> list[str]:
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, default_flow_style=False, width=120).rstrip("\n").splitlines()


def render_config(config: Mapping[str, Any], comments: Mapping[str, Sequence[str]], findings: Sequence[str], today: date) -> str:
    lines = [
        f"# greenapi.yaml written by `greenapi init` on {today.isoformat()} from the files of this folder.",
        "# Each detected dependency is mocked by Microcks (mode: mock); mode: real is an explicit edit,",
        "# and the host of a real dependency must be listed in safety.allow_hosts (NFR-007).",
        "# Paths are relative to this file. Check it with `greenapi config validate` and `greenapi doctor`.",
        "#",
        "# Findings:",
    ]
    lines += [f"#   - {finding}" for finding in findings] or ["#   - none"]
    lines.append("")
    for key, value in config.items():
        for comment in comments.get(key, ()):
            lines.append(f"# {comment}")
        if key == "dependencies" and value:
            lines.append("dependencies:")
            for dependency in value:
                for comment in comments.get(f"dependencies.{dependency['name']}", ()):
                    lines.append(f"  # {comment}")
                block = _dump(dependency)
                lines.append("  - " + block[0])
                lines.extend("    " + line for line in block[1:])
            continue
        if key == "target":
            block = _dump({key: value})
            for line in block:
                if line.startswith("  openapi:"):
                    lines.extend(f"  # {comment}" for comment in comments.get("target.openapi", ()))
                lines.append(line)
            continue
        lines.extend(_dump({key: value}))
        if key == "safety":
            lines.append("")
            lines.extend(f"# {comment}" for comment in comments.get("budgets", ()))
    return "\n".join(lines) + "\n"


def environment_lines(config: Mapping[str, Any], agent_jar: Path | str) -> dict[str, str]:
    from greenapi.observers.target import agent_environment, target_environment

    ports = (config.get("services") or {}).get("ports") or {}
    egress = {str(dependency["name"]): f"http://127.0.0.1:{ports[dependency['name']]}"
              for dependency in config.get("dependencies") or [] if dependency.get("name") in ports}
    agent = None
    if (config.get("target") or {}).get("java_agent") and ports.get("collector"):
        agent = agent_environment(
            agent_jar=agent_jar,
            endpoint=f"http://127.0.0.1:{ports['collector']}",
            service=str((config.get("project") or {}).get("name") or "greenapi-project"),
            run_id="manual",
        )
    return target_environment(config, egress, agent)


def initialise(root: Path, output: Path, *, force: bool = False, today: date | None = None, agent_jar: Path | str | None = None) -> InitResult:
    from greenapi.config import ConfigError, load_config
    from greenapi.errors import InputError

    root = Path(root).resolve()
    if not root.is_dir():
        raise InputError(f"{root} is not a folder.", fix="Pass the project folder with --dir.")
    output = Path(output)
    output = output if output.is_absolute() else (Path.cwd() / output)
    if output.exists() and not force:
        raise InputError(f"{output} already exists.", fix="Pass --force to replace it, or edit it.")
    detection = detect(root)
    config, comments, findings = build_config(detection)
    if output.parent.resolve() != root:
        config = _rebase(config, root, output.parent.resolve(), detection.spring)
    text = render_config(config, comments, findings, today or date.today())
    partial = output.with_name(f".{output.name}.part")
    output.parent.mkdir(parents=True, exist_ok=True)
    partial.write_text(text, encoding="utf-8")
    try:
        load_config(partial, environment={})
    except ConfigError as error:  # pragma: no cover - the generator writes schema-valid files
        partial.unlink(missing_ok=True)
        raise InputError(f"The generated configuration is not valid: {error}") from error
    partial.replace(output)
    if agent_jar is None:
        from greenapi.observers.containers import ArtefactCache

        agent_jar = ArtefactCache().agent_path
    environment = environment_lines(config, agent_jar)
    return InitResult(output, text, detection, config, environment, findings)


def _rebase(config: dict[str, Any], root: Path, folder: Path, spring: SpringProject | None) -> dict[str, Any]:
    """Paths are relative to the configuration file when it is written outside the project."""

    def rebase(value: str | None) -> str | None:
        if not value or "://" in value:
            return value
        return os.path.relpath(root / value, folder).replace(os.sep, "/")

    if spring is not None and spring.jar and config["target"]["start"].get("command") == f"java -jar {spring.jar}":
        config["target"]["start"]["command"] = f"java -jar {rebase(spring.jar)}"

    config["target"]["openapi"] = rebase(config["target"]["openapi"])
    for dependency in config["dependencies"]:
        dependency["contract"] = rebase(dependency["contract"])
    for journey in config["journeys"]:
        journey["arazzo"] = rebase(journey["arazzo"])
    config["record"]["har"] = rebase(config["record"]["har"])
    config["endpoints"]["adr_dir"] = rebase(config["endpoints"]["adr_dir"])
    return config


def doctor_results(config_path: Path, **context: Any) -> list[Any]:
    from greenapi.config import load_config
    from greenapi.doctor import DEFAULT_REGISTRY, DoctorContext

    loaded = load_config(config_path, environment={})
    return DEFAULT_REGISTRY.run(DoctorContext(config=loaded.values, **context))


def iter_env_lines(environment: Mapping[str, str]) -> Iterable[tuple[str, list[str]]]:
    from greenapi.observers.target import env_lines

    yield "PowerShell", env_lines(environment, "powershell")
    yield "POSIX shells (bash, zsh)", env_lines(environment, "posix")
