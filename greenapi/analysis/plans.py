"""Call plans and optimised contract variants (P07-T01, P07-T02).

The baseline plan replays a journey's dependency calls as observed; the
optimised plan applies ``simulation.apply`` (batch, fields, dedupe,
compression, conditional_get; ``events`` is optional). Both are Arazzo 1.0.1
documents. Parameter values come from known synthetic values (journey inputs,
contract examples) or from the contract's own examples and schemas, never from
captured traffic.

The variant contract adds, per dependency with signals, a ``fields`` query
parameter, a batch operation and ``ETag`` headers; it is written with the
OpenAPI Overlay that describes the same changes, and imported into Microcks as
a separate version next to the original.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from greenapi.analysis.assembly import AssembledJourney, CallNode
from greenapi.arazzo.model import EMITTED_VERSION
from greenapi.openapi import HTTP_METHODS, Operation, info, operations, resolve
from greenapi.safety import json_pointer_escape

DEFAULT_APPLY = ("batch", "fields", "dedupe", "compression", "conditional_get")
KNOWN_TRANSFORMS = frozenset({*DEFAULT_APPLY, "events"})


@dataclass
class PlannedCall:
    service: str
    method: str
    path: str
    operation_id: str | None
    parameters: list[dict[str, Any]] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None
    origin: dict[str, Any] = field(default_factory=dict)
    signature: str = ""
    conditional: bool = False
    replaces: list[str] = field(default_factory=list)
    value_sources: list[str] = field(default_factory=list)

    @property
    def operation(self) -> str:
        return f"{self.method} {self.path}"


# -- contract helpers --------------------------------------------------------------------
def find_operation(document: Mapping[str, Any] | None, method: str, path: str) -> Operation | None:
    for operation in operations(document):
        if operation.method.upper() == method.upper() and operation.path == path:
            return operation
    return None


def _first_example(document: Mapping[str, Any], node: Mapping[str, Any] | None) -> tuple[bool, Any]:
    if not isinstance(node, Mapping):
        return False, None
    node = resolve(document, node)
    if "example" in node:
        return True, node["example"]
    examples = node.get("examples")
    if isinstance(examples, Mapping) and examples:
        first = resolve(document, next(iter(examples.values())))
        return True, first.get("value") if isinstance(first, Mapping) else first
    if isinstance(examples, list) and examples:
        return True, examples[0]
    schema = resolve(document, node.get("schema") or {}) if node.get("schema") is not None else None
    if isinstance(schema, Mapping):
        for key in ("example", "default"):
            if key in schema:
                return True, schema[key]
        if isinstance(schema.get("enum"), list) and schema["enum"]:
            return True, schema["enum"][0]
        if isinstance(schema.get("examples"), list) and schema["examples"]:
            return True, schema["examples"][0]
    return False, None


def parameter_examples(document: Mapping[str, Any], operation: Operation, name: str) -> list[Any]:
    """All example values of one parameter, in document order."""

    for parameter in operation.parameters:
        parameter = resolve(document, parameter)
        if parameter.get("name") != name:
            continue
        values = []
        examples = parameter.get("examples")
        if isinstance(examples, Mapping):
            for example in examples.values():
                example = resolve(document, example)
                values.append(example.get("value") if isinstance(example, Mapping) else example)
        found, value = _first_example(document, parameter)
        if found and value not in values:
            values.append(value)
        return values
    return []


def request_example(document: Mapping[str, Any], operation: Operation) -> Any:
    body = resolve(document, operation.request_body or {})
    for media in (body.get("content") or {}).values():
        found, value = _first_example(document, media)
        if found:
            return value
    return None


def _placeholder(document: Mapping[str, Any], operation: Operation, name: str) -> Any:
    for parameter in operation.parameters:
        parameter = resolve(document, parameter)
        if parameter.get("name") == name:
            schema = resolve(document, parameter.get("schema") or {})
            return {"integer": 1, "number": 1, "boolean": True}.get(schema.get("type"), "example")
    return "example"


def unflatten(pairs: Sequence[tuple[str, Any]]) -> Any:
    """Rebuild a JSON document from ``(pointer, value)`` leaves."""

    root: Any = None
    for pointer, value in pairs:
        tokens = [token.replace("~1", "/").replace("~0", "~") for token in pointer.strip("/").split("/")] if pointer not in ("", "/") else []
        if not tokens:
            return value
        if root is None:
            root = [] if tokens[0].isdigit() else {}
        node = root
        for index, token in enumerate(tokens):
            last = index == len(tokens) - 1
            following = None if last else ([] if tokens[index + 1].isdigit() else {})
            if isinstance(node, list):
                position = int(token)
                while len(node) <= position:
                    node.append(None)
                if last:
                    node[position] = value
                else:
                    if node[position] is None:
                        node[position] = following
                    node = node[position]
            else:
                if last:
                    node[token] = value
                else:
                    node = node.setdefault(token, following)
    return root


# -- observed calls ---------------------------------------------------------------------
def observed_calls(journey: AssembledJourney, contracts: Mapping[str, Mapping[str, Any]]) -> list[PlannedCall]:
    """The representative run's dependency calls with replayable synthetic values."""

    run = journey.representative
    if run is None:
        return []
    calls = sorted((call for call in run.calls if call.kind == "http"), key=lambda call: (call.start_ms, call.seq))
    cursor: dict[tuple[str, str, str], int] = {}
    planned = []
    for position, call in enumerate(calls, start=1):
        planned.append(_plan_call(call, contracts.get(call.service), cursor, position))
    return planned


