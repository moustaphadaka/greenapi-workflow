"""Flow signal detectors (P06-T02) and their recommendations (P07-T01).

Detectors are ``signal_detector`` plugins. Each returns raw findings; the
framework adds the id, the official anchors (or the extension label), the ADR
template and the assessability notes. Findings never carry captured values:
evidence holds counts, operations, field paths and parameter names; batch ids
are listed only when every id is a known synthetic value (journey inputs or
contract examples).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from greenapi.analysis.anchors import (
    ADR_TEMPLATES,
    FIELDS_USED_DEFINITION,
    NO_TEMPLATE_REASONS,
    SIGNAL_KINDS,
    adr_template_for,
    anchors_for,
)
from greenapi.analysis.assembly import AssembledJourney, CallNode, RunRecord

CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}
SAFE_METHODS = {"GET", "HEAD"}
DEFAULT_THRESHOLDS: dict[str, dict[str, Any]] = {
    "n_plus_one": {"min_calls": 3},
    "sql_n_plus_one": {"min_calls": 3},
    "duplicate_call": {"min_calls": 2},
    "over_fetching": {"min_fields": 4, "max_used_ratio": 0.5, "min_unused_bytes": 64},
    "uncached_exchange": {"min_repeats": 1},
    "polling": {"min_calls": 3, "min_interval_ms": 100},
    "parallelisable_sequential": {"min_calls": 2, "min_saving_ms": 5},
    "uncompressed_exchange": {"min_bytes": 1024, "min_saving_ratio": 0.2},
}


def confidence_at_least(confidence: str, minimum: str) -> bool:
    return CONFIDENCE_ORDER.get(confidence, 0) >= CONFIDENCE_ORDER.get(minimum, 2)


@dataclass
class DetectionInput:
    """What a detector sees for one journey."""

    journey: AssembledJourney
    thresholds: Mapping[str, Mapping[str, Any]]
    contracts: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def runs(self) -> list[RunRecord]:
        return self.journey.completed_runs or self.journey.runs

    def threshold(self, kind: str, name: str) -> Any:
        return {**DEFAULT_THRESHOLDS.get(kind, {}), **dict(self.thresholds.get(kind) or {})}.get(name)


def _savings(calls: float = 0, bytes_: float = 0, ms: float = 0) -> dict[str, float]:
    return {"calls": round(calls, 3), "bytes": round(max(bytes_, 0), 3), "ms": round(max(ms, 0), 3)}


def _finding(kind, confidence, evidence, savings, action, parameters, priority, summary, assessable=True):
    return {
        "kind": kind,
        "confidence": confidence,
        "assessable": assessable,
        "evidence": evidence,
        "savings": savings,
        "recommendation": {"action": action, "parameters": parameters, "priority": priority, "summary": summary},
    }


def _group(calls: Iterable[CallNode], key: Callable[[CallNode], Any]) -> dict[Any, list[CallNode]]:
    groups: dict[Any, list[CallNode]] = {}
    for call in calls:
        groups.setdefault(key(call), []).append(call)
    return groups


def _by_attempt(run: RunRecord) -> dict[tuple[str, Any], list[CallNode]]:
    grouped: dict[tuple[str, Any], list[CallNode]] = {}
    for call in run.calls:
        grouped.setdefault((call.step or "", call.attempt), []).append(call)
    for calls in grouped.values():
        calls.sort(key=lambda call: (call.start_ms, call.seq))
    return grouped


def _mean(values: Sequence[float]) -> float:
    return statistics.fmean(values) if values else 0.0


def _first_by_key(runs: Sequence[RunRecord], extract: Callable[[RunRecord], dict[Any, Any]]) -> tuple[dict[Any, Any], dict[Any, int]]:
    """Representative occurrence of each pattern (first run showing it) and in how many runs it appears."""

    first: dict[Any, Any] = {}
    counts: dict[Any, int] = {}
    for run in runs:
        for key, value in extract(run).items():
            counts[key] = counts.get(key, 0) + 1
            first.setdefault(key, (run, value))
    return first, counts


def _varying_names(calls: Sequence[CallNode]) -> list[str]:
    names: dict[str, set[str]] = {}
    for call in calls:
        for name, digest in call.param_hashes:
            names.setdefault(name, set()).add(digest)
    return sorted(name for name, digests in names.items() if len(digests) > 1)


def _synthetic_values(calls: Sequence[CallNode], name: str) -> list[Any] | None:
    values = []
    for call in calls:
        item = next((item for item in call.request_items if item.get("name") == name), None)
        if item is None or "synthetic" not in item:
            return None
        values.append(item["synthetic"])
    return values


def _batch_operation(contract: Mapping[str, Any] | None, call: CallNode) -> str | None:
    if not contract:
        return None
    base = (call.path_template or "").rsplit("/", 1)[0] or "/"
    for path, item in (contract.get("paths") or {}).items():
        if not isinstance(item, Mapping):
            continue
        for method, operation in item.items():
            if method.lower() not in {"get", "post"} or not isinstance(operation, Mapping):
                continue
            text = f"{path} {operation.get('operationId', '')}".lower()
            if "batch" in text and path.startswith(base):
                return f"{method.upper()} {path}"
    return None


def _field_names(pointers: Sequence[str]) -> list[str]:
    names = []
    for pointer in pointers:
        parts = [part.replace("~1", "/").replace("~0", "~") for part in pointer.strip("/").split("/") if part and part != "*"]
        name = ".".join(parts)
        if name and name not in names:
            names.append(name)
    return names


# -- detectors ---------------------------------------------------------------------------
class NPlusOneDetector:
    name = "n_plus_one"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        minimum = int(data.threshold(self.name, "min_calls"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found = {}
            for (step, _attempt), calls in _by_attempt(run).items():
                http = [call for call in calls if call.kind == "http"]
                for operation, group in _group(http, lambda call: (call.service, call.operation)).items():
                    distinct = {tuple(call.param_hashes) for call in group}
                    if len(distinct) >= minimum and _varying_names(group):
                        found.setdefault((step, *operation), group)
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            step, service, operation = key
            distinct = {tuple(call.param_hashes) for call in group}
            unique_calls = []
            seen = set()
            for call in group:
                marker = tuple(call.param_hashes)
                if marker not in seen:
                    seen.add(marker)
                    unique_calls.append(call)
            varying = _varying_names(group)
            latencies = [call.latency_ms for call in unique_calls]
            parameters: dict[str, Any] = {
                "service": service,
                "operation": operation,
                "operation_id": group[0].operation_id,
                "batch_operation": _batch_operation(data.contracts.get(service), group[0])
                or f"POST {(group[0].path_template or '').rsplit('/', 1)[0]}/batch",
                "parameter": varying[0] if varying else None,
                "count": len(distinct),
            }
            ids = _synthetic_values(unique_calls, varying[0]) if varying else None
            if ids is not None:
                parameters["ids"] = ids
            else:
                parameters["ids_withheld"] = "captured values are never reported; the ids are the varying parameter of each call"
            findings.append(
                _finding(
                    self.name,
                    "high",
                    {
                        "step": step,
                        "service": service,
                        "operation": operation,
                        "calls": len(group),
                        "distinct_ids": len(distinct),
                        "varying_parameters": varying,
                        "runs_observed": counts[key],
                        "runs": len(data.runs()),
                        "sequential": all(a.end_ms <= b.start_ms + 1 for a, b in zip(unique_calls, unique_calls[1:])),
                    },
                    _savings(
                        calls=len(distinct) - 1,
                        bytes_=(len(distinct) - 1) * _mean([call.header_bytes for call in unique_calls]),
                        ms=sum(latencies) - max(latencies),
                    ),
                    "batch",
                    parameters,
                    "high" if len(distinct) >= 5 else "medium",
                    f"Replace the {len(distinct)} calls to {operation} on {service} with one batch call.",
                )
            )
        return findings


class SqlNPlusOneDetector:
    name = "sql_n_plus_one"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        if not data.journey.has_database_spans:
            return []
        minimum = int(data.threshold(self.name, "min_calls"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found = {}
            for (step, _attempt), calls in _by_attempt(run).items():
                database = [call for call in calls if call.kind == "db" and call.query_identity]
                for identity, group in _group(database, lambda call: call.query_identity).items():
                    if len(group) >= minimum:
                        found.setdefault((step, group[0].service, group[0].operation, identity), group)
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            step, system, operation, _identity = key
            latencies = [call.latency_ms for call in group]
            findings.append(
                _finding(
                    self.name,
                    "high",
                    {"step": step, "database": system, "operation": operation, "queries": len(group), "runs_observed": counts[key]},
                    _savings(calls=len(group) - 1, ms=sum(latencies) - max(latencies)),
                    "batch_query",
                    {"database": system, "operation": operation, "count": len(group), "rule": "Creedengo GCI72"},
                    "high" if len(group) >= 5 else "medium",
                    f"Load the {len(group)} rows of {operation} with one query (Creedengo GCI72).",
                )
            )
        return findings


def _is_polling(group: Sequence[CallNode], min_interval_ms: float) -> bool:
    changes = len({call.response_signature for call in group}) > 1
    gaps = [b.start_ms - a.end_ms for a, b in zip(group, group[1:])]
    return changes or (bool(gaps) and _mean(gaps) >= min_interval_ms)


class DuplicateCallDetector:
    name = "duplicate_call"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        minimum = int(data.threshold(self.name, "min_calls"))
        polling_calls = int(data.threshold("polling", "min_calls"))
        interval = float(data.threshold("polling", "min_interval_ms"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found = {}
            http = sorted((call for call in run.calls if call.kind == "http" and call.method in SAFE_METHODS), key=lambda c: (c.start_ms, c.seq))
            for signature, group in _group(http, lambda call: call.signature).items():
                if len(group) < minimum:
                    continue
                if len(group) >= polling_calls and _is_polling(group, interval):
                    continue
                if len({call.response_signature for call in group}) > 1:
                    continue
                found.setdefault((group[0].service, group[0].operation, signature), group)
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            service, operation, _signature = key
            extra = group[1:]
            findings.append(
                _finding(
                    self.name,
                    "high",
                    {
                        "service": service,
                        "operation": operation,
                        "occurrences": len(group),
                        "steps": sorted({call.step or "" for call in group}),
                        "identical_responses": True,
                        "runs_observed": counts[key],
                    },
                    _savings(
                        calls=len(extra),
                        bytes_=sum(call.wire_bytes for call in extra),
                        ms=sum(call.latency_ms for call in extra),
                    ),
                    "cache",
                    {"service": service, "operation": operation, "occurrences": len(group), "scope": "journey"},
                    "high" if len(group) >= 3 else "medium",
                    f"Reuse the first response of {operation} on {service} instead of calling it {len(group)} times.",
                )
            )
        return findings


class OverFetchingDetector:
    name = "over_fetching"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        min_fields = int(data.threshold(self.name, "min_fields"))
        max_ratio = float(data.threshold(self.name, "max_used_ratio"))
        min_unused = int(data.threshold(self.name, "min_unused_bytes"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found: dict[Any, list[CallNode]] = {}
            for call in run.calls:
                if call.kind != "http" or call.fields_total < min_fields:
                    continue
                ratio = len(call.fields_used) / call.fields_total
                if ratio <= max_ratio and call.unused_field_bytes >= min_unused:
                    found.setdefault((call.service, call.operation), []).append(call)
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            service, operation = key
            used = sorted({pointer for call in group for pointer in call.fields_used})
            total = max(call.fields_total for call in group)
            unused_decoded = sum(call.unused_field_bytes for call in group)
            decoded = sum(max(call.decoded_bytes - call.request_bytes, 1) for call in group)
            wire = sum(call.body_wire_bytes for call in group)
            ratio = (wire / decoded) if decoded and wire else 1.0
            findings.append(
                _finding(
                    self.name,
                    "medium",
                    {
                        "service": service,
                        "operation": operation,
                        "calls": len(group),
                        "fields_total": total,
                        "fields_used": used,
                        "fields_used_definition": FIELDS_USED_DEFINITION,
                        "runs_observed": counts[key],
                    },
                    _savings(bytes_=unused_decoded * min(ratio, 1.0)),
                    "fields",
                    {
                        "service": service,
                        "operation": operation,
                        "parameter": "fields",
                        "fields": _field_names(used),
                        "fields_total": total,
                    },
                    "high" if unused_decoded >= 10_000 else "medium",
                    f"Ask {service} for the {len(used)} used fields of {operation} only (fields parameter).",
                )
            )
        return findings


class UncachedExchangeDetector:
    name = "uncached_exchange"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        runs = data.runs()
        calls = sorted(
            (call for run in runs for call in run.calls if call.kind == "http" and call.method in SAFE_METHODS),
            key=lambda call: (call.start_ms, call.seq),
        )
        findings = []
        for signature, group in sorted(_group(calls, lambda call: call.signature).items(), key=lambda item: (item[1][0].service, item[1][0].operation, item[0])):
            if len(group) < 2:
                continue
            wasted: list[CallNode] = []
            validator = any(call.etag or (call.cache_control and "max-age" in call.cache_control.lower()) for call in group)
            for previous, current in zip(group, group[1:]):
                if current.run == previous.run:
                    continue  # repetitions inside one run are duplicate calls
                if current.response_signature != previous.response_signature:
                    continue
                if previous.etag and current.if_none_match == previous.etag:
                    continue
                wasted.append(current)
            if len(wasted) < int(data.threshold(self.name, "min_repeats")):
                continue
            first = group[0]
            if validator:
                side, confidence = "client", "high"
                action, summary = "conditional_get", f"Send If-None-Match with the stored ETag when {first.operation} on {first.service} is fetched again."
                parameters = {"service": first.service, "operation": first.operation, "header": "If-None-Match", "validator": "ETag"}
            elif first.mode == "mock":
                continue  # server-side evidence on a mock is not assessable
            else:
                side, confidence = "server", "medium"
                action, summary = "add_validators", f"Have {first.service} send ETag and Cache-Control for {first.operation}."
                parameters = {"service": first.service, "operation": first.operation, "headers": ["ETag", "Cache-Control"]}
            findings.append(
                _finding(
                    self.name,
                    confidence,
                    {
                        "service": first.service,
                        "operation": first.operation,
                        "side": side,
                        "fetches": len(group),
                        "refetched_unchanged": len(wasted),
                        "etag": bool(first.etag),
                        "cache_control": first.cache_control,
                        "if_none_match_sent": any(call.if_none_match for call in group),
                        "runs": len(runs),
                    },
                    _savings(bytes_=sum(call.body_wire_bytes for call in wasted) / max(len(runs), 1)),
                    action,
                    parameters,
                    "medium",
                    summary,
                )
            )
        return findings


class PollingDetector:
    name = "polling"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        minimum = int(data.threshold(self.name, "min_calls"))
        interval = float(data.threshold(self.name, "min_interval_ms"))
        findings = []

        def external(run: RunRecord) -> dict[Any, Any]:
            found = {}
            for step in run.steps.values():
                retried = [attempt for attempt in step.attempts if attempt.get("action") == "retry" or attempt.get("repeat_index") is not None]
                if len(step.attempts) >= minimum and retried:
                    found[(step.step_id, step.operation)] = step
            return found

        first, counts = _first_by_key(data.runs(), external)
        for key in sorted(first):
            _run, step = first[key]
            attempts = step.attempts
            gaps = [b["start_ms"] - a["end_ms"] for a, b in zip(attempts, attempts[1:])]
            per_call = step.wire_bytes / max(len(attempts), 1)
            latencies = [attempt["end_ms"] - attempt["start_ms"] for attempt in attempts]
            findings.append(
                _finding(
                    self.name,
                    "high",
                    {
                        "side": "client",
                        "step": key[0],
                        "operation": key[1],
                        "polls": len(attempts),
                        "interval_ms": round(_mean(gaps), 1) if gaps else 0,
                        "runs_observed": counts[key],
                    },
                    _savings(calls=len(attempts) - 1, bytes_=per_call * (len(attempts) - 1), ms=sum(latencies) - max(latencies)),
                    "events",
                    {"operation": key[1], "polls": len(attempts), "interval_ms": round(_mean(gaps), 1) if gaps else 0, "mechanism": "text/event-stream (SSE) or webhook"},
                    "high" if len(attempts) >= 5 else "medium",
                    f"Replace the {len(attempts)} polls of {key[1]} with an event stream or a webhook.",
                )
            )

        def internal(run: RunRecord) -> dict[Any, Any]:
            found = {}
            for (step, _attempt), calls in _by_attempt(run).items():
                http = [call for call in calls if call.kind == "http"]
                for signature, group in _group(http, lambda call: call.signature).items():
                    if len(group) >= minimum and _is_polling(group, interval):
                        found.setdefault((step, group[0].service, group[0].operation), group)
            return found

        first, counts = _first_by_key(data.runs(), internal)
        for key in sorted(first):
            _run, group = first[key]
            step, service, operation = key
            gaps = [b.start_ms - a.end_ms for a, b in zip(group, group[1:])]
            changed = len({call.response_signature for call in group}) > 1
            latencies = [call.latency_ms for call in group]
            findings.append(
                _finding(
                    self.name,
                    "high" if changed else "medium",
                    {
                        "side": "orchestrator",
                        "step": step,
                        "service": service,
                        "operation": operation,
                        "polls": len(group),
                        "interval_ms": round(_mean(gaps), 1) if gaps else 0,
                        "state_change_observed": changed,
                        "runs_observed": counts[key],
                    },
                    _savings(
                        calls=len(group) - 1,
                        bytes_=sum(call.wire_bytes for call in group[1:]),
                        ms=sum(latencies) - max(latencies),
                    ),
                    "events",
                    {"service": service, "operation": operation, "polls": len(group), "interval_ms": round(_mean(gaps), 1) if gaps else 0, "mechanism": "text/event-stream (SSE) or webhook"},
                    "high" if len(group) >= 5 else "medium",
                    f"Subscribe to {service} events instead of polling {operation} {len(group)} times.",
                )
            )
        return findings


class ParallelisableSequentialDetector:
    name = "parallelisable_sequential"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        minimum = int(data.threshold(self.name, "min_calls"))
        min_saving = float(data.threshold(self.name, "min_saving_ms"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found = {}
            for (step, _attempt), calls in _by_attempt(run).items():
                http = [call for call in calls if call.kind == "http"]
                # One representative call per operation: repeated operations belong to other signals.
                chosen: list[CallNode] = []
                for operation, group in _group(http, lambda call: (call.service, call.operation)).items():
                    if len(group) == 1:
                        chosen.append(group[0])
                chosen.sort(key=lambda call: (call.start_ms, call.seq))
                independent: list[CallNode] = []
                for call in chosen:
                    if any(_depends(call, earlier) for earlier in independent):
                        continue
                    if independent and call.start_ms < independent[-1].end_ms:
                        continue  # already concurrent
                    independent.append(call)
                if len(independent) >= minimum:
                    latencies = [call.latency_ms for call in independent]
                    if sum(latencies) - max(latencies) >= min_saving:
                        found[(step, tuple(call.operation for call in independent))] = independent
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            latencies = [call.latency_ms for call in group]
            operations = [f"{call.service} {call.operation}" for call in group]
            findings.append(
                _finding(
                    self.name,
                    "medium",
                    {"step": key[0], "calls": operations, "independence": "no value of one response reaches the others' requests", "runs_observed": counts[key]},
                    _savings(ms=sum(latencies) - max(latencies)),
                    "parallelise",
                    {"calls": operations, "count": len(group)},
                    "low",
                    f"Run the {len(group)} independent calls of step {key[0]} in parallel (latency only).",
                )
            )
        return findings


def _depends(call: CallNode, earlier: CallNode) -> bool:
    produced = {item.get("hash") for item in earlier.response_fields if item.get("hash")}
    return any(digest in produced for _name, digest in call.request_hashes)


class UncompressedExchangeDetector:
    name = "uncompressed_exchange"

    def detect(self, data: DetectionInput) -> list[dict[str, Any]]:
        min_bytes = int(data.threshold(self.name, "min_bytes"))
        min_ratio = float(data.threshold(self.name, "min_saving_ratio"))

        def compressible(call: CallNode) -> bool:
            if call.kind != "http" or call.gzip_estimate_bytes is None:
                return False
            body = call.body_wire_bytes
            if body < min_bytes:
                return False
            return (body - call.gzip_estimate_bytes) / body >= min_ratio

        def asks(call: CallNode) -> bool:
            value = (call.accept_encoding or "").lower()
            return any(token in value for token in ("gzip", "br", "deflate", "zstd"))

        def extract(run: RunRecord) -> dict[Any, Any]:
            found: dict[Any, list[CallNode]] = {}
            for call in run.calls:
                if not compressible(call):
                    continue
                side = "server" if asks(call) else "client"
                if side == "server" and call.mode == "mock":
                    continue  # server-side evidence on a mock is not assessable
                found.setdefault((call.service, call.operation, side), []).append(call)
            return found

        first, counts = _first_by_key(data.runs(), extract)
        findings = []
        for key in sorted(first):
            _run, group = first[key]
            service, operation, side = key
            body = sum(call.body_wire_bytes for call in group)
            estimate = sum(call.gzip_estimate_bytes or 0 for call in group)
            saving = body - estimate
            if side == "client":
                action, parameters = "compression", {"service": service, "operation": operation, "header": "Accept-Encoding: gzip"}
                summary = f"Send Accept-Encoding: gzip on the calls to {operation} on {service}."
            else:
                action, parameters = "server_compression", {"service": service, "operation": operation, "content_encoding": "gzip"}
                summary = f"Enable response compression on {service} for {operation}."
            findings.append(
                _finding(
                    self.name,
                    "high",
                    {
                        "service": service,
                        "operation": operation,
                        "side": side,
                        "calls": len(group),
                        "identity_bytes": body,
                        "gzip_estimate_bytes": estimate,
                        "estimate": "local gzip level 6",
                        "runs_observed": counts[key],
                    },
                    _savings(bytes_=saving),
                    action,
                    {**parameters, "estimated_ratio": round(estimate / body, 3) if body else None},
                    "high" if saving >= 10_000 else "medium",
                    summary,
                )
            )
        return findings


BUILT_IN_DETECTORS = (
    NPlusOneDetector(),
    SqlNPlusOneDetector(),
    DuplicateCallDetector(),
    OverFetchingDetector(),
    UncachedExchangeDetector(),
    PollingDetector(),
    ParallelisableSequentialDetector(),
    UncompressedExchangeDetector(),
)


def register_detectors(registry: Any) -> None:
    for detector in BUILT_IN_DETECTORS:
        registry.register("signal_detector", detector.name, detector)


def assessability(journey: AssembledJourney, modes: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """Which kinds could be assessed for this journey, with the reason when not."""

    result = {kind: {"assessable": True, "reason": None} for kind in SIGNAL_KINDS}
    if not journey.has_database_spans:
        result["sql_n_plus_one"] = {
            "assessable": False,
            "reason": "No database spans were observed: SQL N+1 is not assessable here. Creedengo GCI72 "
            "(Avoid SQL request in loop) checks it statically in code.",
        }
    mocked = sorted(name for name, mode in modes.items() if mode == "mock")
    if mocked:
        note = (
            "Client-side evidence is assessed; server-side evidence is not assessable on mocked "
            f"dependencies ({', '.join(mocked)}), since Microcks answers from examples."
        )
        result["uncached_exchange"] = {"assessable": True, "reason": note}
        result["uncompressed_exchange"] = {"assessable": True, "reason": note}
    if not journey.has_traces:
        result["parallelisable_sequential"]["reason"] = "Inferred from recorder timing and value lineage only."
    return result


def normalise_finding(raw: Mapping[str, Any], index: int) -> dict[str, Any]:
    kind = str(raw["kind"])
    anchors, extension = anchors_for(kind)
    recommendation = dict(raw.get("recommendation") or {})
    template = adr_template_for(kind) if kind in ADR_TEMPLATES else recommendation.get("adr_template")
    signal = {
        "id": f"{kind}-{index}",
        "kind": kind,
        "confidence": raw.get("confidence", "medium"),
        "assessable": bool(raw.get("assessable", True)),
        "anchors": anchors,
        "extension": extension,
        "evidence": dict(raw.get("evidence") or {}),
        "savings": {key: (raw.get("savings") or {}).get(key, 0) for key in ("calls", "bytes", "ms")},
        "recommendation": {
            "action": recommendation.get("action", "review"),
            "parameters": dict(recommendation.get("parameters") or {}),
            "priority": recommendation.get("priority", "medium"),
            "adr_template": template,
        },
    }
    if recommendation.get("summary"):
        signal["recommendation"]["summary"] = recommendation["summary"]
    if template is None:
        signal["recommendation"]["adr_reason"] = NO_TEMPLATE_REASONS.get(
            kind, "No ADR template is mapped to this signal kind."
        )
    if kind == "parallelisable_sequential":
        signal["evidence"]["note"] = "Latency only: no call or byte saving."
    return signal


def detect_signals(
    journey: AssembledJourney,
    *,
    detectors: Sequence[Any] = BUILT_IN_DETECTORS,
    thresholds: Mapping[str, Mapping[str, Any]] | None = None,
    contracts: Mapping[str, Mapping[str, Any]] | None = None,
    disabled: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Run every detector on one assembled journey and return report signals."""

    if journey.status != "completed" and not journey.completed_runs:
        return []
    data = DetectionInput(journey, thresholds or {}, contracts or {})
    disabled = set(disabled)
    signals: list[dict[str, Any]] = []
    counters: dict[str, int] = {}
    for detector in detectors:
        if detector.name in disabled:
            continue
        findings = detector.detect(data) if isinstance(detector, tuple(type(d) for d in BUILT_IN_DETECTORS)) else detector.detect(
            {"id": journey.id, "assembled": journey, "input": data}
        )
        for raw in findings or ():
            kind = str(raw.get("kind", detector.name))
            counters[kind] = counters.get(kind, 0) + 1
            signals.append(normalise_finding({**raw, "kind": kind}, counters[kind]))
    return signals
