"""Arazzo workflows generated from recordings (P05-T02, PRM-06).

The external (ingress) calls of a recorded journey become an Arazzo 1.0.1
workflow. Data dependencies are inferred by comparing keyed hashes: a request
value equal to a value returned earlier becomes ``$steps.<id>.outputs.<name>``
with a confidence label; short or common values are never linked. Other
values become workflow inputs; their synthetic values (journey inputs,
contract examples) go to a separate inputs file, so the emitted Arazzo holds
only JSON pointers, parameter names and runtime expressions. Consecutive
repetitions (polling) collapse into one step that keeps the count and the
varying fields in ``x-greenapi-repeat``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from greenapi.arazzo.model import EMITTED_VERSION, REPEAT_EXTENSION
from greenapi.openapi import default_operation_id

CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}
COMMON_STRINGS = frozenset({"true", "false", "null", "yes", "no", "ok", "id", "eur", "usd", "fr", "en"})


@dataclass
class Link:
    step: str
    parameter: str
    source_step: str
    source_pointer: str
    output: str
    confidence: str

    def to_json(self) -> dict[str, str]:
        return {
            "step": self.step,
            "parameter": self.parameter,
            "from": f"$steps.{self.source_step}.outputs.{self.output}",
            "pointer": self.source_pointer,
            "confidence": self.confidence,
        }


@dataclass
class Generated:
    document: dict[str, Any]
    inputs: dict[str, Any]
    links: list[Link]
    warnings: list[str] = field(default_factory=list)
    openapi: dict[str, Any] | None = None


@dataclass
class _Call:
    entries: list[Mapping[str, Any]]

    @property
    def meta(self) -> Mapping[str, Any]:
        return self.entries[-1]["_greenapi"]

    @property
    def first(self) -> Mapping[str, Any]:
        return self.entries[0]["_greenapi"]

    @property
    def method(self) -> str:
        return str(self.entries[0]["request"]["method"]).upper()

    def signature(self) -> tuple[Any, ...]:
        meta = self.first
        return (
            self.method,
            meta.get("path_template"),
            tuple((p.get("name"), p.get("hash")) for p in meta.get("path_params") or []),
            tuple((q.get("name"), q.get("hash")) for q in meta.get("query_fields") or []),
            tuple((f.get("path"), f.get("hash")) for f in meta.get("request_fields") or []),
        )


def _ingress_calls(entries: Iterable[Mapping[str, Any]], run: str | None) -> list[_Call]:
    selected = []
    for entry in entries:
        meta = entry.get("_greenapi") or {}
        if meta.get("direction") != "ingress" or meta.get("refused"):
            continue
        if run is not None and meta.get("run") not in (None, run):
            continue
        selected.append(entry)
    selected.sort(key=lambda e: (e["_greenapi"].get("start_ms", 0), e["_greenapi"].get("seq", 0)))
    calls: list[_Call] = []
    for entry in selected:
        call = _Call([entry])
        if calls and calls[-1].signature() == call.signature():
            calls[-1].entries.append(entry)
        else:
            calls.append(call)
    return calls


def _name_from_pointer(pointer: str) -> str:
    tokens = [t for t in pointer.strip("/").split("/") if t]
    name = "_".join(tokens) or "body"
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def _normalise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _linkable(item: Mapping[str, Any], min_length: int) -> bool:
    if item.get("masked") or "hash" not in item:
        return False
    if item.get("type") in ("boolean", "null", "object"):
        return False
    size = int(item.get("size") or 0)
    if size < min_length:
        return False
    if item.get("type") == "number" and size <= 2:
        return False
    synthetic = item.get("synthetic")
    if isinstance(synthetic, str) and synthetic.lower() in COMMON_STRINGS:
        return False
    return True


def _resource_names(template: str | None) -> list[str]:
    """Literal path segments of an operation, singular and plural forms."""

    names: list[str] = []
    for segment in str(template or "").split("/"):
        if not segment or segment.startswith("{"):
            continue
        name = _normalise_name(segment)
        if name:
            names.extend({name, name[:-1] if name.endswith("s") and len(name) > 3 else name})
    return names


def _confidence(parameter: str, pointer: str, size: int, source_template: str | None = None) -> str:
    last = pointer.rstrip("/").rsplit("/", 1)[-1]
    if last.isdigit():
        parts = pointer.strip("/").split("/")
        last = parts[-2] if len(parts) >= 2 else last
    wanted, offered = _normalise_name(parameter), _normalise_name(last)
    shorter = min(len(wanted), len(offered))
    if offered and (wanted == offered or (shorter >= 3 and (wanted.endswith(offered) or offered.endswith(wanted)))):
        return "high"
    if offered in ("id", "uuid", "key") and wanted.endswith(offered) and len(wanted) > len(offered):
        # REST convention: the `id` returned by an operation on resource `devis`
        # is the `{devisId}` of the following calls.
        resource = wanted[: -len(offered)]
        if resource in _resource_names(source_template):
            return "high"
        return "medium"
    if size >= 8:
        return "medium"
    return "low"


def _skeleton(paths: Sequence[str]) -> Any:
    root: Any = None
    for pointer in paths:
        tokens = [t.replace("~1", "/").replace("~0", "~") for t in pointer.strip("/").split("/") if t != ""]
        if not tokens:
            continue
        if root is None:
            root = [] if tokens[0].isdigit() else {}
        node = root
        for position, token in enumerate(tokens):
            last = position == len(tokens) - 1
            following_is_index = not last and tokens[position + 1].isdigit()
            if isinstance(node, list):
                index = int(token)
                while len(node) <= index:
                    node.append(None)
                if last:
                    node[index] = None
                else:
                    if not isinstance(node[index], (dict, list)):
                        node[index] = [] if following_is_index else {}
                    node = node[index]
            else:
                if last:
                    node[token] = None
                else:
                    if not isinstance(node.get(token), (dict, list)):
                        node[token] = [] if following_is_index else {}
                    node = node[token]
    return root


def generate_workflow(
    entries: Sequence[Mapping[str, Any]],
    *,
    journey: str,
    source_name: str = "api",
    source_url: str | None = None,
    min_value_length: int = 4,
    min_link_confidence: str = "medium",
    run: str | None = None,
    title: str | None = None,
) -> Generated:
    calls = _ingress_calls(entries, run)
    warnings: list[str] = []
    if not calls:
        warnings.append(f"The recording of {journey!r} holds no external call; nothing to model.")
    produced: dict[str, tuple[str, str, int]] = {}
    outputs: dict[str, dict[str, str]] = {}
    inputs_schema: dict[str, dict[str, Any]] = {}
    input_values: dict[str, Any] = {}
    input_hashes: dict[str, str] = {}
    links: list[Link] = []
    steps: list[dict[str, Any]] = []
    used_ids: dict[str, int] = {}
    operations: dict[tuple[str, str], str] = {}
    step_templates: dict[str, str] = {}
    threshold = CONFIDENCE_ORDER.get(min_link_confidence, 1)

    def output_name(step_id: str, pointer: str) -> str:
        names = outputs.setdefault(step_id, {})
        for name, expression in names.items():
            if expression == f"$response.body#{pointer}":
                return name
        base = _name_from_pointer(pointer)
        name, counter = base, 2
        while name in names:
            name, counter = f"{base}_{counter}", counter + 1
        names[name] = f"$response.body#{pointer}"
        return name

    def input_for(name: str, item: Mapping[str, Any]) -> str:
        origin = str(item.get("origin") or "")
        if origin.startswith("inputs:") and "/" in origin:
            name = _name_from_pointer(origin.split("/", 1)[1])
        candidate, counter = name, 2
        while candidate in input_hashes and input_hashes[candidate] != item.get("hash"):
            candidate, counter = f"{name}_{counter}", counter + 1
        input_hashes[candidate] = str(item.get("hash"))
        schema_type = {"number": "number", "boolean": "boolean"}.get(str(item.get("type")), "string")
        inputs_schema.setdefault(candidate, {"type": schema_type})
        if item.get("masked"):
            inputs_schema[candidate]["x-greenapi-secret"] = True
        elif "synthetic" in item:
            input_values.setdefault(candidate, item["synthetic"])
        elif candidate not in input_values:
            warnings.append(
                f"Input {candidate!r} has no known synthetic value: add it to the journey inputs file."
            )
        return f"$inputs.{candidate}"

    def value_for(step_id: str, parameter: str, item: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        extras: dict[str, Any] = {}
        digest = item.get("hash")
        if digest in produced and _linkable(item, min_value_length):
            source_step, pointer, size = produced[digest]
            confidence = _confidence(parameter, pointer, size, step_templates.get(source_step))
            if CONFIDENCE_ORDER[confidence] >= threshold:
                name = output_name(source_step, pointer)
                links.append(Link(step_id, parameter, source_step, pointer, name, confidence))
                extras["x-greenapi-confidence"] = confidence
                return f"$steps.{source_step}.outputs.{name}", extras
            extras["x-greenapi-candidate"] = {
                "from": f"$steps.{source_step}.outputs.{_name_from_pointer(pointer)}",
                "confidence": confidence,
            }
        return input_for(_name_from_pointer(parameter), item), extras

    for call in calls:
        meta = call.first
        template = str(meta.get("path_template") or "/")
        operation_id = str(meta.get("operation") or default_operation_id(call.method, template))
        operations[(call.method, template)] = operation_id
        base_id = re.sub(r"[^A-Za-z0-9_\-]", "_", operation_id)
        used_ids[base_id] = used_ids.get(base_id, 0) + 1
        step_id = base_id if used_ids[base_id] == 1 else f"{base_id}-{used_ids[base_id]}"
        step_templates[step_id] = template
        step: dict[str, Any] = {
            "stepId": step_id,
            "operationId": f"$sourceDescriptions.{source_name}.{operation_id}",
        }
        parameters = []
        for item in meta.get("path_params") or []:
            value, extras = value_for(step_id, str(item["name"]), item)
            parameters.append({"name": item["name"], "in": "path", "value": value, **extras})
        for item in meta.get("query_fields") or []:
            value, extras = value_for(step_id, str(item["name"]), item)
            parameters.append({"name": item["name"], "in": "query", "value": value, **extras})
        if parameters:
            step["parameters"] = parameters
        request_fields = list(meta.get("request_fields") or [])
        if request_fields:
            replacements = []
            for item in request_fields:
                value, extras = value_for(step_id, str(item["path"]), item)
                replacements.append({"target": item["path"], "value": value, **extras})
            step["requestBody"] = {
                "contentType": str(meta.get("request_content_type") or "application/json").split(";")[0],
                "payload": _skeleton([str(item["path"]) for item in request_fields]),
                "replacements": replacements,
            }
        statuses = [int(e["response"]["status"]) for e in call.entries]
        if len(call.entries) > 1:
            varying = _varying_fields(call.entries)
            starts = [float(e["_greenapi"].get("start_ms", 0)) for e in call.entries]
            raw_interval = (starts[-1] - starts[0]) / (len(starts) - 1) if len(starts) > 1 else 0
            interval = int(round(raw_interval / 100.0) * 100)  # coarse, so repeated runs stay identical
            repeat: dict[str, Any] = {"count": len(call.entries), "varying": varying, "interval_ms": interval}
            until = _until(call.entries[-1], varying)
            step[REPEAT_EXTENSION] = repeat
            step["successCriteria"] = [{"condition": f"$statusCode == {statuses[-1]}"}]
            if until is not None:
                pointer, synthetic = until
                literal = synthetic if isinstance(synthetic, (int, float)) and not isinstance(synthetic, bool) else "'" + str(synthetic).replace("'", "\\'") + "'"
                step["successCriteria"].append({"condition": f"$response.body#{pointer} == {literal}"})
                step["onFailure"] = [{
                    "name": "poll", "type": "retry",
                    "retryAfter": round(interval / 1000.0, 3),
                    "retryLimit": max(len(call.entries) * 3, 5),
                }]
                repeat["until"] = pointer
        else:
            step["successCriteria"] = [{"condition": f"$statusCode == {statuses[-1]}"}]
        steps.append(step)
        for entry in call.entries:
            for item in entry["_greenapi"].get("response_fields") or []:
                digest = item.get("hash")
                if digest and digest not in produced and _linkable(item, min_value_length):
                    produced[digest] = (step_id, str(item["path"]), int(item.get("size") or 0))

    for step in steps:
        if step["stepId"] in outputs:
            step["outputs"] = dict(sorted(outputs[step["stepId"]].items()))

    workflow: dict[str, Any] = {
        "workflowId": re.sub(r"[^A-Za-z0-9_\-]", "_", journey),
        "summary": f"Journey {journey}, generated from a recording",
        "inputs": {"type": "object", "properties": dict(sorted(inputs_schema.items()))},
        "steps": steps,
    }
    if not inputs_schema:
        workflow.pop("inputs")
    document = {
        "arazzo": EMITTED_VERSION,
        "info": {
            "title": title or f"{journey} (generated by greenapi)",
            "version": "1.0.0",
            "description": (
                "Generated by greenapi from recorded traffic. Values are workflow inputs or links to earlier "
                "responses (runtime expressions); no captured value is stored. Links carry a confidence label."
            ),
        },
        "sourceDescriptions": [{"name": source_name, "url": source_url or f"{journey}.openapi.yaml", "type": "openapi"}],
        "workflows": [workflow],
        "x-greenapi": {
            "generated": True,
            "min_value_length": min_value_length,
            "min_link_confidence": min_link_confidence,
            "links": [link.to_json() for link in links],
        },
    }
    openapi = None if source_url else _minimal_openapi(journey, calls, operations)
    return Generated(document, dict(sorted(input_values.items())), links, warnings, openapi)


def _varying_fields(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    seen: dict[str, set[str]] = {}
    for entry in entries:
        for item in entry["_greenapi"].get("response_fields") or []:
            seen.setdefault(str(item["path"]), set()).add(str(item.get("hash")))
    return sorted(path for path, hashes in seen.items() if len(hashes) > 1)


def _until(entry: Mapping[str, Any], varying: Sequence[str]) -> tuple[str, Any] | None:
    for item in entry["_greenapi"].get("response_fields") or []:
        if item.get("path") in varying and "synthetic" in item:
            return str(item["path"]), item["synthetic"]
    return None


def _minimal_openapi(journey: str, calls: Sequence[_Call], operations: Mapping[tuple[str, str], str]) -> dict[str, Any]:
    """An OpenAPI skeleton built from recorded templates, when none is configured."""

    paths: dict[str, dict[str, Any]] = {}
    for call in calls:
        meta = call.first
        template = str(meta.get("path_template") or "/")
        operation: dict[str, Any] = {
            "operationId": operations[(call.method, template)],
            "responses": {str(call.entries[-1]["response"]["status"]): {"description": "Recorded response"}},
        }
        parameters = [
            {"name": p["name"], "in": "path", "required": True, "schema": {"type": "string"}}
            for p in meta.get("path_params") or []
        ] + [
            {"name": q["name"], "in": "query", "schema": {"type": "string"}}
            for q in meta.get("query_fields") or []
        ]
        if parameters:
            operation["parameters"] = parameters
        if meta.get("request_fields"):
            operation["requestBody"] = {"content": {str(meta.get("request_content_type") or "application/json").split(";")[0]: {}}}
        paths.setdefault(template, {})[call.method.lower()] = operation
    return {
        "openapi": "3.0.3",
        "info": {"title": f"{journey} (recorded operations)", "version": "0.0.0"},
        "paths": dict(sorted(paths.items())),
    }
