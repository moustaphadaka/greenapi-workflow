"""Safety rules shared by every call greenapi makes or forwards.

* NFR-007 (safe outgoing calls): hosts must be allow-listed and writes need
  ``safety.allow_writes``, except towards the run-scoped Microcks.
* NFR-006 (data protection): secret headers are masked, other header values
  are hashed except a short clear list, and body, query and path values are
  kept as field paths plus keyed hashes (HMAC with a per-run key that is kept
  in memory and never written).
* NFR-008 (local-only exposure): binding anything but loopback warns.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit

from greenapi.errors import InputError

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CLEAR_HEADERS = frozenset(
    {"content-type", "content-length", "content-encoding", "cache-control", "accept-encoding"}
)
MASKED_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie", "set-cookie"})
CORRELATION_HEADERS = frozenset({"traceparent", "x-greenapi-journey", "x-greenapi-step", "x-greenapi-run"})
MASK = "[MASKED]"
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class SafetyError(InputError):
    """Raised when a call would break the safety rules (exit 5)."""


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def host_allowed(url_or_host: str, allow_hosts: Iterable[str]) -> bool:
    host = host_of(url_or_host) if "://" in url_or_host else url_or_host.lower()
    if not host:
        return False
    for entry in allow_hosts:
        pattern = str(entry).strip().lower()
        if not pattern:
            continue
        if pattern.startswith("*.") and host.endswith(pattern[1:]):
            return True
        if host == pattern:
            return True
    return False


def is_write(method: str) -> bool:
    return method.upper() not in SAFE_METHODS


@dataclass(frozen=True)
class SafetyPolicy:
    allow_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    allow_writes: bool = False
    capture_bodies: bool = False
    bind: str = "127.0.0.1"
    secret_headers: frozenset[str] = frozenset()
    secret_fields: frozenset[str] = frozenset()
    trusted_hosts: tuple[str, ...] = ()

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "SafetyPolicy":
        safety = config.get("safety", {})
        return cls(
            allow_hosts=tuple(safety.get("allow_hosts", ())),
            allow_writes=bool(safety.get("allow_writes", False)),
            capture_bodies=bool(safety.get("capture_bodies", False)),
            bind=str(safety.get("bind", "127.0.0.1")),
            secret_headers=frozenset(h.lower() for h in safety.get("secret_headers", ())),
            secret_fields=frozenset(f.lower() for f in safety.get("secret_fields", ())),
        )

    def with_trusted(self, *urls: str) -> "SafetyPolicy":
        hosts = tuple(sorted({*self.trusted_hosts, *(url for url in urls if url)}))
        return SafetyPolicy(
            self.allow_hosts, self.allow_writes, self.capture_bodies, self.bind,
            self.secret_headers, self.secret_fields, hosts,
        )

    def is_trusted(self, url: str) -> bool:
        """Run-scoped Microcks base URLs: created by the tool, always allowed."""

        return any(url.startswith(prefix) for prefix in self.trusted_hosts)

    def check_url(self, url: str, method: str = "GET", *, purpose: str) -> None:
        if self.is_trusted(url):
            return
        if not host_allowed(url, self.allow_hosts):
            raise SafetyError(
                f"Refused {purpose}: host {host_of(url) or url!r} is not in safety.allow_hosts "
                f"({', '.join(self.allow_hosts) or 'empty'}). Add it explicitly if it is safe."
            )
        if is_write(method) and not self.allow_writes:
            raise SafetyError(
                f"Refused {purpose}: {method.upper()} {url} is a write and safety.allow_writes is false."
            )

    def secret_header(self, name: str) -> bool:
        lowered = name.lower()
        return lowered in MASKED_HEADERS or lowered in self.secret_headers

    def secret_field(self, pointer: str) -> bool:
        last = pointer.rsplit("/", 1)[-1].lower()
        return last in self.secret_fields or pointer.lower() in self.secret_fields


def warn_if_exposed(bind: str, what: str) -> None:
    if bind not in LOOPBACK:
        print(
            f"WARNING: {what} binds {bind}, which exposes it beyond this machine (NFR-008).",
            file=sys.stderr,
        )


def canonical(value: Any) -> str:
    """One text form per value, so ``"123"`` and ``123`` hash the same."""

    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def value_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (list, dict)):
        return "object"
    return "string"


class KeyedHasher:
    """HMAC-SHA256 with a per-run key held in memory only."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key if key is not None else os.urandom(32)

    def hash(self, value: Any) -> str:
        digest = hmac.new(self._key, canonical(value).encode("utf-8"), hashlib.sha256)
        return digest.hexdigest()[:24]

    def describe(self, value: Any) -> dict[str, Any]:
        return {"hash": self.hash(value), "size": len(canonical(value)), "type": value_type(value)}


