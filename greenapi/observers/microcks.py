"""Microcks adapter and recorded mocks (P04-T03).

* Contracts are bundled into one file (external ``$ref`` inlined, since a
  direct upload does not resolve them) and uploaded as main artefacts; HAR or
  APIExamples files are secondary artefacts.
* A run-scoped instance (``services.microcks.mode: auto``) is trusted and
  emptied with its container. A named instance (``mode: url``) is protected:
  imports need ``allow_import_on_named``; a service with the same name and
  version is reused only when its content hash matches, otherwise the import
  is refused; every import is removed at the end and a removal failure is
  reported as residue; the invocation cross-check is marked unreliable.
* Invocation counts are read as a delta per recording session, after the
  flush delay, so the endpoints stage never counts.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote, urlsplit

import yaml

from greenapi.errors import EnvironmentProblem, InputError
from greenapi.har import iter_entries, load_har, write_har
from greenapi.openapi import info, load_document
from greenapi.safety import LOOPBACK

HASH_LABEL = "greenapi-content-hash"


# -- bundling -----------------------------------------------------------------
def _resolve_pointer(document: Any, fragment: str) -> Any:
    node = document
    for token in fragment.lstrip("/").split("/") if fragment.strip("/") else []:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            node = node[int(token)]
        else:
            node = node[token]
    return node


def bundle_openapi(path: Path | str) -> dict[str, Any]:
    """Inline every external ``$ref`` (``other.yaml#/x`` or ``other.yaml``)."""

    root_path = Path(path).resolve()
    cache: dict[Path, Any] = {}

    def load(file: Path) -> Any:
        if file not in cache:
            cache[file] = load_document(file)
        return cache[file]

    def inline(node: Any, base: Path, document: Any, depth: int) -> Any:
        if depth > 64:
            raise InputError(f"$ref nesting too deep while bundling {root_path.name}")
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str):
                target_file, _, fragment = reference.partition("#")
                if target_file:
                    if "://" in target_file:
                        raise InputError(f"Remote $ref {reference!r} in {base.name} is not fetched (NFR-007); bundle it locally.")
                    file = (base.parent / target_file).resolve()
                    external = load(file)
                    try:
                        target = _resolve_pointer(external, fragment)
                    except (KeyError, IndexError, ValueError) as error:
                        raise InputError(f"Unresolvable $ref {reference!r} in {base.name}") from error
                    return inline(target, file, external, depth + 1)
                if base != root_path:
                    try:
                        target = _resolve_pointer(document, fragment)
                    except (KeyError, IndexError, ValueError) as error:
                        raise InputError(f"Unresolvable $ref {reference!r} in {base.name}") from error
                    return inline(target, base, document, depth + 1)
            return {key: inline(value, base, document, depth) for key, value in node.items()}
        if isinstance(node, list):
            return [inline(item, base, document, depth) for item in node]
        return node

    root = load(root_path)
    return inline(root, root_path, root, 0)