def _plan_call(call: CallNode, contract: Mapping[str, Any] | None, cursor: dict, position: int) -> PlannedCall:
    method = (call.method or "GET").upper()
    operation = find_operation(contract, method, call.path_template or "/") if contract else None
    parameters = []
    sources = []
    for item in call.request_items:
        if "name" not in item:
            continue
        location = "path" if f"{{{item['name']}}}" in (call.path_template or "") else "query"
        if "synthetic" in item:
            value, source = item["synthetic"], "synthetic"
        elif operation is not None and contract is not None:
            examples = parameter_examples(contract, operation, item["name"])
            key = (call.service, call.operation, item["name"])
            if examples:
                value = examples[cursor.get(key, 0) % len(examples)]
                cursor[key] = cursor.get(key, 0) + 1
                source = "contract-example"
            else:
                value, source = _placeholder(contract, operation, item["name"]), "schema-placeholder"
        else:
            value, source = "example", "placeholder"
        parameters.append({"name": item["name"], "in": location, "value": value})
        sources.append(source)
    body = None
    if method not in ("GET", "HEAD", "DELETE"):
        leaves = [(item["path"], item["synthetic"]) for item in call.request_items if "path" in item and "synthetic" in item]
        body_items = [item for item in call.request_items if "path" in item]
        if body_items and len(leaves) == len(body_items):
            body, source = unflatten(leaves), "synthetic"
        elif operation is not None and contract is not None:
            body, source = request_example(contract, operation), "contract-example"
        else:
            source = "none"
        sources.append(f"body:{source}")
    return PlannedCall(
        service=call.service,
        method=method,
        path=call.path_template or "/",
        operation_id=(operation.operation_id if operation is not None and operation.explicit_id else call.operation_id),
        parameters=parameters,
        body=body,
        origin={"step": call.step, "position": position},
        signature=call.signature,
        value_sources=sorted(set(sources)),
    )


