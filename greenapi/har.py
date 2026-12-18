"""HAR 1.2 recordings with the ``_greenapi`` block (P04-T02, NFR-006).

Every entry keeps the structure of a call (method, URL template, status,
sizes, timings, field paths) and never a captured value: header values are
kept in clear only for a short list, secrets are masked and every other
value becomes a keyed hash, unless ``safety.capture_bodies`` is true.
"""

from __future__ import annotations

import base64
import gzip
import json
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence
from urllib.parse import parse_qsl, unquote, urlsplit

from greenapi import __version__
from greenapi.errors import InputError
from greenapi.safety import (
    CLEAR_HEADERS,
    CORRELATION_HEADERS,
    MASK,
    KeyedHasher,
    PathTemplater,
    SafetyPolicy,
    ValueDictionary,
    describe_json_fields,
    describe_value,
)

HAR_VERSION = "1.2"
HASH_PREFIX = "hmac:"
MAX_ANALYSED_BODY = 16 * 1024 * 1024


@dataclass
class Exchange:
    """One forwarded or imported call, before sanitising."""

    method: str
    url: str
    request_headers: list[tuple[str, str]] = field(default_factory=list)
    request_body: bytes = b""
    status: int = 0
    reason: str = ""
    response_headers: list[tuple[str, str]] = field(default_factory=list)
    response_body: bytes = b""
    decoded_response_body: bytes | None = None
    response_wire_size: int | None = None
    start: float = 0.0
    sent: float | None = None
    first_byte: float | None = None
    end: float = 0.0
    http_version: str = "HTTP/1.1"
    error: str | None = None
    client_aborted: bool = False
    refused: bool = False
    streamed: bool = False
    # Path of the upstream base URL (e.g. Microcks ``/rest/<api>/<version>``):
    # templates are computed on the path below it, as written in the contract.
    base_path: str = ""


def header_value(headers: Iterable[tuple[str, str]], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers:
        if key.lower() == wanted:
            return value
    return None


def decode_body(body: bytes, content_encoding: str | None) -> tuple[bytes | None, str | None]:
    """Decode gzip and deflate with zlib; Brotli and unknown codings stay unknown."""

    codings = [c.strip().lower() for c in (content_encoding or "").split(",") if c.strip()]
    data = body
    for coding in reversed(codings):
        if coding in ("identity", ""):
            continue
        try:
            if coding in ("gzip", "x-gzip"):
                data = zlib.decompress(data, 16 + zlib.MAX_WBITS)
            elif coding == "deflate":
                try:
                    data = zlib.decompress(data)
                except zlib.error:
                    data = zlib.decompress(data, -zlib.MAX_WBITS)
            else:
                return None, f"content-encoding {coding} not decoded"
        except zlib.error as error:
            return None, f"cannot decode {coding}: {error}"
    return data, None


def gzip_estimate(body: bytes) -> int:
    return len(gzip.compress(body, compresslevel=6, mtime=0))


def parse_traceparent(value: str | None) -> dict[str, str] | None:
    if not value:
        return None
    parts = value.strip().split("-")
    if len(parts) < 4 or len(parts[1]) != 32 or len(parts[2]) != 16:
        return None
    return {"trace_id": parts[1].lower(), "span_id": parts[2].lower(), "flags": parts[3]}


def parse_baggage(value: str | None) -> dict[str, str]:
    entries: dict[str, str] = {}
    for member in (value or "").split(","):
        key, sep, rest = member.partition("=")
        if sep:
            entries[key.strip()] = unquote(rest.split(";", 1)[0].strip())
    return entries


def iso_time(epoch: float) -> str:
    stamp = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="milliseconds")
    return stamp.replace("+00:00", "Z")


def _headers_size(first_line: str, headers: Sequence[tuple[str, str]]) -> int:
    return len(first_line) + 2 + sum(len(k) + 2 + len(v) + 2 for k, v in headers) + 2


def _is_json(content_type: str | None, body: bytes) -> bool:
    if content_type and "json" in content_type.lower():
        return True
    stripped = body.lstrip()[:1]
    return stripped in (b"{", b"[")


def _mask_json(document: Any, policy: SafetyPolicy, pointer: str = "") -> Any:
    if isinstance(document, dict):
        return {
            key: MASK if policy.secret_field(f"{pointer}/{key}") and not isinstance(child, (dict, list))
            else _mask_json(child, policy, f"{pointer}/{key}")
            for key, child in document.items()
        }
    if isinstance(document, list):
        return [_mask_json(child, policy, f"{pointer}/{index}") for index, child in enumerate(document)]
    return document


