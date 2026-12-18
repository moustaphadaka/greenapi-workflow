"""The built-in Arazzo runner (P05-T03).

Each journey run gets its own W3C trace id and each step attempt its own span
id, sent as ``traceparent`` with ``x-greenapi-journey``, ``x-greenapi-step``,
``x-greenapi-run`` and the same keys as ``baggage`` (propagated by the
OpenTelemetry agent to the egress calls). Every attempt is kept with its
timing; no captured value is stored. Safe replay (NFR-007): hosts outside
``safety.allow_hosts`` are refused, writes need ``safety.allow_writes``
except towards the run-scoped Microcks, and a write step is never retried.
"""

from __future__ import annotations

import http.client
import json
import secrets
import socket
import ssl
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote, urlencode, urlsplit

from greenapi.arazzo.expressions import (
    EvalContext,
    ExpressionError,
    UnsupportedConstruct,
    RequestData,
    ResponseData,
    evaluate_criterion,
    interpolate,
    resolve,
)
from greenapi.arazzo.model import (
    REPEAT_EXTENSION,
    STREAM_EXTENSION,
    ArazzoDocument,
    resolve_components,
)
from greenapi.errors import InputError
from greenapi.har import decode_body
from greenapi.safety import SafetyError, SafetyPolicy, is_write

MAX_ATTEMPTS_PER_RUN = 500


@dataclass
class TransportResponse:
    status: int
    reason: str
    headers: dict[str, str]
    body: bytes
    events: int | None = None
    timed_out: bool = False
    matched: bool | None = None


class HttpTransport:
    """http.client calls, one connection per call, event streams read incrementally."""

    def send(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_s: float,
        on_event: Callable[[int, dict[str, str], str], bool] | None = None,
    ) -> TransportResponse:
        """``on_event(status, headers, data)`` is called per event; True stops reading."""

        parts = urlsplit(url)
        connection_type = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        kwargs: dict[str, Any] = {"timeout": timeout_s}
        if parts.scheme == "https":
            kwargs["context"] = ssl.create_default_context()
        connection = connection_type(parts.hostname, parts.port, **kwargs)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        deadline = time.monotonic() + timeout_s
        try:
            connection.putrequest(method, target, skip_accept_encoding=True)
            for name, value in headers.items():
                connection.putheader(name, value)
            if body is not None:
                connection.putheader("Content-Length", str(len(body)))
            connection.endheaders(body)
            response = connection.getresponse()
            reply_headers = {k.lower(): v for k, v in response.getheaders()}
            if on_event is None or "event-stream" not in reply_headers.get("content-type", ""):
                return TransportResponse(response.status, response.reason, reply_headers, response.read())
            return self._stream(connection, response, reply_headers, on_event, deadline)
        finally:
            connection.close()

    @staticmethod
    def _stream(connection, response, headers, on_event, deadline) -> TransportResponse:
        buffer, received, events = "", bytearray(), 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return TransportResponse(response.status, response.reason, headers, bytes(received), events, True, False)
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            try:
                piece = response.read1(65536)
            except (socket.timeout, TimeoutError):
                return TransportResponse(response.status, response.reason, headers, bytes(received), events, True, False)
            if not piece:
                return TransportResponse(response.status, response.reason, headers, bytes(received), events, False, False)
            received.extend(piece)
            buffer += piece.decode("utf-8", errors="replace").replace("\r\n", "\n")
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                data = [line[5:].lstrip() for line in block.split("\n") if line.startswith("data:")]
                if not data:
                    continue
                events += 1
                if on_event(response.status, headers, "\n".join(data)):
                    return TransportResponse(response.status, response.reason, headers, bytes(received), events, False, True)


@dataclass
class Attempt:
    step_id: str
    attempt: int
    span_id: str
    method: str
    url_template: str
    status: int | None
    start_ms: float
    end_ms: float
    outcome: str
    action: str | None = None
    error: str | None = None
    stream_events: int | None = None
    request_bytes: int = 0
    response_bytes: int = 0
    repeat_index: int | None = None
    destination: str = ""

    @property
    def duration_ms(self) -> float:
        return round(self.end_ms - self.start_ms, 3)


