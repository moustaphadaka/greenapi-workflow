"""OpenTelemetry trace import (P04-T04).

Reads OTLP JSON written by the Collector ``file`` exporter (JSON Lines of
``TracesData``, unordered) or a single OTLP JSON document, and builds span
trees with HTTP server, HTTP client and database spans. Stable and legacy
attribute names are both accepted. URLs are reduced to templates and SQL to
a normalised query identity with literals removed (NFR-006).
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping
from urllib.parse import urlsplit

from greenapi.errors import InputError
from greenapi.safety import KeyedHasher, PathTemplater

KINDS = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}
METHOD_KEYS = ("http.request.method", "http.method")
STATUS_KEYS = ("http.response.status_code", "http.status_code")
URL_KEYS = ("url.full", "http.url")
TARGET_KEYS = ("url.path", "http.target")
REQUEST_SIZE_KEYS = ("http.request.body.size", "http.request_content_length")
RESPONSE_SIZE_KEYS = ("http.response.body.size", "http.response_content_length")
DB_SYSTEM_KEYS = ("db.system.name", "db.system")
DB_QUERY_KEYS = ("db.query.text", "db.statement")
DB_OPERATION_KEYS = ("db.operation.name", "db.operation")
DB_NAMESPACE_KEYS = ("db.namespace", "db.name")
PEER_HOST_KEYS = ("server.address", "net.peer.name")
PEER_PORT_KEYS = ("server.port", "net.peer.port")


def _value(node: Any) -> Any:
    if not isinstance(node, Mapping):
        return node
    if "stringValue" in node:
        return node["stringValue"]
    if "intValue" in node:
        try:
            return int(node["intValue"])
        except (TypeError, ValueError):
            return node["intValue"]
    if "doubleValue" in node:
        return float(node["doubleValue"])
    if "boolValue" in node:
        return bool(node["boolValue"])
    if "arrayValue" in node:
        return [_value(item) for item in (node["arrayValue"] or {}).get("values", [])]
    if "kvlistValue" in node:
        return {item.get("key"): _value(item.get("value")) for item in (node["kvlistValue"] or {}).get("values", [])}
    if "bytesValue" in node:
        return node["bytesValue"]
    return None


def _attributes(items: Iterable[Mapping[str, Any]] | None) -> dict[str, Any]:
    return {str(item.get("key")): _value(item.get("value")) for item in items or [] if isinstance(item, Mapping)}


def _first(attributes: Mapping[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in attributes and attributes[key] not in (None, ""):
            return attributes[key]
    return None


def _header(attributes: Mapping[str, Any], direction: str, name: str) -> str | None:
    value = attributes.get(f"http.{direction}.header.{name}")
    if isinstance(value, list):
        return str(value[0]) if value else None
    return str(value) if value is not None else None


def _hex_id(value: Any) -> str:
    text = str(value or "")
    if text and not re.fullmatch(r"[0-9a-fA-F]+", text):
        try:
            return base64.b64decode(text).hex()
        except (ValueError, TypeError):
            return text
    return text.lower()


def _kind(value: Any) -> str:
    if isinstance(value, int):
        return KINDS.get(value, "unspecified")
    text = str(value or "").lower().replace("span_kind_", "")
    if text.isdigit():
        return KINDS.get(int(text), "unspecified")
    return text or "unspecified"


_SQL_STRING = re.compile(r"'(?:[^']|'')*'")
_SQL_NUMBER = re.compile(r"(?<![\w$])-?\d+(?:\.\d+)?(?![\w$])")
_SQL_IN_LIST = re.compile(r"\(\s*\?(?:\s*,\s*\?)*\s*\)")
_SQL_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_SQL_SPACES = re.compile(r"\s+")


def normalise_sql(statement: str) -> str:
    """Query identity: comments, literals and value lists replaced by ``?``."""

    text = _SQL_COMMENT.sub(" ", statement)
    text = _SQL_STRING.sub("?", text)
    text = _SQL_NUMBER.sub("?", text)
    text = _SQL_IN_LIST.sub("(?)", text)
    return _SQL_SPACES.sub(" ", text).strip()


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str
    start_ns: int
    end_ns: int
    service: str | None
    status: str | None
    category: str
    method: str | None = None
    status_code: int | None = None
    route: str | None = None
    url_template: str | None = None
    peer: str | None = None
    request_body_bytes: int | None = None
    response_body_bytes: int | None = None
    content_encoding: str | None = None
    etag: str | None = None
    db_system: str | None = None
    db_operation: str | None = None
    db_namespace: str | None = None
    query_identity: str | None = None
    journey: str | None = None
    step: str | None = None
    run: str | None = None
    children: list["Span"] = field(default_factory=list)
    parent: "Span | None" = field(default=None, repr=False)

    @property
    def duration_ms(self) -> float:
        return max(self.end_ns - self.start_ns, 0) / 1e6

    def exclusive_ms(self) -> float:
        """Own time: duration minus the union of child intervals (no double counting)."""

        intervals = sorted(
            (max(child.start_ns, self.start_ns), min(child.end_ns, self.end_ns))
            for child in self.children
            if child.end_ns > self.start_ns and child.start_ns < self.end_ns
        )
        covered, current_start, current_end = 0, None, None
        for start, end in intervals:
            if current_end is None or start > current_end:
                if current_end is not None:
                    covered += current_end - current_start
                current_start, current_end = start, end
            else:
                current_end = max(current_end, end)
        if current_end is not None:
            covered += current_end - current_start
        return max(self.end_ns - self.start_ns - covered, 0) / 1e6

    def walk(self) -> Iterator["Span"]:
        yield self
        for child in sorted(self.children, key=lambda span: (span.start_ns, span.span_id)):
            yield from child.walk()

    def to_json(self) -> dict[str, Any]:
        data = {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "kind": self.kind,
            "category": self.category,
            "service": self.service,
            "start_ns": self.start_ns,
            "end_ns": self.end_ns,
            "duration_ms": round(self.duration_ms, 3),
            "exclusive_ms": round(self.exclusive_ms(), 3),
            "status": self.status,
            "method": self.method,
            "status_code": self.status_code,
            "route": self.route,
            "url_template": self.url_template,
            "peer": self.peer,
            "request_body_bytes": self.request_body_bytes,
            "response_body_bytes": self.response_body_bytes,
            "content_encoding": self.content_encoding,
            "etag": self.etag,
            "db_system": self.db_system,
            "db_operation": self.db_operation,
            "db_namespace": self.db_namespace,
            "query_identity": self.query_identity,
            "journey": self.journey,
            "step": self.step,
            "run": self.run,
            "children": [child.span_id for child in sorted(self.children, key=lambda s: (s.start_ns, s.span_id))],
        }
        return {key: value for key, value in data.items() if value is not None}


@dataclass
class TraceSet:
    spans: dict[str, Span]
    roots: list[Span]
    files: list[str]
    problems: list[str]
    attribute_names: dict[str, list[str]]

    @property
    def orphan_roots(self) -> list[Span]:
        """Roots whose parent is absent from the files (attached later to runner steps)."""

        return [span for span in self.roots if span.parent_span_id]

    def by_trace(self) -> dict[str, list[Span]]:
        grouped: dict[str, list[Span]] = {}
        for span in self.spans.values():
            grouped.setdefault(span.trace_id, []).append(span)
        for spans in grouped.values():
            spans.sort(key=lambda span: (span.start_ns, span.span_id))
        return grouped

    def database_spans(self) -> list[Span]:
        return [span for span in self.spans.values() if span.category == "db"]

    def to_json(self) -> dict[str, Any]:
        return {
            "format": "greenapi.spans/v1",
            "files": self.files,
            "problems": self.problems,
            "attribute_names": self.attribute_names,
            "roots": [root.span_id for root in sorted(self.roots, key=lambda s: (s.start_ns, s.span_id))],
            "spans": [span.to_json() for span in sorted(self.spans.values(), key=lambda s: (s.start_ns, s.span_id))],
        }


def iter_traces_data(path: Path) -> Iterator[Mapping[str, Any]]:
    """``TracesData`` objects from a JSON Lines file or a single JSON document."""

    text = path.read_text(encoding="utf-8-sig")
    stripped = text.strip()
    if not stripped:
        return
    try:
        document = json.loads(stripped)
    except json.JSONDecodeError:
        document = None
    if isinstance(document, Mapping):
        yield document
        return
    if isinstance(document, list):
        yield from (item for item in document if isinstance(item, Mapping))
        return
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            raise InputError(f"{path}:{number} is not OTLP JSON: {error}") from error
        if isinstance(item, Mapping):
            yield item


class TraceImporter:
    def __init__(
        self,
        *,
        hasher: KeyedHasher | None = None,
        templaters: Mapping[str, PathTemplater] | None = None,
    ) -> None:
        self.hasher = hasher
        self.templaters = dict(templaters or {})
        self.default_templater = PathTemplater()

    def _template_url(self, url: str) -> tuple[str, str | None]:
        parts = urlsplit(url)
        netloc = parts.netloc.rsplit("@", 1)[-1]
        templater = self.templaters.get(netloc, self.default_templater)
        template, _ = templater.template(parts.path or "/")
        return (f"{parts.scheme}://{netloc}{template}" if parts.scheme else template), netloc or None

    def _span(self, raw: Mapping[str, Any], service: str | None, names: dict[str, set[str]]) -> Span:
        attributes = _attributes(raw.get("attributes"))
        for key in attributes:
            if key.startswith(("http.", "db.", "url.", "server.", "net.")) and ".header." not in key:
                names.setdefault("http" if not key.startswith("db.") else "db", set()).add(key)
        kind = _kind(raw.get("kind"))
        method = _first(attributes, METHOD_KEYS)
        db_system = _first(attributes, DB_SYSTEM_KEYS)
        query = _first(attributes, DB_QUERY_KEYS)
        if db_system or query:
            category = "db"
        elif method and kind == "server":
            category = "http_server"
        elif method and kind == "client":
            category = "http_client"
        else:
            category = kind
        status = raw.get("status") or {}
        span = Span(
            trace_id=_hex_id(raw.get("traceId")),
            span_id=_hex_id(raw.get("spanId")),
            parent_span_id=_hex_id(raw.get("parentSpanId")) or None,
            name=str(raw.get("name") or ""),
            kind=kind,
            start_ns=int(raw.get("startTimeUnixNano") or 0),
            end_ns=int(raw.get("endTimeUnixNano") or 0),
            service=service,
            status=str(status.get("code")) if status.get("code") not in (None, 0, "0") else None,
            category=category,
        )
        if method:
            span.method = str(method).upper()
            code = _first(attributes, STATUS_KEYS)
            span.status_code = int(code) if isinstance(code, (int, float)) or str(code).isdigit() else None
            span.route = attributes.get("http.route")
            url = _first(attributes, URL_KEYS)
            if url:
                span.url_template, span.peer = self._template_url(str(url))
            elif span.route is None:
                target = _first(attributes, TARGET_KEYS)
                if target:
                    span.url_template = self.default_templater.template(str(target).split("?", 1)[0])[0]
            if span.peer is None:
                host, port = _first(attributes, PEER_HOST_KEYS), _first(attributes, PEER_PORT_KEYS)
                if host:
                    span.peer = f"{host}:{port}" if port else str(host)
            direction_in, direction_out = ("request", "response")
            span.request_body_bytes = _size(_first(attributes, REQUEST_SIZE_KEYS))
            span.response_body_bytes = _size(_first(attributes, RESPONSE_SIZE_KEYS))
            if span.response_body_bytes is None:
                span.response_body_bytes = _size(_header(attributes, direction_out, "content-length"))
            if span.request_body_bytes is None:
                span.request_body_bytes = _size(_header(attributes, direction_in, "content-length"))
            span.content_encoding = _header(attributes, direction_out, "content-encoding")
            etag = _header(attributes, direction_out, "etag")
            if etag and self.hasher is not None:
                span.etag = self.hasher.hash(etag)
            span.journey = _header(attributes, direction_in, "x-greenapi-journey")
            span.step = _header(attributes, direction_in, "x-greenapi-step")
            span.run = _header(attributes, direction_in, "x-greenapi-run")
        if category == "db":
            span.db_system = str(db_system) if db_system else None
            span.db_operation = _first(attributes, DB_OPERATION_KEYS)
            span.db_namespace = _first(attributes, DB_NAMESPACE_KEYS)
            if query:
                span.query_identity = normalise_sql(str(query))
            elif span.db_operation:
                span.query_identity = str(span.db_operation)
        return span

    def load(self, paths: Iterable[Path | str]) -> TraceSet:
        spans: dict[str, Span] = {}
        problems: list[str] = []
        files: list[str] = []
        names: dict[str, set[str]] = {}
        for path in sorted(Path(p) for p in paths):
            if not path.is_file():
                problems.append(f"{path.name}: not found")
                continue
            files.append(path.name)
            try:
                for data in iter_traces_data(path):
                    for resource_spans in data.get("resourceSpans") or []:
                        resource = _attributes((resource_spans.get("resource") or {}).get("attributes"))
                        service = resource.get("service.name")
                        for scope_spans in resource_spans.get("scopeSpans") or resource_spans.get("instrumentationLibrarySpans") or []:
                            for raw in scope_spans.get("spans") or []:
                                span = self._span(raw, service, names)
                                if not span.span_id:
                                    problems.append(f"{path.name}: span without id skipped")
                                    continue
                                spans.setdefault(span.span_id, span)
            except (InputError, UnicodeDecodeError) as error:
                problems.append(str(error))
        roots: list[Span] = []
        for span in spans.values():
            parent = spans.get(span.parent_span_id) if span.parent_span_id else None
            if parent is not None and parent is not span:
                span.parent = parent
                parent.children.append(span)
            else:
                roots.append(span)
        return TraceSet(spans, roots, files, problems, {key: sorted(value) for key, value in names.items()})


def _size(value: Any) -> int | None:
    if value is None:
        return None
    try:
        size = int(value)
    except (TypeError, ValueError):
        return None
    return size if size >= 0 else None


def trace_files(directory: Path | str) -> list[Path]:
    folder = Path(directory)
    if not folder.is_dir():
        return []
    return sorted(
        path for path in folder.iterdir()
        if path.is_file() and (path.suffix in (".json", ".jsonl") or ".jsonl" in path.name)
    )