# -- optimisation --------------------------------------------------------------------------
def optimise(
    calls: Sequence[PlannedCall],
    signals: Sequence[Mapping[str, Any]],
    *,
    apply: Sequence[str] = DEFAULT_APPLY,
    contracts: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[list[PlannedCall], list[dict[str, Any]]]:
    """Rewrite the observed calls following the signals; returns the plan and what was applied."""

    contracts = contracts or {}
    unknown = sorted(set(apply) - KNOWN_TRANSFORMS)
    if unknown:
        from greenapi.errors import InputError

        raise InputError(
            f"Unknown simulation.apply entries: {', '.join(unknown)}.",
            fix=f"Use entries among {', '.join(sorted(KNOWN_TRANSFORMS))}.",
        )
    planned = [copy.deepcopy(call) for call in calls]
    applied: list[dict[str, Any]] = []
    by_kind: dict[str, list[Mapping[str, Any]]] = {}
    for signal in signals:
        by_kind.setdefault(signal["kind"], []).append(signal)

    def matches(call: PlannedCall, signal: Mapping[str, Any]) -> bool:
        evidence = signal.get("evidence", {})
        return evidence.get("service") == call.service and evidence.get("operation") == call.operation

    if "dedupe" in apply:
        for signal in by_kind.get("duplicate_call", []):
            seen: set[tuple] = set()
            kept = []
            removed = 0
            for call in planned:
                key = (call.service, call.operation, json.dumps(call.parameters, sort_keys=True), json.dumps(call.body, sort_keys=True))
                if matches(call, signal) and key in seen:
                    removed += 1
                    continue
                seen.add(key)
                kept.append(call)
            planned = kept
            if removed:
                applied.append({"transform": "dedupe", "signal": signal["id"], "removed_calls": removed})

    if "events" in apply:
        for signal in by_kind.get("polling", []):
            evidence = signal.get("evidence", {})
            if evidence.get("side") != "orchestrator":
                continue
            group = [call for call in planned if matches(call, signal)]
            if len(group) > 1:
                for call in group[:-1]:
                    planned.remove(call)
                group[-1].replaces = [f"poll-{index}" for index in range(1, len(group))]
                applied.append({"transform": "events", "signal": signal["id"], "removed_calls": len(group) - 1})

    if "batch" in apply:
        for signal in by_kind.get("n_plus_one", []):
            group = [call for call in planned if matches(call, signal)]
            if len(group) < 2:
                continue
            parameters = signal["recommendation"]["parameters"]
            method, _, path = str(parameters.get("batch_operation") or "POST /batch").partition(" ")
            contract = contracts.get(group[0].service)
            batch_operation = find_operation(contract, method, path) if contract else None
            name = parameters.get("parameter")
            ids = [next((p["value"] for p in call.parameters if p["name"] == name), None) for call in group]
            body = request_example(contract, batch_operation) if (contract and batch_operation) else None
            if body is None:
                body = {"ids": ids}
            batch = PlannedCall(
                service=group[0].service,
                method=method.upper(),
                path=path,
                operation_id=batch_operation.operation_id if batch_operation is not None else None,
                body=body,
                origin={"step": group[0].origin.get("step"), "position": group[0].origin.get("position")},
                replaces=[f"c{call.origin.get('position', 0):02d}" for call in group],
                value_sources=["contract-example" if batch_operation is not None else "synthetic"],
            )
            index = planned.index(group[0])
            for call in group:
                planned.remove(call)
            planned.insert(index, batch)
            applied.append({"transform": "batch", "signal": signal["id"], "removed_calls": len(group) - 1, "operation": batch.operation})

    if "fields" in apply:
        for signal in by_kind.get("over_fetching", []):
            names = signal["recommendation"]["parameters"].get("fields") or []
            touched = 0
            for call in planned:
                if matches(call, signal) and names:
                    call.parameters = [p for p in call.parameters if p["name"] != "fields"]
                    call.parameters.append({"name": "fields", "in": "query", "value": ",".join(names)})
                    touched += 1
            if touched:
                applied.append({"transform": "fields", "signal": signal["id"], "calls": touched, "fields": list(names)})

    if "compression" in apply:
        for signal in by_kind.get("uncompressed_exchange", []):
            if signal.get("evidence", {}).get("side") != "client":
                continue
            touched = 0
            for call in planned:
                if matches(call, signal):
                    call.headers["Accept-Encoding"] = "gzip"
                    touched += 1
            if touched:
                applied.append({"transform": "compression", "signal": signal["id"], "calls": touched})

    if "conditional_get" in apply:
        for signal in by_kind.get("uncached_exchange", []):
            if signal.get("evidence", {}).get("side") != "client":
                continue
            touched = 0
            for call in planned:
                if matches(call, signal):
                    call.conditional = True
                    call.headers["If-None-Match"] = example_etag(contracts.get(call.service), call)
                    touched += 1
            if touched:
                applied.append({"transform": "conditional_get", "signal": signal["id"], "calls": touched})
    return planned, applied


def example_etag(contract: Mapping[str, Any] | None, call: PlannedCall) -> str:
    """The ETag a warm client would hold: the contract's example, else the variant's."""

    operation = find_operation(contract, call.method, call.path) if contract else None
    if operation is not None and contract is not None:
        response = resolve(contract, (operation.responses or {}).get("200") or {})
        header = resolve(contract, (response.get("headers") or {}).get("ETag") or {})
        found, value = _first_example(contract, header)
        if found and value:
            return str(value)
    return variant_etag({"service": call.service, "path": call.path, "parameters": call.parameters})


def variant_etag(seed: Any) -> str:
    return 'W/"' + hashlib.sha256(json.dumps(seed, sort_keys=True, default=str).encode()).hexdigest()[:16] + '"'


# -- documents ---------------------------------------------------------------------------------
def _operation_ref(call: PlannedCall) -> dict[str, str]:
    if call.operation_id:
        return {"operationId": f"$sourceDescriptions.{call.service}.{call.operation_id}"}
    pointer = "/paths/" + json_pointer_escape(call.path) + "/" + call.method.lower()
    return {"operationPath": "{$sourceDescriptions." + call.service + ".url}#" + pointer}


def plan_document(
    journey_id: str,
    calls: Sequence[PlannedCall],
    *,
    kind: str,
    sources: Mapping[str, str],
    run_id: str | None = None,
) -> dict[str, Any]:
    """An Arazzo 1.0.1 call plan; ``sources`` maps each dependency to its contract file."""

    services = sorted({call.service for call in calls})
    steps = []
    for index, call in enumerate(calls, start=1):
        step: dict[str, Any] = {
            "stepId": f"c{index:02d}-{call.service}-{re.sub(r'[^A-Za-z0-9]+', '-', call.operation_id or call.path).strip('-')}",
            **_operation_ref(call),
        }
        parameters = [dict(parameter) for parameter in call.parameters]
        parameters.extend({"name": name, "in": "header", "value": value} for name, value in sorted(call.headers.items()))
        if parameters:
            step["parameters"] = parameters
        if call.body is not None:
            step["requestBody"] = {"contentType": "application/json", "payload": call.body}
        step["successCriteria"] = [{"condition": "$statusCode < 400"}]
        extension: dict[str, Any] = {"service": call.service, "observed_step": call.origin.get("step"), "values": call.value_sources}
        if call.replaces:
            extension["replaces"] = call.replaces
        if call.conditional:
            extension["conditional"] = True
        step["x-greenapi-plan"] = extension
        steps.append(step)
    title = f"{journey_id} {kind} call plan"
    description = (
        f"Dependency calls of journey {journey_id} "
        + ("as observed" if kind == "baseline" else "after the recommended changes")
        + (f" in run {run_id}" if run_id else "")
        + ". Generated by greenapi; parameter values are synthetic inputs or contract examples, never captured values."
    )
    return {
        "arazzo": EMITTED_VERSION,
        "info": {"title": title, "version": "1.0.0", "description": description},
        "sourceDescriptions": [{"name": name, "url": sources[name], "type": "openapi"} for name in services if name in sources],
        "workflows": [{"workflowId": f"{journey_id}-{kind}", "summary": title, "steps": steps}],
        "x-greenapi": {"kind": kind, "journey": journey_id, "generated": True},
    }


# -- variant contracts -------------------------------------------------------------------------
def variant_version(template: str, version: str) -> str:
    return template.replace("{version}", version) if "{version}" in template else template


def _filter_fields(value: Any, names: Sequence[str]) -> Any:
    if isinstance(value, list):
        return [_filter_fields(item, names) for item in value]
    if not isinstance(value, Mapping):
        return value
    kept: dict[str, Any] = {}
    for name in names:
        head, _, rest = name.partition(".")
        if head in value:
            kept[head] = _filter_fields(value[head], [rest]) if rest else value[head]
    return kept


def _response_examples(document: Mapping[str, Any], operation_node: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    response = resolve(document, (operation_node.get("responses") or {}).get("200") or {})
    found = []
    for media in (response.get("content") or {}).values():
        media = resolve(document, media)
        for name, example in (media.get("examples") or {}).items():
            found.append((name, resolve(document, example)))
    return found


def build_variant(
    bundled: Mapping[str, Any],
    *,
    service: str,
    signals: Sequence[Mapping[str, Any]],
    version_template: str,
    source_file: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The patched contract and its OpenAPI Overlay for one dependency."""

    document = copy.deepcopy(dict(bundled))
    title, version = info(document)
    new_version = variant_version(version_template, version)
    actions: list[dict[str, Any]] = [{"target": "$.info", "update": {"version": new_version}}]
    document.setdefault("info", {})["version"] = new_version
    paths = document.setdefault("paths", {})

    for signal in signals:
        evidence = signal.get("evidence", {})
        if evidence.get("service") != service:
            continue
        method, _, path = str(evidence.get("operation", "")).partition(" ")
        node = (paths.get(path) or {}).get(method.lower())
        if not isinstance(node, dict):
            continue
        target = f"$.paths['{path}'].{method.lower()}"
        if signal["kind"] == "over_fetching":
            names = signal["recommendation"]["parameters"].get("fields") or []
            if not names:
                continue
            joined = ",".join(names)
            examples = _response_examples(document, node)
            parameter = {
                "name": "fields",
                "in": "query",
                "required": False,
                "description": "Comma-separated list of the fields to return (DE08).",
                "schema": {"type": "string"},
            }
            if examples:
                parameter["examples"] = {name: {"value": joined} for name, _ in examples}
            node.setdefault("parameters", [])
            node["parameters"] = [p for p in node["parameters"] if resolve(document, p).get("name") != "fields"] + [parameter]
            for name, example in examples:
                if isinstance(example, dict) and "value" in example:
                    example["value"] = _filter_fields(example["value"], names)
            actions.append({"target": f"{target}.parameters", "update": [parameter], "description": "Add the fields parameter."})
            if examples:
                actions.append({"target": f"{target}.responses['200']", "description": f"Return only {joined} when fields is set.", "update": {"x-greenapi-fields": names}})
        elif signal["kind"] in ("uncached_exchange", "duplicate_call"):
            response = node.setdefault("responses", {}).setdefault("200", {"description": "OK"})
            response = resolve(document, response)
            headers = response.setdefault("headers", {})
            if "ETag" not in headers:
                examples = {name: {"value": variant_etag([service, path, name])} for name, _ in _response_examples(document, node)}
                header: dict[str, Any] = {"description": "Entity tag for conditional requests (DE03).", "schema": {"type": "string"}}
                if examples:
                    header["examples"] = examples
                headers["ETag"] = header
                actions.append({"target": f"{target}.responses['200'].headers", "update": {"ETag": header}})
        elif signal["kind"] == "n_plus_one":
            parameters = signal["recommendation"]["parameters"]
            batch_method, _, batch_path = str(parameters.get("batch_operation") or "").partition(" ")
            if batch_path and isinstance(paths.get(batch_path), Mapping) and batch_method.lower() in paths[batch_path]:
                continue
            ids = parameters.get("ids") or [example for _name, example in _path_examples(document, node, parameters.get("parameter"))]
            items = [example.get("value") for _name, example in _response_examples(document, node)]
            operation_id = (node.get("operationId") or f"{method.lower()}{re.sub(r'[^A-Za-z0-9]', '', path.title())}") + "Batch"
            batch_node = {
                "operationId": operation_id,
                "summary": f"Batch variant of {method.upper()} {path} (US05).",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}}},
                            "examples": {"batch": {"value": {"ids": ids}}},
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "One item per requested id.",
                        "content": {"application/json": {"schema": {"type": "array", "items": {}}, "examples": {"batch": {"value": items}}}},
                    }
                },
            }
            path_key = batch_path or path.rsplit("/", 1)[0] + "/batch"
            paths.setdefault(path_key, {})[(batch_method or "POST").lower()] = batch_node
            actions.append({"target": "$.paths", "update": {path_key: {(batch_method or "POST").lower(): batch_node}}, "description": "Add the batch operation."})
    overlay = {
        "overlay": "1.0.0",
        "info": {"title": f"{title} optimised variant ({service})", "version": "1.0.0"},
        "extends": source_file,
        "actions": actions,
    }
    return document, overlay


def _path_examples(document: Mapping[str, Any], node: Mapping[str, Any], name: str | None) -> list[tuple[str, Any]]:
    if not name:
        return []
    for parameter in node.get("parameters") or []:
        parameter = resolve(document, parameter)
        if parameter.get("name") == name:
            examples = parameter.get("examples") or {}
            return [(key, resolve(document, value).get("value")) for key, value in examples.items() if isinstance(resolve(document, value), Mapping)]
    return []


def services_with_variants(signals: Sequence[Mapping[str, Any]]) -> list[str]:
    relevant = {"n_plus_one", "over_fetching", "uncached_exchange", "duplicate_call"}
    return sorted({signal["evidence"].get("service") for signal in signals if signal["kind"] in relevant and signal["evidence"].get("service")})