@dataclass
class WorkflowRun:
    journey: str
    workflow_id: str
    run: int
    trace_id: str
    status: str = "ok"
    reason: str | None = None
    attempts: list[Attempt] = field(default_factory=list)
    started_ms: float = 0.0
    ended_ms: float = 0.0
    outputs: list[str] = field(default_factory=list)

    def step_spans(self) -> dict[str, list[str]]:
        spans: dict[str, list[str]] = {}
        for attempt in self.attempts:
            spans.setdefault(attempt.step_id, []).append(attempt.span_id)
        return spans

    def to_json(self) -> dict[str, Any]:
        return {
            "journey": self.journey,
            "workflow_id": self.workflow_id,
            "run": self.run,
            "trace_id": self.trace_id,
            "status": self.status,
            "reason": self.reason,
            "started_ms": round(self.started_ms, 3),
            "ended_ms": round(self.ended_ms, 3),
            "duration_ms": round(self.ended_ms - self.started_ms, 3),
            "outputs": self.outputs,
            "attempts": [{**asdict(a), "duration_ms": a.duration_ms} for a in self.attempts],
        }


class _WorkflowFailed(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _State:
    def __init__(self, run: WorkflowRun, inputs: Mapping[str, Any]) -> None:
        self.run = run
        self.inputs = dict(inputs)
        self.steps: dict[str, dict[str, Any]] = {}
        self.workflows: dict[str, dict[str, Any]] = {}
        self.attempts = 0


class ArazzoRunner:
    def __init__(
        self,
        document: ArazzoDocument,
        *,
        journey: str,
        base_urls: Mapping[str, str],
        policy: SafetyPolicy,
        safety_urls: Mapping[str, str] | None = None,
        transport: Any = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        default_timeout_s: float = 30.0,
        ids: Callable[[int], str] = secrets.token_hex,
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        self.document = document
        self.journey = journey
        self.base_urls = {name: url.rstrip("/") for name, url in base_urls.items()}
        self.safety_urls = dict(safety_urls or {})
        self.policy = policy
        self.transport = transport or HttpTransport()
        self.clock = clock
        self.sleep = sleep
        self.default_timeout_s = default_timeout_s
        self.ids = ids
        self.extra_headers = dict(extra_headers or {})

    # -- helpers ------------------------------------------------------------
    def _base(self, source: str) -> str:
        if source in self.base_urls:
            return self.base_urls[source]
        if "*" in self.base_urls:
            return self.base_urls["*"]
        raise InputError(f"No base URL for source description {source!r}.")

    def _context(self, state: _State, request=None, response=None) -> EvalContext:
        return EvalContext(
            inputs=state.inputs, steps=state.steps, workflows=state.workflows,
            components=self.document.components, request=request, response=response,
        )

    @staticmethod
    def _ordered(steps: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        """List order, moved only as much as step-level ``dependsOn`` requires."""

        by_id = {step["stepId"]: step for step in steps}
        ordered: list[Mapping[str, Any]] = []
        placed: set[str] = set()
        visiting: set[str] = set()

        def place(step: Mapping[str, Any]) -> None:
            step_id = step["stepId"]
            if step_id in placed:
                return
            if step_id in visiting:
                raise InputError(f"dependsOn cycle through step {step_id!r}")
            visiting.add(step_id)
            for dependency in step.get("dependsOn") or []:
                place(by_id[dependency])
            visiting.discard(step_id)
            placed.add(step_id)
            ordered.append(step)

        for step in steps:
            place(step)
        return ordered

    # -- public -------------------------------------------------------------
    def plan(self, workflow_id: str | None = None) -> list[dict[str, Any]]:
        """Dry run: the planned calls, without sending anything."""

        workflow = self.document.workflow(workflow_id)
        planned = []
        for step in self._ordered(workflow["steps"]):
            if "workflowId" in step:
                planned.append({"step": step["stepId"], "workflow": step["workflowId"]})
                continue
            operation = self.document.resolve_operation(step)
            base = self._base(operation.source)
            method = operation.method
            parameters = resolve_components(self.document, [*(workflow.get("parameters") or []), *(step.get("parameters") or [])], "parameters")
            query = sorted(p["name"] for p in parameters if p.get("in") == "query")
            refused = None
            try:
                self._check_safety(operation.source, base, method)
            except SafetyError as error:
                refused = str(error)
            planned.append({
                "step": step["stepId"],
                "method": method,
                "url": base + operation.path + (("?" + "&".join(f"{q}={{{q}}}" for q in query)) if query else ""),
                "operation": operation.operation_id,
                "repeat": (step.get(REPEAT_EXTENSION) or {}).get("count") if isinstance(step.get(REPEAT_EXTENSION), Mapping) else None,
                "stream": bool(step.get(STREAM_EXTENSION)),
                "refused": refused,
            })
        return planned

    def run(self, workflow_id: str | None = None, inputs: Mapping[str, Any] | None = None, run_index: int = 1) -> WorkflowRun:
        workflow = self.document.workflow(workflow_id)
        run = WorkflowRun(self.journey, workflow["workflowId"], run_index, self.ids(16), started_ms=self.clock() * 1000)
        state = _State(run, inputs or {})
        try:
            outputs = self._run_workflow(workflow, state, depth=0)
            run.outputs = sorted(outputs)
        except _WorkflowFailed as failure:
            run.status, run.reason = "failed", failure.reason
        except (UnsupportedConstruct, SafetyError) as error:
            run.status, run.reason = "failed", str(error)
            raise
        except ExpressionError as error:
            run.status, run.reason = "failed", str(error)
        finally:
            run.ended_ms = self.clock() * 1000
        return run

    # -- execution ----------------------------------------------------------
    def _run_workflow(self, workflow: Mapping[str, Any], state: _State, depth: int) -> dict[str, Any]:
        if depth > 8:
            raise _WorkflowFailed("workflow nesting deeper than 8 levels")
        for dependency in workflow.get("dependsOn") or []:
            if dependency not in state.workflows:
                self._run_workflow(self.document.workflow(dependency), state, depth + 1)
        steps = self._ordered(workflow["steps"])
        index_of = {step["stepId"]: index for index, step in enumerate(steps)}
        completed: set[str] = set()
        attempts: dict[str, int] = {}
        index = 0
        ended_by_failure: str | None = None
        while index < len(steps):
            step = steps[index]
            step_id = step["stepId"]
            missing = [d for d in step.get("dependsOn") or [] if d not in completed]
            if missing:
                raise _WorkflowFailed(f"step {step_id!r} depends on {', '.join(missing)}, which did not complete")
            attempts[step_id] = attempts.get(step_id, 0) + 1
            state.attempts += 1
            if state.attempts > MAX_ATTEMPTS_PER_RUN:
                raise _WorkflowFailed(f"more than {MAX_ATTEMPTS_PER_RUN} attempts in one run (goto loop?)")
            success, context, attempt = self._run_step(step, workflow, state, attempts[step_id], depth)
            actions = resolve_components(
                self.document, step.get("onSuccess" if success else "onFailure"),
                "successActions" if success else "failureActions",
            )
            chosen = next((a for a in actions if all(evaluate_criterion(c, context) for c in a.get("criteria") or [])), None)
            if success:
                state.steps[step_id] = {"outputs": self._outputs(step, context)}
                completed.add(step_id)
                if chosen is None:
                    self._mark(attempt, "next")
                    index += 1
                    continue
                kind = chosen.get("type")
                if kind == "end":
                    self._mark(attempt, "end")
                    break
                if kind == "goto":
                    index = self._goto(chosen, attempt, index_of, state, depth)
                    if index < 0:
                        break
                    continue
                raise _WorkflowFailed(f"step {step_id!r}: a success action cannot be {kind!r}")
            if chosen is not None and chosen.get("type") == "retry":
                if attempt and attempt.method and is_write(attempt.method) and not self._trusted(attempt):
                    reason = (
                        f"step {step_id!r}: retry refused for non-idempotent {attempt.method} "
                        "(NFR-007: writes are never retried)"
                    )
                    self._mark(attempt, "retry-refused")
                    raise _WorkflowFailed(reason)
                limit = int(chosen.get("retryLimit", 1))
                if attempts[step_id] <= limit:
                    self._mark(attempt, "retry")
                    delay = float(chosen.get("retryAfter", 0) or 0)
                    if delay > 0:
                        self.sleep(delay)
                    continue
                self._mark(attempt, "retry-limit")
                raise _WorkflowFailed(f"step {step_id!r} still failed after {limit} retries")
            if chosen is not None and chosen.get("type") == "goto":
                index = self._goto(chosen, attempt, index_of, state, depth)
                if index < 0:
                    ended_by_failure = f"step {step_id!r} failed and its goto action ended the workflow"
                    break
                continue
            if chosen is not None and chosen.get("type") == "end":
                self._mark(attempt, "end")
                ended_by_failure = f"step {step_id!r} failed"
                break
            self._mark(attempt, "fail")
            status = f" (status {attempt.status})" if attempt and attempt.status else ""
            raise _WorkflowFailed(f"step {step_id!r} failed{status}: {attempt.error if attempt and attempt.error else 'success criteria not met'}")
        if ended_by_failure:
            raise _WorkflowFailed(ended_by_failure)
        context = self._context(state)
        outputs = {}
        for name, expression in (workflow.get("outputs") or {}).items():
            outputs[name] = interpolate(expression, context)
        state.workflows[workflow["workflowId"]] = {"inputs": dict(state.inputs), "outputs": outputs}
        return outputs

    def _goto(self, action: Mapping[str, Any], attempt: Attempt | None, index_of: Mapping[str, int], state: _State, depth: int) -> int:
        if action.get("stepId"):
            self._mark(attempt, f"goto:{action['stepId']}")
            return index_of[action["stepId"]]
        if action.get("workflowId"):
            self._mark(attempt, f"goto-workflow:{action['workflowId']}")
            self._run_workflow(self.document.workflow(str(action["workflowId"])), state, depth + 1)
            return -1
        raise _WorkflowFailed("goto action without stepId or workflowId")

    @staticmethod
    def _mark(attempt: Attempt | None, action: str) -> None:
        if attempt is not None:
            attempt.action = action

    def _trusted(self, attempt: Attempt) -> bool:
        return self.policy.is_trusted(attempt.destination or attempt.url_template)

    def _outputs(self, step: Mapping[str, Any], context: EvalContext) -> dict[str, Any]:
        outputs = {}
        for name, expression in (step.get("outputs") or {}).items():
            outputs[name] = interpolate(expression, context)
        return outputs

    def _guard(self, source: str, base: str) -> str:
        return self.safety_urls.get(source) or self.safety_urls.get("*") or base

    def _check_safety(self, source: str, base: str, method: str) -> None:
        guard = self._guard(source, base)
        if self.policy.is_trusted(guard):
            return
        self.policy.check_url(guard, method, purpose=f"replay {method} through {guard}")

    def _run_step(
        self, step: Mapping[str, Any], workflow: Mapping[str, Any], state: _State, attempt_number: int, depth: int
    ) -> tuple[bool, EvalContext, Attempt | None]:
        step_id = step["stepId"]
        if "workflowId" in step:
            inner_inputs = {p["name"]: interpolate(p.get("value"), self._context(state))
                            for p in resolve_components(self.document, step.get("parameters"), "parameters")}
            saved = state.inputs
            state.inputs = {**saved, **inner_inputs}
            try:
                self._run_workflow(self.document.workflow(str(step["workflowId"])), state, depth + 1)
                success = True
            except _WorkflowFailed:
                success = False
            finally:
                state.inputs = saved
            return success, self._context(state), None

        operation = self.document.resolve_operation(step)
        base = self._base(operation.source)
        method = operation.method
        self._check_safety(operation.source, base, method)
        context = self._context(state)
        parameters = resolve_components(
            self.document, [*(workflow.get("parameters") or []), *(step.get("parameters") or [])], "parameters"
        )
        merged: dict[tuple[str, str], Any] = {}
        for parameter in parameters:
            merged[(str(parameter.get("in", "query")), str(parameter["name"]))] = parameter.get("value")
        path_values, query, headers, cookies = {}, [], {}, []
        for (location, name), raw in merged.items():
            value = interpolate(raw, context)
            if location == "path":
                path_values[name] = value
            elif location == "query":
                if isinstance(value, list):
                    query.extend((name, _plain(v)) for v in value)
                else:
                    query.append((name, _plain(value)))
            elif location == "header":
                headers[name] = _plain(value)
            elif location == "cookie":
                cookies.append(f"{name}={_plain(value)}")
            else:
                raise ExpressionError(f"Parameter location {location!r} is not supported")
        path = operation.path
        for name, value in path_values.items():
            path = path.replace("{" + name + "}", quote(_plain(value), safe=""))
        if "{" in path:
            raise InputError(f"Step {step_id!r}: path parameters missing for {operation.path}")
        url = base + path + (f"?{urlencode(query)}" if query else "")
        body_bytes, body_value = self._body(step, context, headers)
        if cookies:
            headers["Cookie"] = "; ".join(cookies)
        stream = step.get(STREAM_EXTENSION)
        if stream and not any(k.lower() == "accept" for k in headers):
            headers["Accept"] = "text/event-stream"
        timeout_ms = step.get("timeout")
        if isinstance(stream, Mapping) and stream.get("timeout") is not None:
            timeout_ms = stream["timeout"]
        timeout_s = (float(timeout_ms) / 1000.0) if timeout_ms else self.default_timeout_s
        repeat = step.get(REPEAT_EXTENSION) if isinstance(step.get(REPEAT_EXTENSION), Mapping) else None
        criteria = step.get("successCriteria") or []
        template = base + operation.path + (("?" + "&".join(sorted({f"{q}={{{q}}}" for q, _ in query}))) if query else "")
        request = RequestData(url=url, method=method, headers=headers, query=dict(query), path={k: _plain(v) for k, v in path_values.items()}, body=body_value)

        count = int(repeat.get("count", 1)) if repeat and not criteria else 1
        attempt: Attempt | None = None
        success = False
        response_context = context
        for repeat_index in range(count):
            span_id = self.ids(8)
            call_headers = {
                **self.extra_headers,
                **headers,
                "traceparent": f"00-{state.run.trace_id}-{span_id}-01",
                "x-greenapi-journey": self.journey,
                "x-greenapi-step": step_id,
                "x-greenapi-run": str(state.run.run),
                "baggage": f"greenapi.journey={quote(self.journey)},greenapi.step={quote(step_id)},greenapi.run={state.run.run}",
            }
            if body_bytes is not None and not any(k.lower() == "content-type" for k in call_headers):
                call_headers["Content-Type"] = _content_type(step)
            start = self.clock() * 1000
            attempt = Attempt(step_id, attempt_number, span_id, method, template, None, start, start, "error",
                              request_bytes=len(body_bytes or b""), repeat_index=repeat_index + 1 if count > 1 else None,
                              destination=self._guard(operation.source, base))
            state.run.attempts.append(attempt)
            matched_context: list[EvalContext] = []

            def on_event(status: int, reply_headers: dict[str, str], data: str) -> bool:
                event_context = self._context(state, request, ResponseData(status, reply_headers, _parse(data)))
                if criteria and all(evaluate_criterion(c, event_context) for c in criteria):
                    matched_context.append(event_context)
                    return True
                return False

            try:
                reply = self.transport.send(
                    method, url, call_headers, body_bytes, timeout_s, on_event=on_event if stream else None
                )
            except (OSError, http.client.HTTPException) as error:
                attempt.end_ms = self.clock() * 1000
                attempt.outcome = "timeout" if isinstance(error, (socket.timeout, TimeoutError)) else "error"
                attempt.error = f"{type(error).__name__}: {error}"
                success = False
                response_context = self._context(state, request, ResponseData(0, {}, None))
                continue
            attempt.end_ms = self.clock() * 1000
            attempt.status = reply.status
            attempt.response_bytes = len(reply.body)
            attempt.stream_events = reply.events
            decoded, _ = decode_body(reply.body, reply.headers.get("content-encoding"))
            response = ResponseData(reply.status, reply.headers, _parse((decoded or b"").decode("utf-8", errors="replace"))
                                    if "event-stream" not in reply.headers.get("content-type", "") else None)
            response_context = matched_context[0] if matched_context else self._context(state, request, response)
            if stream:
                success = bool(reply.matched)
                attempt.outcome = "success" if success else ("timeout" if reply.timed_out else "failure")
                if not success:
                    attempt.error = "no event matched the success criteria" + (" before the timeout" if reply.timed_out else "")
            else:
                if criteria:
                    success = all(evaluate_criterion(c, response_context) for c in criteria)
                else:
                    success = reply.status < 400
                attempt.outcome = "success" if success else "failure"
        return success, response_context, attempt

    def _body(self, step: Mapping[str, Any], context: EvalContext, headers: dict[str, str]) -> tuple[bytes | None, Any]:
        request_body = step.get("requestBody")
        if not isinstance(request_body, Mapping):
            return None, None
        payload = interpolate(request_body.get("payload"), context) if "payload" in request_body else None
        for replacement in request_body.get("replacements") or []:
            payload = _replace(payload, str(replacement["target"]), interpolate(replacement.get("value"), context))
        content_type = str(request_body.get("contentType") or "application/json")
        headers.setdefault("Content-Type", content_type)
        if isinstance(payload, (bytes, bytearray)):
            return bytes(payload), payload
        if isinstance(payload, str) and "json" not in content_type:
            return payload.encode("utf-8"), payload
        if "x-www-form-urlencoded" in content_type and isinstance(payload, Mapping):
            return urlencode({k: _plain(v) for k, v in payload.items()}).encode("ascii"), payload
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), payload


def _plain(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def _parse(text: str) -> Any:
    stripped = text.strip()
    if stripped[:1] in ("{", "["):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return text
    return text


def _content_type(step: Mapping[str, Any]) -> str:
    request_body = step.get("requestBody") or {}
    return str(request_body.get("contentType") or "application/json")


def _replace(document: Any, pointer: str, value: Any) -> Any:
    if pointer in ("", "/"):
        return value
    tokens = [t.replace("~1", "/").replace("~0", "~") for t in pointer.lstrip("/").split("/")]
    root = json.loads(json.dumps(document)) if document is not None else {}
    node = root
    for position, token in enumerate(tokens):
        last = position == len(tokens) - 1
        if isinstance(node, list):
            index = int(token)
            while len(node) <= index:
                node.append(None)
            if last:
                node[index] = value
            else:
                if not isinstance(node[index], (dict, list)):
                    node[index] = [] if tokens[position + 1].isdigit() else {}
                node = node[index]
        else:
            if last:
                node[token] = value
            else:
                if not isinstance(node.get(token), (dict, list)):
                    node[token] = [] if tokens[position + 1].isdigit() else {}
                node = node[token]
    return root


def load_inputs(path: str | None) -> dict[str, Any]:
    """Journey inputs (YAML): either the inputs themselves or ``{inputs: {...}}``."""

    if not path:
        return {}
    from pathlib import Path

    import yaml

    source = Path(path)
    if not source.is_file():
        raise InputError(f"Journey inputs file {source} does not exist.")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise InputError(f"Journey inputs file {source} must contain a mapping.")
    inner = data.get("inputs")
    return dict(inner) if isinstance(inner, dict) else data


def resolve_value(expression: str, context: EvalContext) -> Any:
    return resolve(expression, context)
