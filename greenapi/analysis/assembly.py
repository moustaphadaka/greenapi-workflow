"""Assemble replayed journeys into call trees and metrics (P06-T01).

Inputs, all free of captured values: the runner's workflow runs (attempts with
trace and span ids), the recorder's HAR entries of the replay session (ingress
and egress, payload shape as keyed hashes) and, when available, the imported
OpenTelemetry spans.

Correlation order, recorded per call: the runner's ``traceparent`` (trace id,
then span ancestry or the step window inside that trace), then the recorder
headers (``x-greenapi-*`` or baggage propagated by the target), then step time
windows. Span data (structure, timing, database calls) and recorder data
(payload shape, wire bytes) of the same call merge into one node.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from greenapi.analysis.footprint import Components
from greenapi.safety import normalise_pointer

TIME_TOLERANCE_MS = 5.0


def _g(entry: Mapping[str, Any]) -> Mapping[str, Any]:
    return entry.get("_greenapi") or {}


def exchange_bytes(meta: Mapping[str, Any]) -> int:
    """Bytes on the wire for one exchange: both header blocks and both bodies."""

    return int(
        max(meta.get("request_headers_bytes") or 0, 0)
        + max(meta.get("request_wire_bytes") or 0, 0)
        + max(meta.get("response_headers_bytes") or 0, 0)
        + max(meta.get("wire_bytes") or 0, 0)
    )


def decoded_bytes(meta: Mapping[str, Any]) -> int:
    response = meta.get("decoded_bytes")
    if response is None:
        response = meta.get("wire_bytes") or 0
    return int(max(meta.get("request_wire_bytes") or 0, 0) + max(response, 0))


def _value_hashes(items: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    found = []
    for item in items or ():
        digest = item.get("hash")
        if digest:
            found.append((item.get("name") or item.get("path") or "", digest))
    return found


def _signature(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]


def _matchable(item: Mapping[str, Any]) -> bool:
    """Values that can carry lineage: hashed, not boolean or null, not trivially short."""

    if not item.get("hash") or item.get("masked"):
        return False
    if item.get("type") in {"boolean", "null", "object", "array"}:
        return False
    return int(item.get("size") or 0) >= 2


@dataclass
class CallNode:
    """One internal call caused by a journey step: HTTP to a dependency, or a database call."""

    kind: str
    service: str
    operation: str
    mode: str
    correlation: str
    run: int | None
    step: str | None
    attempt: int | None
    start_ms: float
    end_ms: float
    status: int | None = None
    method: str | None = None
    path_template: str | None = None
    operation_id: str | None = None
    wire_bytes: int = 0
    body_wire_bytes: int = 0
    decoded_bytes: int = 0
    request_bytes: int = 0
    header_bytes: int = 0
    gzip_estimate_bytes: int | None = None
    accept_encoding: str | None = None
    content_encoding: str | None = None
    content_type: str | None = None
    cache_control: str | None = None
    etag: str | None = None
    if_none_match: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    signature: str = ""
    response_signature: str = ""
    param_hashes: list[tuple[str, str]] = field(default_factory=list)
    request_hashes: list[tuple[str, str]] = field(default_factory=list)
    request_items: list[Mapping[str, Any]] = field(default_factory=list)
    response_fields: list[Mapping[str, Any]] = field(default_factory=list)
    query_names: list[str] = field(default_factory=list)
    query_identity: str | None = None
    observed_by: str = "recorder"
    seq: int = 0
    fields_total: int = 0
    fields_used: list[str] = field(default_factory=list)
    unused_field_bytes: int = 0
    stream_events: int | None = None

    @property
    def latency_ms(self) -> float:
        return round(max(self.end_ms - self.start_ms, 0.0), 3)

    def report(self) -> dict[str, Any]:
        item: dict[str, Any] = {
            "service": self.service,
            "operation": self.operation,
            "kind": self.kind,
            "correlation": self.correlation,
            "wire_bytes": self.wire_bytes,
            "decoded_bytes": self.decoded_bytes,
            "latency_ms": self.latency_ms,
            "fields_total": self.fields_total,
            "fields_used": list(self.fields_used),
            "mode": self.mode,
            "status": self.status,
            "observed_by": self.observed_by,
        }
        if self.operation_id:
            item["operation_id"] = self.operation_id
        return item


@dataclass
class StepRecord:
    step_id: str
    attempts: list[Mapping[str, Any]] = field(default_factory=list)
    ingress: list[Mapping[str, Any]] = field(default_factory=list)
    calls: list[CallNode] = field(default_factory=list)
    latency_ms: float = 0.0
    exclusive_ms: float = 0.0
    wire_bytes: int = 0
    decoded_bytes: int = 0
    operation: str = ""
    status: int = 0


@dataclass
class RunRecord:
    index: int
    trace_id: str | None
    status: str
    reason: str | None
    steps: dict[str, StepRecord] = field(default_factory=dict)
    completed: bool = False
    failure: str | None = None

    @property
    def calls(self) -> list[CallNode]:
        return [call for step in self.steps.values() for call in step.calls]

    def metrics(self) -> dict[str, float]:
        http = [call for call in self.calls if call.kind == "http"]
        database = [call for call in self.calls if call.kind == "db"]
        external = sum(max(len(step.ingress), len(step.attempts)) for step in self.steps.values())
        wire = sum(step.wire_bytes for step in self.steps.values()) + sum(call.wire_bytes for call in http)
        decoded = sum(step.decoded_bytes for step in self.steps.values()) + sum(call.decoded_bytes for call in http)
        return {
            "external_calls": external,
            "internal_calls": len(http),
            "db_calls": len(database),
            "fan_out": round(len(http) / external, 2) if external else 0.0,
            "wire_bytes": wire,
            "decoded_bytes": decoded,
            "latency_ms": round(sum(step.latency_ms for step in self.steps.values()), 3),
            "exclusive_ms": round(sum(step.exclusive_ms for step in self.steps.values()), 3),
        }

    def components(self) -> Components:
        http = [call for call in self.calls if call.kind == "http"]
        target = sum(step.exclusive_ms for step in self.steps.values())
        real_dependency = sum(call.latency_ms for call in http if call.mode == "real")
        database = sum(call.latency_ms for call in self.calls if call.kind == "db")
        metrics = self.metrics()
        return Components(
            wire_bytes=metrics["wire_bytes"],
            real_ms=target + real_dependency + database,
            mocked_calls=sum(1 for call in http if call.mode == "mock"),
            target_ms=target,
            real_dependency_ms=real_dependency,
            database_ms=database,
        )


@dataclass
class AssembledJourney:
    id: str
    origin: str
    runs: list[RunRecord]
    status: str
    reason: str | None
    metrics: dict[str, float]
    components: Components
    representative: RunRecord | None
    uncorrelated: list[CallNode] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    has_traces: bool = False
    has_database_spans: bool = False

    @property
    def completed_runs(self) -> list[RunRecord]:
        return [run for run in self.runs if run.completed]

    def steps_report(self) -> list[dict[str, Any]]:
        run = self.representative
        if run is None:
            return []
        steps = []
        for step in run.steps.values():
            last = step.attempts[-1] if step.attempts else {}
            steps.append(
                {
                    "stepId": step.step_id,
                    "operation": step.operation,
                    "status": int(step.status or 0),
                    "attempts": len(step.attempts),
                    "trace_id": run.trace_id,
                    "span_id": last.get("span_id"),
                    "wire_bytes": step.wire_bytes,
                    "latency_ms": round(step.latency_ms, 3),
                    "exclusive_ms": round(step.exclusive_ms, 3),
                    "internal_calls": [call.report() for call in step.calls],
                }
            )
        return steps


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0
    middle = statistics.median(values)
    return round(middle, 3) if isinstance(middle, float) else middle


def _union_ms(intervals: Iterable[tuple[float, float]], lower: float, upper: float) -> float:
    clipped = sorted((max(start, lower), min(end, upper)) for start, end in intervals if end > lower and start < upper)
    total = 0.0
    current_start = current_end = None
    for start, end in clipped:
        if current_end is None or start > current_end:
            if current_end is not None:
                total += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_end is not None:
        total += current_end - current_start
    return total


def _span_ms(span: Any) -> tuple[float, float]:
    return span.start_ns / 1e6, span.end_ns / 1e6


def _outbound_descendants(span: Any) -> list[Any]:
    """Client and database descendants: the time the target waits on others."""

    found = []
    stack = list(span.children)
    while stack:
        child = stack.pop()
        if child.category in {"http_client", "db"}:
            found.append(child)
        else:
            stack.extend(child.children)
    return found


class JourneyAssembler:
    """Correlates one journey's runs, recorder entries and spans."""

    def __init__(
        self,
        journey: str,
        *,
        origin: str = "arazzo",
        dependencies: Mapping[str, str] | None = None,
        traces: Any = None,
    ) -> None:
        self.journey = journey
        self.origin = origin
        self.modes = dict(dependencies or {})
        self.traces = traces

    # -- entry points -----------------------------------------------------------------
    def assemble(self, runs: Sequence[Mapping[str, Any]], entries: Sequence[Mapping[str, Any]]) -> AssembledJourney:
        records = [
            RunRecord(int(run.get("run", index)), run.get("trace_id"), run.get("status", "ok"), run.get("reason"))
            for index, run in enumerate(runs)
        ]
        by_index = {record.index: record for record in records}
        attempts_by_span: dict[str, tuple[RunRecord, Mapping[str, Any]]] = {}
        for run, record in zip(runs, records):
            for attempt in run.get("attempts", []):
                step = record.steps.setdefault(attempt["step_id"], StepRecord(attempt["step_id"]))
                step.attempts.append(attempt)
                if attempt.get("span_id"):
                    attempts_by_span[attempt["span_id"]] = (record, attempt)
        runs_by_trace = {record.trace_id: record for record in records if record.trace_id}

        ingress = [entry for entry in entries if _g(entry).get("direction") == "ingress"]
        egress = [entry for entry in entries if _g(entry).get("direction") == "egress"]
        warnings: list[str] = []

        for entry in ingress:
            meta = _g(entry)
            located = self._locate_ingress(meta, attempts_by_span, by_index, records)
            if located is None:
                warnings.append(f"An external call at {meta.get('path_template')} matches no runner step.")
                continue
            record, attempt = located
            step = record.steps[attempt["step_id"]]
            step.ingress.append(entry)

        uncorrelated: list[CallNode] = []
        client_spans = self._client_spans()
        for entry in egress:
            node = self._node_from_entry(entry)
            span = client_spans.pop(node.parent_span_id, None) if node.parent_span_id else None
            if span is not None:
                self._merge_span(node, span)
            placed = self._place(node, attempts_by_span, runs_by_trace, by_index, records, span)
            if not placed:
                uncorrelated.append(node)
        has_db = False
        if self.traces is not None:
            for span in list(client_spans.values()):
                node = self._node_from_span(span, "http")
                if self._place(node, attempts_by_span, runs_by_trace, by_index, records, span):
                    warnings.append(
                        f"{node.operation} was seen in traces only: the target may bypass the egress route of {node.service}."
                    )
                else:
                    uncorrelated.append(node)
            for span in self.traces.database_spans():
                has_db = True
                node = self._node_from_span(span, "db")
                if not self._place(node, attempts_by_span, runs_by_trace, by_index, records, span):
                    uncorrelated.append(node)

        for record in records:
            for step in record.steps.values():
                step.calls.sort(key=lambda call: (call.start_ms, call.seq))
                self._finish_step(record, step)
            self._lineage(record)
            self._status(record)

        completed = [record for record in records if record.completed]
        if not records:
            status, reason = "failed", "no observation"
        elif not any(step.ingress for record in records for step in record.steps.values()):
            status, reason = "failed", "no observation"
        elif len(completed) == len(records):
            status, reason = "completed", None
        else:
            failed = next(record for record in records if not record.completed)
            status, reason = "failed", failed.failure or failed.reason or "a run failed"
        basis = completed or records
        per_run = [record.metrics() for record in basis]
        metrics = {
            key: _median([item[key] for item in per_run])
            for key in ("external_calls", "internal_calls", "db_calls", "fan_out", "wire_bytes", "decoded_bytes", "latency_ms", "exclusive_ms")
        }
        component_runs = [record.components() for record in basis]
        components = Components(
            wire_bytes=_median([item.wire_bytes for item in component_runs]),
            real_ms=_median([item.real_ms for item in component_runs]),
            mocked_calls=_median([item.mocked_calls for item in component_runs]),
            target_ms=_median([item.target_ms for item in component_runs]),
            real_dependency_ms=_median([item.real_dependency_ms for item in component_runs]),
            database_ms=_median([item.database_ms for item in component_runs]),
        ) if component_runs else Components(0, 0)
        if records and not any(record.calls for record in records):
            warnings.append(
                "The recording has no internal call: the target may not use the egress routes "
                "(check the dependency base-URL wiring)."
            )
        return AssembledJourney(
            id=self.journey,
            origin=self.origin,
            runs=records,
            status=status,
            reason=reason,
            metrics=metrics,
            components=components,
            representative=(completed or records or [None])[0],
            uncorrelated=uncorrelated,
            warnings=warnings,
            has_traces=self.traces is not None and bool(getattr(self.traces, "spans", None)),
            has_database_spans=has_db,
        )

    # -- correlation ------------------------------------------------------------------
    def _locate_ingress(self, meta, attempts_by_span, by_index, records):
        parent = meta.get("parent_span_id")
        if parent and parent in attempts_by_span:
            return attempts_by_span[parent]
        step_id, run_id = meta.get("step"), meta.get("run")
        if step_id is not None and run_id is not None:
            try:
                record = by_index.get(int(run_id))
            except ValueError:
                record = None
            if record is not None and step_id in record.steps:
                attempt = self._attempt_at(record.steps[step_id].attempts, meta.get("start_ms", 0.0))
                if attempt is not None:
                    return record, attempt
        return self._window(records, meta.get("start_ms", 0.0))

    @staticmethod
    def _attempt_at(attempts: Sequence[Mapping[str, Any]], start_ms: float) -> Mapping[str, Any] | None:
        inside = [
            attempt
            for attempt in attempts
            if attempt["start_ms"] - TIME_TOLERANCE_MS <= start_ms <= attempt["end_ms"] + TIME_TOLERANCE_MS
        ]
        if inside:
            return max(inside, key=lambda attempt: attempt["start_ms"])
        before = [attempt for attempt in attempts if attempt["start_ms"] <= start_ms]
        return max(before, key=lambda attempt: attempt["start_ms"]) if before else (attempts[0] if attempts else None)

    @staticmethod
    def _window(records: Sequence[RunRecord], start_ms: float):
        candidates = []
        for record in records:
            for step in record.steps.values():
                for attempt in step.attempts:
                    if attempt["start_ms"] - TIME_TOLERANCE_MS <= start_ms <= attempt["end_ms"] + TIME_TOLERANCE_MS:
                        candidates.append((attempt["start_ms"], record, attempt))
        if not candidates:
            return None
        _, record, attempt = max(candidates, key=lambda item: item[0])
        return record, attempt

    def _ancestor_attempt(self, span: Any, attempts_by_span):
        current = span
        seen = 0
        while current is not None and seen < 256:
            if current.parent_span_id in attempts_by_span:
                return attempts_by_span[current.parent_span_id]
            current = current.parent
            seen += 1
        return None

    def _place(self, node: CallNode, attempts_by_span, runs_by_trace, by_index, records, span=None) -> bool:
        located = None
        correlation = None
        if node.trace_id and node.trace_id in runs_by_trace:
            record = runs_by_trace[node.trace_id]
            if span is not None:
                located = self._ancestor_attempt(span, attempts_by_span)
            if located is None or located[0] is not record:
                attempts = [attempt for step in record.steps.values() for attempt in step.attempts]
                attempt = self._attempt_at(attempts, node.start_ms)
                located = (record, attempt) if attempt is not None else None
            correlation = "traceparent" if located else None
        if located is None and node.step is not None and node.run is not None:
            record = by_index.get(node.run)
            if record is not None and node.step in record.steps:
                attempt = self._attempt_at(record.steps[node.step].attempts, node.start_ms)
                if attempt is not None:
                    located, correlation = (record, attempt), "header"
        if located is None:
            found = self._window(records, node.start_ms)
            if found is not None:
                located, correlation = found, "time-window"
        if located is None:
            return False
        record, attempt = located
        node.run = record.index
        node.step = attempt["step_id"]
        node.attempt = attempt.get("attempt")
        node.correlation = correlation or "time-window"
        record.steps[attempt["step_id"]].calls.append(node)
        return True

    # -- nodes --------------------------------------------------------------------------
    def _node_from_entry(self, entry: Mapping[str, Any]) -> CallNode:
        meta = _g(entry)
        request = entry.get("request", {})
        method = (request.get("method") or "GET").upper()
        template = meta.get("path_template") or "/"
        service = meta.get("service") or "unknown"
        params = _value_hashes(meta.get("path_params"))
        query = _value_hashes(meta.get("query_fields"))
        body = _value_hashes(meta.get("request_fields"))
        response = [item for item in meta.get("response_fields") or [] if item.get("hash")]
        run_value = meta.get("run")
        try:
            run_index = int(run_value) if run_value is not None else None
        except ValueError:
            run_index = None
        status = entry.get("response", {}).get("status")
        wire = max(meta.get("wire_bytes") or 0, 0)
        return CallNode(
            kind="http",
            service=service,
            operation=f"{method} {template}",
            mode=meta.get("mode") or self.modes.get(service, "real"),
            correlation="time-window",
            run=run_index,
            step=meta.get("step"),
            attempt=None,
            start_ms=float(meta.get("start_ms") or 0.0),
            end_ms=float(meta.get("end_ms") or 0.0),
            status=int(status) if status else None,
            method=method,
            path_template=template,
            operation_id=meta.get("operation"),
            wire_bytes=exchange_bytes(meta),
            body_wire_bytes=wire,
            decoded_bytes=decoded_bytes(meta),
            request_bytes=max(meta.get("request_wire_bytes") or 0, 0),
            header_bytes=max(meta.get("request_headers_bytes") or 0, 0) + max(meta.get("response_headers_bytes") or 0, 0),
            gzip_estimate_bytes=meta.get("gzip_estimate_bytes"),
            accept_encoding=meta.get("accept_encoding"),
            content_encoding=meta.get("content_encoding"),
            content_type=meta.get("content_type"),
            cache_control=meta.get("cache_control"),
            etag=meta.get("etag"),
            if_none_match=meta.get("if_none_match"),
            trace_id=meta.get("trace_id"),
            parent_span_id=meta.get("parent_span_id"),
            signature=_signature(service, method, template, sorted(params), sorted(query), sorted(body)),
            response_signature=_signature(status, sorted((item["path"], item["hash"]) for item in response)),
            param_hashes=sorted(params + query),
            request_hashes=params + query + body,
            request_items=[*(meta.get("path_params") or []), *(meta.get("query_fields") or []), *(meta.get("request_fields") or [])],
            response_fields=response,
            query_names=[item.get("name") for item in meta.get("query_fields") or [] if item.get("name")],
            seq=int(meta.get("seq") or 0),
            stream_events=meta.get("stream_events"),
        )

    def _client_spans(self) -> dict[str, Any]:
        if self.traces is None:
            return {}
        return {span.span_id: span for span in self.traces.spans.values() if span.category == "http_client"}

    def _merge_span(self, node: CallNode, span: Any) -> None:
        node.span_id = span.span_id
        node.observed_by = "recorder+traces"
        if span.trace_id and not node.trace_id:
            node.trace_id = span.trace_id

    def _node_from_span(self, span: Any, kind: str) -> CallNode:
        start, end = _span_ms(span)
        if kind == "db":
            service = span.db_system or "database"
            operation = span.name or (span.db_operation or "query")
            mode = "real"
        else:
            service = span.peer or span.service or "unknown"
            operation = f"{span.method or 'GET'} {span.url_template or span.route or span.name}"
            mode = self.modes.get(service, "real")
        try:
            run_index = int(span.run) if span.run is not None else None
        except ValueError:
            run_index = None
        wire = (span.request_body_bytes or 0) + (span.response_body_bytes or 0)
        return CallNode(
            kind=kind,
            service=service,
            operation=operation,
            mode=mode,
            correlation="time-window",
            run=run_index,
            step=span.step,
            attempt=None,
            start_ms=start,
            end_ms=end,
            status=span.status_code,
            method=span.method,
            path_template=span.url_template,
            wire_bytes=wire,
            body_wire_bytes=span.response_body_bytes or 0,
            decoded_bytes=wire,
            trace_id=span.trace_id,
            span_id=span.span_id,
            parent_span_id=span.parent_span_id,
            signature=_signature(kind, service, operation, span.query_identity),
            query_identity=span.query_identity,
            observed_by="traces",
            content_encoding=span.content_encoding,
            etag=span.etag,
        )

    # -- per step and per run -------------------------------------------------------------
    def _server_span(self, attempt: Mapping[str, Any]) -> Any:
        if self.traces is None:
            return None
        for span in self.traces.spans.values():
            if span.category == "http_server" and span.parent_span_id == attempt.get("span_id"):
                return span
        return None

    def _finish_step(self, record: RunRecord, step: StepRecord) -> None:
        latency = 0.0
        exclusive = 0.0
        wire = 0
        decoded = 0
        status = 0
        operation = ""
        by_parent = {(_g(entry).get("parent_span_id")): entry for entry in step.ingress}
        for attempt in step.attempts:
            entry = by_parent.get(attempt.get("span_id"))
            if entry is None:
                candidates = [
                    item
                    for item in step.ingress
                    if attempt["start_ms"] - TIME_TOLERANCE_MS <= _g(item).get("start_ms", 0) <= attempt["end_ms"] + TIME_TOLERANCE_MS
                ]
                entry = candidates[0] if candidates else None
            if entry is not None:
                meta = _g(entry)
                start, end = float(meta.get("start_ms") or 0), float(meta.get("end_ms") or 0)
                wire += exchange_bytes(meta)
                decoded += decoded_bytes(meta)
                status = entry.get("response", {}).get("status") or status
                operation = f"{entry.get('request', {}).get('method', attempt.get('method', 'GET'))} {meta.get('path_template') or attempt.get('url_template')}"
            else:
                start, end = float(attempt["start_ms"]), float(attempt["end_ms"])
                status = attempt.get("status") or status
                operation = operation or f"{attempt.get('method', 'GET')} {attempt.get('url_template', '')}"
            latency += end - start
            span = self._server_span(attempt)
            if span is not None:
                span_start, span_end = _span_ms(span)
                waited = _union_ms((_span_ms(child) for child in _outbound_descendants(span)), span_start, span_end)
                exclusive += max(span_end - span_start - waited, 0.0)
            else:
                own_calls = [call for call in step.calls if call.attempt == attempt.get("attempt") and call.kind == "http"]
                waited = _union_ms(((call.start_ms, call.end_ms) for call in own_calls), start, end)
                exclusive += max(end - start - waited, 0.0)
        step.latency_ms = round(latency, 3)
        step.exclusive_ms = round(exclusive, 3)
        step.wire_bytes = wire
        step.decoded_bytes = decoded
        step.status = int(status or 0)
        step.operation = operation

    def _lineage(self, record: RunRecord) -> None:
        """Fields used: response values that reach a later request or the journey's response."""

        steps = list(record.steps.values())
        http_calls = sorted((call for call in record.calls if call.kind == "http"), key=lambda call: (call.start_ms, call.seq))
        for call in http_calls:
            later: set[str] = set()
            for other in http_calls:
                if other is call or other.start_ms + TIME_TOLERANCE_MS < call.end_ms:
                    continue
                later.update(item["hash"] for item in other.request_items if _matchable(item))
            position = next((index for index, step in enumerate(steps) if step.step_id == call.step), 0)
            for index, step in enumerate(steps):
                for entry in step.ingress:
                    meta = _g(entry)
                    if index >= position:
                        later.update(item["hash"] for item in meta.get("response_fields") or [] if _matchable(item))
                    if index > position:
                        later.update(
                            item["hash"]
                            for item in [*(meta.get("path_params") or []), *(meta.get("query_fields") or []), *(meta.get("request_fields") or [])]
                            if _matchable(item)
                        )
            pointers: dict[str, list[Mapping[str, Any]]] = {}
            for item in call.response_fields:
                pointers.setdefault(normalise_pointer(item["path"]), []).append(item)
            used = sorted(pointer for pointer, items in pointers.items() if any(item.get("hash") in later for item in items))
            call.fields_total = len(pointers)
            call.fields_used = used
            call.unused_field_bytes = sum(
                int(item.get("size") or 0) + len(item["path"].rsplit("/", 1)[-1]) + 4
                for pointer, items in pointers.items()
                if pointer not in used
                for item in items
            )

    def _status(self, record: RunRecord) -> None:
        if record.status not in ("ok", "completed"):
            record.completed = False
            record.failure = record.reason or "a required step did not meet its success criteria"
            return
        if not record.steps:
            record.completed, record.failure = False, "no observation"
            return
        for step in record.steps.values():
            if not step.ingress:
                record.completed, record.failure = False, "no observation"
                return
        record.completed = True


def cross_check(
    journeys: Sequence[AssembledJourney],
    deltas: Mapping[str, Mapping[str, int]] | None,
    *,
    named_instance: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Microcks invocation deltas against the observed mocked calls, per dependency."""

    if not deltas:
        return "skipped", {}
    details: dict[str, Any] = {}
    status = "match"
    for journey in journeys:
        observed: dict[str, int] = {}
        for run in journey.runs:
            for call in run.calls:
                if call.kind == "http" and call.mode == "mock":
                    observed[call.service] = observed.get(call.service, 0) + 1
        delta = deltas.get(journey.id) or {}
        for dependency in sorted(set(observed) | set(delta)):
            counted = int(delta.get(dependency, 0))
            seen = observed.get(dependency, 0)
            outcome = "match" if counted == seen else "mismatch"
            if outcome == "mismatch":
                status = "mismatch"
            details.setdefault(journey.id, {})[dependency] = {"microcks": counted, "observed": seen, "status": outcome}
    if named_instance:
        status = "unreliable"
    return status, details