def content_hash(document: Mapping[str, Any]) -> str:
    stripped = json.loads(json.dumps(document))
    block = (stripped.get("info") or {}).get("x-microcks")
    if isinstance(block, dict):
        labels = block.get("labels")
        if isinstance(labels, dict):
            labels.pop(HASH_LABEL, None)
            if not labels:
                block.pop("labels")
        if not block:
            stripped["info"].pop("x-microcks")
    canonical = json.dumps(stripped, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def label_contract(document: Mapping[str, Any], digest: str) -> dict[str, Any]:
    labelled = json.loads(json.dumps(document))
    block = labelled.setdefault("info", {}).setdefault("x-microcks", {})
    block.setdefault("labels", {})[HASH_LABEL] = digest[:63]
    return labelled


# -- HTTP client --------------------------------------------------------------
class MicrocksClient:
    def __init__(self, base_url: str, *, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        host = (urlsplit(self.base_url).hostname or "").lower()
        handlers = [urllib.request.ProxyHandler({})] if host in LOOPBACK else []
        self._opener = urllib.request.build_opener(*handlers)

    def _request(self, method: str, path: str, body: bytes | None = None, headers: Mapping[str, str] | None = None) -> tuple[int, bytes]:
        request = urllib.request.Request(self.base_url + path, data=body, method=method, headers=dict(headers or {}))
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()
        except (OSError, urllib.error.URLError) as error:
            raise EnvironmentProblem(f"Microcks at {self.base_url} is unreachable: {error}") from error

    def _json(self, method: str, path: str) -> Any:
        status, body = self._request(method, path, headers={"Accept": "application/json"})
        if status >= 400:
            raise EnvironmentProblem(f"Microcks {method} {path} answered {status}: {body[:200]!r}")
        return json.loads(body.decode("utf-8") or "null")

    def healthy(self) -> bool:
        try:
            status, _ = self._request("GET", "/api/health")
        except EnvironmentProblem:
            return False
        return status < 400

    def version(self) -> str | None:
        """Best effort: the version Microcks reports, or None."""

        try:
            data = self._json("GET", "/api/version/info")
        except (EnvironmentProblem, ValueError):
            return None
        value = data.get("versionId") if isinstance(data, dict) else None
        return str(value) if value else None

    def upload(self, content: bytes, filename: str, *, main: bool) -> str:
        boundary = "greenapi-" + uuid.uuid4().hex
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
        status, reply = self._request(
            "POST",
            f"/api/artifact/upload?mainArtifact={'true' if main else 'false'}",
            body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        if status >= 400:
            raise InputError(f"Microcks refused {filename} ({status}): {reply.decode('utf-8', 'replace')[:300]}")
        return reply.decode("utf-8", "replace").strip()

    def services(self) -> list[dict[str, Any]]:
        services = self._json("GET", "/api/services?page=0&size=1000")
        return services if isinstance(services, list) else []

    def find_service(self, name: str, version: str) -> dict[str, Any] | None:
        for service in self.services():
            if service.get("name") == name and str(service.get("version")) == version:
                return service
        return None

    def resources(self, service_id: str) -> list[dict[str, Any]]:
        resources = self._json("GET", f"/api/resources/service/{quote(service_id, safe='')}")
        return resources if isinstance(resources, list) else []

    def delete_service(self, service_id: str) -> bool:
        try:
            status, _ = self._request("DELETE", f"/api/services/{quote(service_id, safe='')}")
        except EnvironmentProblem:
            return False
        return status < 400

    def invocations(self, name: str, version: str) -> int:
        status, body = self._request(
            "GET", f"/api/metrics/invocations/{quote(name, safe='')}/{quote(version, safe='')}",
            headers={"Accept": "application/json"},
        )
        if status == 404 or not body.strip():
            return 0
        if status >= 400:
            raise EnvironmentProblem(f"Microcks invocation metrics answered {status} for {name}:{version}")
        data = json.loads(body.decode("utf-8"))
        return int((data or {}).get("dailyCount") or 0)

    def mock_base(self, name: str, version: str) -> str:
        return f"{self.base_url}/rest/{quote(name, safe='')}/{quote(version, safe='')}"


# -- adapter -------------------------------------------------------------------
@dataclass
class ImportRecord:
    dependency: str
    service: str
    version: str
    artifact: str
    main: bool
    reused: bool
    content_hash: str | None
    service_id: str | None = None
    removed: bool | None = None


@dataclass
class MicrocksAdapter:
    client: MicrocksClient
    named: bool = False
    allow_import_on_named: bool = False
    flush_delay_s: float = 3.0
    work_dir: Path | None = None
    sleep: Callable[[float], None] = time.sleep
    imports: list[ImportRecord] = field(default_factory=list)
    services: dict[str, tuple[str, str]] = field(default_factory=dict)

    @property
    def cross_check(self) -> str:
        return "unreliable" if self.named else "reliable"

    def import_contract(self, dependency: str, contract: Path | str) -> ImportRecord:
        document = bundle_openapi(contract)
        name, version = info(document)
        digest = content_hash(document)
        existing = self.client.find_service(name, version)
        if existing is not None:
            if self._same_content(existing, digest):
                record = ImportRecord(dependency, name, version, Path(contract).name, True, True, digest, existing.get("id"))
                self.imports.append(record)
                self.services[dependency] = (name, version)
                return record
            if self.named:
                raise InputError(
                    f"Microcks already has {name}:{version} with other content; greenapi never overwrites it.",
                    fix="Change the contract's info.version, or use a run-scoped Microcks (services.microcks.mode: auto).",
                )
        if self.named and not self.allow_import_on_named:
            raise InputError(
                f"Importing {name}:{version} into the named Microcks {self.client.base_url} is not allowed.",
                fix="Set services.microcks.allow_import_on_named: true, or use services.microcks.mode: auto.",
            )
        labelled = label_contract(document, digest)
        payload = yaml.safe_dump(labelled, sort_keys=False, allow_unicode=True).encode("utf-8")
        if self.work_dir is not None:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            (self.work_dir / f"{dependency}.bundled.yaml").write_bytes(payload)
        self.client.upload(payload, f"{dependency}.yaml", main=True)
        service = self.client.find_service(name, version)
        record = ImportRecord(dependency, name, version, Path(contract).name, True, False, digest,
                              service.get("id") if service else None)
        self.imports.append(record)
        self.services[dependency] = (name, version)
        return record

    def import_secondary(self, dependency: str, artifact: Path | str) -> ImportRecord:
        if dependency not in self.services:
            raise InputError(f"Import the contract of {dependency} before its examples.")
        if self.named and not self.allow_import_on_named:
            raise InputError(
                f"Importing examples into the named Microcks {self.client.base_url} is not allowed.",
                fix="Set services.microcks.allow_import_on_named: true.",
            )
        name, version = self.services[dependency]
        source = Path(artifact)
        self.client.upload(source.read_bytes(), source.name, main=False)
        record = ImportRecord(dependency, name, version, source.name, False, False, None)
        self.imports.append(record)
        return record

    def _same_content(self, service: Mapping[str, Any], digest: str) -> bool:
        labels = (service.get("metadata") or {}).get("labels") or {}
        if labels.get(HASH_LABEL):
            return labels[HASH_LABEL] == digest[:63]
        try:
            resources = self.client.resources(str(service.get("id")))
        except EnvironmentProblem:
            return False
        for resource in resources:
            content = resource.get("content")
            if not isinstance(content, str):
                continue
            try:
                parsed = yaml.safe_load(content)
            except yaml.YAMLError:
                continue
            if isinstance(parsed, dict) and content_hash(parsed) == digest:
                return True
        return False

    def mock_url(self, dependency: str) -> str:
        name, version = self.services[dependency]
        return self.client.mock_base(name, version)

    def snapshot(self) -> dict[str, int]:
        return {f"{name}:{version}": self.client.invocations(name, version) for name, version in sorted(set(self.services.values()))}

    def session_delta(self, before: Mapping[str, int]) -> dict[str, int]:
        """Invocations since ``before``, read after the flush delay."""

        if self.flush_delay_s > 0:
            self.sleep(self.flush_delay_s)
        after = self.snapshot()
        return {key: after.get(key, 0) - before.get(key, 0) for key in after}

    def check_mocks(self, probes: Mapping[str, str]) -> list[str]:
        """``probes``: dependency -> path of a GET operation with an example."""

        problems = []
        known = {(s.get("name"), str(s.get("version"))) for s in self.client.services()}
        for dependency, (name, version) in sorted(self.services.items()):
            if (name, version) not in known:
                problems.append(f"{dependency}: {name}:{version} is not in Microcks")
                continue
            path = probes.get(dependency)
            if not path:
                continue
            try:
                status, _ = self.client._request("GET", urlsplit(self.mock_url(dependency)).path + path)
            except EnvironmentProblem as error:
                problems.append(f"{dependency}: {error}")
                continue
            if status >= 400:
                problems.append(f"{dependency}: GET {path} answered {status} from Microcks")
        return problems

    def cleanup(self) -> list[str]:
        """Remove what this run imported into a named instance; return the residue."""

        residue = []
        if not self.named:
            return residue
        for record in self.imports:
            if record.reused or not record.main:
                continue
            service_id = record.service_id
            if service_id is None:
                found = self.client.find_service(record.service, record.version)
                service_id = found.get("id") if found else None
            record.removed = bool(service_id) and self.client.delete_service(str(service_id))
            if not record.removed:
                residue.append(f"{record.service}:{record.version}")
        return residue

    def report(self) -> dict[str, Any]:
        return {
            "base_url": self.client.base_url,
            "instance": "named" if self.named else "run-scoped",
            "cross_check": self.cross_check,
            "imports": [asdict(record) for record in self.imports],
        }


# -- recorded mocks ----------------------------------------------------------
def split_har_for_microcks(
    har_path: Path | str,
    out_dir: Path | str,
    services: Mapping[str, tuple[str, str]],
    prefixes: Mapping[str, str] | None = None,
) -> dict[str, Path]:
    """One HAR per dependency with the ``microcksId`` (and ``apiPrefix``) comment.

    Only recordings made with body capture on can become mocks: the others
    hold no response body.
    """

    document = load_har(har_path)
    meta = document["log"].get("_greenapi") or {}
    if not meta.get("capture_bodies"):
        raise InputError(
            f"{Path(har_path).name} was recorded without body capture; it cannot become a Microcks mock.",
            fix="Record synthetic or non-production traffic with safety.capture_bodies: true, or rely on OpenAPI examples.",
        )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in iter_entries(document):
        greenapi = entry.get("_greenapi") or {}
        if greenapi.get("direction") != "egress" or greenapi.get("service") not in services:
            continue
        if greenapi.get("refused") or greenapi.get("error"):
            continue
        grouped.setdefault(greenapi["service"], []).append(entry)
    written: dict[str, Path] = {}
    for dependency, entries in sorted(grouped.items()):
        name, version = services[dependency]
        comment = f"microcksId: {name}:{version}"
        prefix = (prefixes or {}).get(dependency)
        if prefix and prefix.strip("/"):
            comment += f"\napiPrefix: /{prefix.strip('/')}"
        target = write_har(Path(out_dir) / f"{dependency}.har", entries, session=f"mocks-{dependency}")
        data = json.loads(target.read_text(encoding="utf-8"))
        data["log"]["comment"] = comment
        target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written[dependency] = target
    return written


def operation_probe_paths(document: Mapping[str, Any]) -> list[str]:
    """Concrete GET paths built from parameter examples, for mock checks."""

    from greenapi.openapi import operations

    paths = []
    for operation in operations(document):
        if operation.method != "GET":
            continue
        path = operation.path
        complete = True
        for parameter in operation.parameters:
            if parameter.get("in") != "path":
                continue
            example = parameter.get("example")
            if example is None and isinstance(parameter.get("examples"), Mapping) and parameter["examples"]:
                first = next(iter(parameter["examples"].values()))
                example = first.get("value") if isinstance(first, Mapping) else None
            if example is None:
                complete = False
                break
            path = path.replace("{" + str(parameter.get("name")) + "}", quote(str(example), safe=""))
        if complete:
            paths.append(path)
    return paths


def iter_imports(records: Iterable[ImportRecord]) -> list[dict[str, Any]]:
    return [asdict(record) for record in records]