def _text_or_base64(body: bytes) -> dict[str, str]:
    try:
        return {"text": body.decode("utf-8")}
    except UnicodeDecodeError:
        return {"text": base64.b64encode(body).decode("ascii"), "encoding": "base64"}


def _sse_events(body: bytes) -> list[str]:
    text = body.decode("utf-8", errors="replace").replace("\r\n", "\n")
    events = []
    for block in text.split("\n\n"):
        data = [line[5:].lstrip() for line in block.split("\n") if line.startswith("data:")]
        if data:
            events.append("\n".join(data))
    return events


class EntryBuilder:
    """Turns an :class:`Exchange` into a sanitised HAR entry."""

    def __init__(
        self,
        hasher: KeyedHasher,
        policy: SafetyPolicy,
        *,
        templater: PathTemplater | None = None,
        operations: Mapping[tuple[str, str], str] | None = None,
        dictionary: ValueDictionary | None = None,
    ) -> None:
        self.hasher = hasher
        self.policy = policy
        self.templater = templater or PathTemplater()
        self.operations = dict(operations or {})
        self.dictionary = dictionary

    # -- values -----------------------------------------------------------
    def _header_entries(self, headers: Sequence[tuple[str, str]]) -> list[dict[str, str]]:
        sanitised = []
        for name, value in headers:
            lowered = name.lower()
            if self.policy.secret_header(lowered):
                shown = MASK
            elif lowered in CLEAR_HEADERS or lowered in CORRELATION_HEADERS:
                shown = value
            else:
                shown = HASH_PREFIX + self.hasher.hash(value)
            sanitised.append({"name": name, "value": shown})
        return sanitised

    def _named_values(self, pairs: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
        described = []
        for name, value in pairs:
            masked = self.policy.secret_field("/" + name)
            described.append(
                {"name": name, **describe_value(value, self.hasher, masked=masked, dictionary=self.dictionary)}
            )
        return described

    def _body_fields(self, content_type: str | None, body: bytes | None) -> tuple[list[dict[str, Any]], Any]:
        if not body or len(body) > MAX_ANALYSED_BODY:
            return [], None
        lowered = (content_type or "").lower()
        if "x-www-form-urlencoded" in lowered:
            pairs = parse_qsl(body.decode("utf-8", errors="replace"), keep_blank_values=True)
            fields = [
                {"path": "/" + name, **describe_value(
                    value, self.hasher, masked=self.policy.secret_field("/" + name), dictionary=self.dictionary
                )}
                for name, value in pairs
            ]
            return fields, None
        if "event-stream" in lowered:
            return [], None
        if _is_json(content_type, body):
            try:
                document = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return [], None
            return describe_json_fields(document, self.hasher, self.policy, self.dictionary), document
        return [], None

    # -- entry ------------------------------------------------------------
    def build(
        self,
        exchange: Exchange,
        *,
        route: str,
        direction: str,
        service: str,
        mode: str,
        session: str | None = None,
        journey: str | None = None,
        seq: int = 0,
    ) -> dict[str, Any]:
        capture = self.policy.capture_bodies
        parts = urlsplit(exchange.url)
        base = (exchange.base_path or "").rstrip("/")
        path = parts.path or "/"
        if base and (path == base or path.startswith(base + "/")):
            path = path[len(base):] or "/"
        else:
            base = ""
        template, path_values = self.templater.template(path)
        path_params = self._named_values((name, unquote(value)) for name, value in path_values)
        query_pairs = parse_qsl(parts.query, keep_blank_values=True)
        query_fields = self._named_values(query_pairs)
        operation = self.operations.get((exchange.method.upper(), template))

        request_type = header_value(exchange.request_headers, "content-type")
        response_type = header_value(exchange.response_headers, "content-type")
        content_encoding = header_value(exchange.response_headers, "content-encoding")

        request_fields, request_document = self._body_fields(request_type, exchange.request_body)
        if exchange.decoded_response_body is not None:
            decoded, decode_problem = exchange.decoded_response_body, None
        else:
            decoded, decode_problem = decode_body(exchange.response_body, content_encoding)
        wire = exchange.response_wire_size if exchange.response_wire_size is not None else len(exchange.response_body)
        response_fields, response_document = self._body_fields(response_type, decoded)
        identity = not content_encoding or content_encoding.strip().lower() == "identity"
        estimate = gzip_estimate(decoded) if identity and decoded else None

        stream_events = None
        if response_type and "event-stream" in response_type.lower() and decoded is not None:
            events = _sse_events(decoded)
            stream_events = len(events)
            seen: set[str] = set()
            for data in events:
                try:
                    document = json.loads(data)
                except json.JSONDecodeError:
                    continue
                for described in describe_json_fields(document, self.hasher, self.policy, self.dictionary):
                    if described["path"] not in seen:
                        seen.add(described["path"])
                        response_fields.append(described)

        trace = parse_traceparent(header_value(exchange.request_headers, "traceparent"))
        baggage = parse_baggage(header_value(exchange.request_headers, "baggage"))
        entry_journey = (
            header_value(exchange.request_headers, "x-greenapi-journey")
            or baggage.get("greenapi.journey")
            or (journey if direction == "ingress" else None)
        )
        etag = header_value(exchange.response_headers, "etag")
        if_none_match = header_value(exchange.request_headers, "if-none-match")

        start_ms = exchange.start * 1000.0
        end_ms = max(exchange.end, exchange.start) * 1000.0
        sent_ms = (exchange.sent or exchange.start) * 1000.0
        first_ms = (exchange.first_byte or exchange.end or exchange.start) * 1000.0
        origin = f"{parts.scheme}://{parts.netloc}"
        url = exchange.url if capture else origin + base + template

        request: dict[str, Any] = {
            "method": exchange.method.upper(),
            "url": url,
            "httpVersion": exchange.http_version,
            "cookies": [],
            "headers": self._header_entries(exchange.request_headers),
            "queryString": [
                {"name": name, "value": value} for name, value in query_pairs
            ] if capture else [
                {"name": item["name"], "value": MASK if item.get("masked") else HASH_PREFIX + item["hash"]}
                for item in query_fields
            ],
            "headersSize": _headers_size(f"{exchange.method} {parts.path} {exchange.http_version}", exchange.request_headers),
            "bodySize": len(exchange.request_body),
        }
        if exchange.request_body:
            post: dict[str, Any] = {"mimeType": request_type or ""}
            if capture:
                body = exchange.request_body
                if request_document is not None:
                    body = json.dumps(_mask_json(request_document, self.policy), ensure_ascii=False).encode("utf-8")
                post.update(_text_or_base64(body))
            else:
                post.update({"text": "", "_omitted": True})
            request["postData"] = post

        content: dict[str, Any] = {
            "size": len(decoded) if decoded is not None else -1,
            "mimeType": response_type or "",
        }
        if decoded is not None and wire:
            content["compression"] = len(decoded) - wire
        if capture and decoded is not None:
            body = decoded
            if response_document is not None:
                body = json.dumps(_mask_json(response_document, self.policy), ensure_ascii=False).encode("utf-8")
            content.update(_text_or_base64(body))
        response = {
            "status": exchange.status,
            "statusText": exchange.reason,
            "httpVersion": exchange.http_version,
            "cookies": [],
            "headers": self._header_entries(exchange.response_headers),
            "content": content,
            "redirectURL": "",
            "headersSize": _headers_size(f"{exchange.http_version} {exchange.status} {exchange.reason}", exchange.response_headers)
            if exchange.status else -1,
            "bodySize": wire,
        }
        greenapi = {
            "seq": seq,
            "session": session,
            "route": route,
            "direction": direction,
            "service": service,
            "mode": mode,
            "journey": entry_journey,
            "step": header_value(exchange.request_headers, "x-greenapi-step") or baggage.get("greenapi.step"),
            "run": header_value(exchange.request_headers, "x-greenapi-run") or baggage.get("greenapi.run"),
            "traceparent": header_value(exchange.request_headers, "traceparent"),
            "trace_id": trace["trace_id"] if trace else None,
            "parent_span_id": trace["span_id"] if trace else None,
            "operation": operation,
            "path_template": template,
            "base_path": base or None,
            "path_params": path_params,
            "query_fields": query_fields,
            "request_fields": request_fields,
            "response_fields": response_fields,
            "request_wire_bytes": len(exchange.request_body),
            "request_headers_bytes": request["headersSize"],
            "wire_bytes": wire,
            "response_headers_bytes": response["headersSize"],
            "decoded_bytes": len(decoded) if decoded is not None else None,
            "decode_problem": decode_problem,
            "gzip_estimate_bytes": estimate,
            "content_encoding": content_encoding,
            "content_type": response_type,
            "request_content_type": request_type,
            "accept_encoding": header_value(exchange.request_headers, "accept-encoding"),
            "cache_control": header_value(exchange.response_headers, "cache-control"),
            "etag": self.hasher.hash(etag) if etag else None,
            "if_none_match": self.hasher.hash(if_none_match) if if_none_match else None,
            "start_ms": round(start_ms, 3),
            "end_ms": round(end_ms, 3),
            "duration_ms": round(end_ms - start_ms, 3),
            "ttfb_ms": round(first_ms - start_ms, 3),
            "streamed": exchange.streamed,
            "stream_events": stream_events,
            "client_aborted": exchange.client_aborted,
            "refused": exchange.refused,
            "error": exchange.error,
            "body_captured": capture,
        }
        return {
            "startedDateTime": iso_time(exchange.start),
            "time": round(end_ms - start_ms, 3),
            "request": request,
            "response": response,
            "cache": {},
            "timings": {
                "blocked": -1,
                "dns": -1,
                "connect": -1,
                "ssl": -1,
                "send": round(max(sent_ms - start_ms, 0.0), 3),
                "wait": round(max(first_ms - sent_ms, 0.0), 3),
                "receive": round(max(end_ms - first_ms, 0.0), 3),
            },
            "_greenapi": greenapi,
        }


def har_document(entries: Sequence[Mapping[str, Any]], **meta: Any) -> dict[str, Any]:
    return {
        "log": {
            "version": HAR_VERSION,
            "creator": {"name": "greenapi", "version": __version__},
            "pages": [],
            "entries": list(entries),
            "_greenapi": {"format": "greenapi.har/v1", **meta},
        }
    }


def write_har(path: Path | str, entries: Sequence[Mapping[str, Any]], **meta: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(har_document(entries, **meta), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def load_har(path: Path | str) -> dict[str, Any]:
    source = Path(path)
    try:
        document = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise InputError(f"{source} is not a readable HAR file: {error}") from error
    if not isinstance(document, dict) or not isinstance(document.get("log"), dict):
        raise InputError(f"{source} is not a HAR file: missing the 'log' object.")
    if not isinstance(document["log"].get("entries"), list):
        raise InputError(f"{source} is not a HAR file: missing 'log.entries'.")
    return document


def iter_entries(document: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    for entry in document.get("log", {}).get("entries", []):
        if isinstance(entry, dict):
            yield entry


def parse_started(value: str) -> float:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError as error:
        raise InputError(f"Invalid HAR startedDateTime {value!r}") from error
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.timestamp()


def exchange_from_har(entry: Mapping[str, Any]) -> Exchange:
    """A raw (browser or tool) HAR entry as an :class:`Exchange` to sanitise."""

    request = entry.get("request") or {}
    response = entry.get("response") or {}
    content = response.get("content") or {}
    start = parse_started(str(entry.get("startedDateTime") or "1970-01-01T00:00:00Z"))
    total = float(entry.get("time") or 0) / 1000.0
    timings = entry.get("timings") or {}
    wait = max(float(timings.get("wait") or 0), 0.0) / 1000.0
    send = max(float(timings.get("send") or 0), 0.0) / 1000.0
    text = content.get("text")
    decoded: bytes | None
    if isinstance(text, str):
        decoded = base64.b64decode(text) if content.get("encoding") == "base64" else text.encode("utf-8")
    else:
        decoded = None
    body_size = response.get("bodySize")
    if isinstance(body_size, int) and body_size >= 0:
        wire = body_size
    elif decoded is not None:
        wire = len(decoded)
    else:
        size = content.get("size")
        wire = size if isinstance(size, int) and size >= 0 else 0
    post = request.get("postData") or {}
    post_text = post.get("text") if isinstance(post.get("text"), str) else ""
    request_headers = [(str(h.get("name")), str(h.get("value"))) for h in request.get("headers") or []]
    if post.get("mimeType") and header_value(request_headers, "content-type") is None:
        request_headers.append(("Content-Type", str(post["mimeType"])))
    response_headers = [(str(h.get("name")), str(h.get("value"))) for h in response.get("headers") or []]
    if content.get("mimeType") and header_value(response_headers, "content-type") is None:
        response_headers.append(("Content-Type", str(content["mimeType"])))
    return Exchange(
        method=str(request.get("method") or "GET").upper(),
        url=str(request.get("url") or ""),
        request_headers=request_headers,
        request_body=post_text.encode("utf-8"),
        status=int(response.get("status") or 0),
        reason=str(response.get("statusText") or ""),
        response_headers=response_headers,
        decoded_response_body=decoded if decoded is not None else b"" if content.get("size") == 0 else None,
        response_wire_size=wire,
        start=start,
        sent=start + send,
        first_byte=start + send + wait,
        end=start + total,
        http_version=str(request.get("httpVersion") or "HTTP/1.1"),
    )