def json_pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def flatten_json(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
    """Leaf values of a JSON document with their JSON pointers."""

    leaves: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        if not value:
            return leaves
        for key, child in value.items():
            leaves.extend(flatten_json(child, f"{prefix}/{json_pointer_escape(str(key))}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            leaves.extend(flatten_json(child, f"{prefix}/{index}"))
    else:
        leaves.append((prefix or "/", value))
    return leaves


_INDEX_RE = re.compile(r"/\d+(?=/|$)")


def normalise_pointer(pointer: str) -> str:
    """``/lines/3/price`` becomes ``/lines/*/price`` for field counting."""

    return _INDEX_RE.sub("/*", pointer)


class ValueDictionary:
    """Known synthetic values (contract examples, journey inputs) by hash.

    A recorded hash equal to the hash of a known synthetic value *is* that
    value, so generated workflows and plans can show it without ever storing
    a captured value.
    """

    def __init__(self, hasher: KeyedHasher) -> None:
        self._hasher = hasher
        self._by_hash: dict[str, tuple[Any, str]] = {}

    def __len__(self) -> int:
        return len(self._by_hash)

    def add(self, value: Any, origin: str) -> None:
        if isinstance(value, (dict, list)):
            for pointer, leaf in flatten_json(value):
                self.add(leaf, f"{origin}{pointer}")
            return
        if value is None or value == "":
            return
        self._by_hash.setdefault(self._hasher.hash(value), (value, origin))

    def resolve(self, digest: str) -> tuple[Any, str] | None:
        return self._by_hash.get(digest)


def describe_value(
    value: Any,
    hasher: KeyedHasher,
    *,
    masked: bool = False,
    dictionary: ValueDictionary | None = None,
) -> dict[str, Any]:
    if masked:
        return {"type": value_type(value), "masked": True}
    described = hasher.describe(value)
    if dictionary is not None:
        known = dictionary.resolve(described["hash"])
        if known is not None:
            described["synthetic"] = known[0]
            described["origin"] = known[1]
    return described


def describe_json_fields(
    document: Any,
    hasher: KeyedHasher,
    policy: SafetyPolicy | None = None,
    dictionary: ValueDictionary | None = None,
) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for pointer, leaf in flatten_json(document):
        masked = policy is not None and policy.secret_field(pointer)
        fields.append({"path": pointer, **describe_value(leaf, hasher, masked=masked, dictionary=dictionary)})
    return fields


_ID_SEGMENT = re.compile(
    r"^(?:\d+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|"
    r"(?=[^/]*\d)[A-Za-z0-9_.~-]{3,})$"
)


@dataclass
class PathTemplater:
    """Turns concrete paths into templates (``/tarifs/P-1`` -> ``/tarifs/{productId}``)."""

    templates: Sequence[str] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        compiled = []
        for template in self.templates:
            names = re.findall(r"\{([^}/]+)\}", template)
            pattern = "^" + re.sub(r"\\\{[^}/]+\\\}", "([^/]+)", re.escape(template)) + "$"
            literal_segments = len([s for s in template.split("/") if s and "{" not in s])
            compiled.append((literal_segments, template, re.compile(pattern), names))
        # Prefer the most specific template: more literal segments first.
        self._compiled = sorted(compiled, key=lambda item: (-item[0], item[1]))

    def template(self, path: str) -> tuple[str, list[tuple[str, str]]]:
        clean = path.split("?", 1)[0] or "/"
        for _, template, pattern, names in self._compiled:
            match = pattern.match(clean)
            if match:
                return template, list(zip(names, match.groups()))
        segments = clean.split("/")
        params: list[tuple[str, str]] = []
        for index, segment in enumerate(segments):
            if segment and _ID_SEGMENT.match(segment) and not re.match(r"^v\d+$", segment):
                name = "id" if not params else f"id{len(params) + 1}"
                params.append((name, segment))
                segments[index] = "{" + name + "}"
        return "/".join(segments) or "/", params


def openapi_path_templates(document: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(document, Mapping):
        return []
    return [path for path in (document.get("paths") or {}) if isinstance(path, str)]
