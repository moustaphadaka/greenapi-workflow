"""Arazzo documents: loading, validation and operation resolution (P05-T01).

Arazzo 1.0.x is supported with the 1.1.0 step additions ``dependsOn`` and
``timeout`` (milliseconds). Refused constructs fail with exit 5 and name the
construct: Arazzo or AsyncAPI source descriptions, cross-document workflow
references, JSONPath and XPath criteria.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

from greenapi.errors import InputError
from greenapi.openapi import HTTP_METHODS, Operation, load_document, operations, resolve as resolve_ref
from greenapi.safety import SafetyPolicy

SUPPORTED_VERSION = re.compile(r"^1\.(0\.\d+|1\.0)$")
EMITTED_VERSION = "1.0.1"
STREAM_EXTENSION = "x-greenapi-stream"
REPEAT_EXTENSION = "x-greenapi-repeat"


@dataclass(frozen=True)
class ResolvedOperation:
    source: str
    method: str
    path: str
    operation_id: str


@dataclass
class Source:
    name: str
    url: str
    type: str
    location: str
    document: dict[str, Any]
    operations: list[Operation] = field(default_factory=list)


@dataclass
class ArazzoDocument:
    version: str
    data: dict[str, Any]
    path: Path | None
    sources: dict[str, Source]

    @property
    def workflows(self) -> list[dict[str, Any]]:
        return list(self.data.get("workflows") or [])

    @property
    def components(self) -> dict[str, Any]:
        return dict(self.data.get("components") or {})

    def workflow(self, workflow_id: str | None = None) -> dict[str, Any]:
        workflows = self.workflows
        if workflow_id is None:
            if not workflows:
                raise InputError("The Arazzo document has no workflow.")
            return workflows[0]
        for workflow in workflows:
            if workflow.get("workflowId") == workflow_id:
                return workflow
        raise InputError(f"Workflow {workflow_id!r} is not in the Arazzo document.")

    def resolve_operation(self, step: Mapping[str, Any]) -> ResolvedOperation:
        if "operationPath" in step:
            return self._by_path(str(step["operationPath"]), step)
        if "operationId" not in step:
            raise InputError(f"Step {step.get('stepId')!r} has neither operationId nor operationPath.")
        reference = str(step["operationId"])
        source_name: str | None = None
        operation_id = reference
        match = re.fullmatch(r"\$sourceDescriptions\.([A-Za-z0-9_\-]+)\.(.+)", reference)
        if match:
            source_name, operation_id = match.group(1), match.group(2)
        elif "." in reference and reference.split(".", 1)[0] in self.sources:
            source_name, operation_id = reference.split(".", 1)
        candidates = [self.sources[source_name]] if source_name else list(self.sources.values())
        found = [
            ResolvedOperation(source.name, op.method, op.path, op.operation_id)
            for source in candidates
            for op in source.operations
            if op.operation_id == operation_id
        ]
        if not found:
            raise InputError(f"Step {step.get('stepId')!r}: operation {reference!r} is not in the source descriptions.")
        if len(found) > 1:
            raise InputError(
                f"Step {step.get('stepId')!r}: operation {reference!r} is ambiguous; "
                "qualify it as $sourceDescriptions.<name>.<operationId>."
            )
        return found[0]

    def _by_path(self, reference: str, step: Mapping[str, Any]) -> ResolvedOperation:
        match = re.fullmatch(r"\{\$sourceDescriptions\.([A-Za-z0-9_\-]+)\.url\}#(.+)", reference)
        if not match or match.group(1) not in self.sources:
            raise InputError(f"Step {step.get('stepId')!r}: unsupported operationPath {reference!r}.")
        source = self.sources[match.group(1)]
        tokens = [t.replace("~1", "/").replace("~0", "~") for t in match.group(2).lstrip("/").split("/")]
        if len(tokens) != 3 or tokens[0] != "paths" or tokens[2] not in HTTP_METHODS:
            raise InputError(f"Step {step.get('stepId')!r}: operationPath must point to #/paths/<path>/<method>.")
        path, method = tokens[1], tokens[2].upper()
        for op in source.operations:
            if op.path == path and op.method == method:
                return ResolvedOperation(source.name, method, path, op.operation_id)
        raise InputError(f"Step {step.get('stepId')!r}: {method} {path} is not in source {source.name!r}.")


def _fetch_remote(url: str, policy: SafetyPolicy) -> dict[str, Any]:
    policy.check_url(url, "GET", purpose=f"fetching source description {url}")
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            text = response.read().decode("utf-8")
    except (OSError, urllib.error.URLError) as error:
        raise InputError(f"Cannot fetch source description {url}: {error}") from error
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        raise InputError(f"Source description {url} is not an OpenAPI document.")
    return document


def _check_constructs(data: Mapping[str, Any]) -> None:
    for workflow in data.get("workflows") or []:
        for step in workflow.get("steps") or []:
            target = step.get("workflowId")
            if isinstance(target, str) and target.startswith("$sourceDescriptions."):
                raise InputError(f"Step {step.get('stepId')!r}: workflows from other Arazzo documents are not supported.")
            for key in ("successCriteria",):
                for criterion in step.get(key) or []:
                    kind = criterion.get("type", "simple") if isinstance(criterion, Mapping) else "simple"
                    kind = kind.get("type") if isinstance(kind, Mapping) else kind
                    if kind not in (None, "simple", "regex"):
                        raise InputError(f"Step {step.get('stepId')!r}: criterion type {kind!r} is not supported (simple, regex).")


def validate(data: Mapping[str, Any]) -> list[str]:
    problems = []
    version = str(data.get("arazzo", ""))
    if not SUPPORTED_VERSION.match(version):
        problems.append(f"arazzo version {version or '(missing)'} is not supported (1.0.x or 1.1.0)")
    if not isinstance(data.get("info"), Mapping):
        problems.append("info is required")
    if not data.get("sourceDescriptions"):
        problems.append("sourceDescriptions must list at least one source")
    workflows = data.get("workflows")
    if not isinstance(workflows, list) or not workflows:
        problems.append("workflows must list at least one workflow")
        return problems
    seen_workflows = set()
    for workflow in workflows:
        workflow_id = workflow.get("workflowId")
        if not workflow_id:
            problems.append("a workflow has no workflowId")
            continue
        if workflow_id in seen_workflows:
            problems.append(f"workflowId {workflow_id!r} is duplicated")
        seen_workflows.add(workflow_id)
        steps = workflow.get("steps")
        if not isinstance(steps, list) or not steps:
            problems.append(f"workflow {workflow_id!r} has no steps")
            continue
        step_ids = [step.get("stepId") for step in steps]
        for step in steps:
            step_id = step.get("stepId")
            if not step_id or not re.fullmatch(r"[A-Za-z0-9_\-]+", str(step_id)):
                problems.append(f"workflow {workflow_id!r}: invalid stepId {step_id!r}")
            targets = [key for key in ("operationId", "operationPath", "workflowId") if key in step]
            if len(targets) != 1:
                problems.append(f"step {step_id!r}: exactly one of operationId, operationPath or workflowId is required")
            for dependency in step.get("dependsOn") or []:
                if dependency not in step_ids:
                    problems.append(f"step {step_id!r}: dependsOn {dependency!r} is not a step of {workflow_id!r}")
            timeout = step.get("timeout")
            if timeout is not None and (not isinstance(timeout, int) or timeout < 0):
                problems.append(f"step {step_id!r}: timeout must be a non-negative integer of milliseconds")
            for action in [*(step.get("onSuccess") or []), *(step.get("onFailure") or [])]:
                if "reference" in action:
                    continue
                if action.get("type") not in ("end", "goto", "retry"):
                    problems.append(f"step {step_id!r}: action type {action.get('type')!r} is not end, goto or retry")
                if action.get("type") == "goto" and action.get("stepId") and action["stepId"] not in step_ids:
                    problems.append(f"step {step_id!r}: goto target {action['stepId']!r} does not exist")
        if len(set(step_ids)) != len(step_ids):
            problems.append(f"workflow {workflow_id!r} has duplicate stepIds")
        for dependency in workflow.get("dependsOn") or []:
            if dependency not in {w.get("workflowId") for w in workflows}:
                problems.append(f"workflow {workflow_id!r}: dependsOn {dependency!r} is not a workflow of this document")
    return problems


def load_arazzo(
    path: Path | str,
    *,
    policy: SafetyPolicy | None = None,
    sources_override: Mapping[str, dict[str, Any]] | None = None,
) -> ArazzoDocument:
    location = Path(path)
    data = load_document(location)
    return build_document(data, base=location, policy=policy, sources_override=sources_override)


def build_document(
    data: dict[str, Any],
    *,
    base: Path | None = None,
    policy: SafetyPolicy | None = None,
    sources_override: Mapping[str, dict[str, Any]] | None = None,
) -> ArazzoDocument:
    problems = validate(data)
    if problems:
        raise InputError("Invalid Arazzo document" + (f" {base}" if base else "") + ":\n  - " + "\n  - ".join(problems))
    _check_constructs(data)
    policy = policy or SafetyPolicy()
    sources: dict[str, Source] = {}
    for description in data.get("sourceDescriptions") or []:
        name, url = str(description.get("name")), str(description.get("url"))
        kind = str(description.get("type") or "openapi")
        if kind != "openapi":
            raise InputError(f"Source description {name!r} of type {kind!r} is not supported (openapi only).")
        if sources_override and name in sources_override:
            document, where = sources_override[name], f"override:{name}"
        elif "://" in url:
            document, where = _fetch_remote(url, policy), url
        else:
            file = (base.parent if base else Path.cwd()) / url
            document, where = load_document(file), str(file)
        sources[name] = Source(name, url, kind, where, document, operations(document))
    return ArazzoDocument(str(data["arazzo"]), data, base, sources)


def resolve_components(document: ArazzoDocument, items: list[Any] | None, kind: str) -> list[dict[str, Any]]:
    """Expand ``{reference: $components.<kind>.<name>, value?}`` entries."""

    resolved = []
    components = document.components.get(kind) or {}
    for item in items or []:
        if isinstance(item, Mapping) and "reference" in item:
            match = re.fullmatch(rf"\$components\.{kind}\.(.+)", str(item["reference"]))
            if not match or match.group(1) not in components:
                raise InputError(f"Unresolvable reference {item['reference']!r}")
            merged = dict(components[match.group(1)])
            if "value" in item:
                merged["value"] = item["value"]
            resolved.append(merged)
        elif isinstance(item, Mapping):
            resolved.append(dict(item))
    return resolved


def server_url(source: Source) -> str | None:
    servers = source.document.get("servers") or []
    if servers and isinstance(servers[0], Mapping) and servers[0].get("url"):
        return str(servers[0]["url"])
    return None


def operation_details(source: Source, resolved: ResolvedOperation) -> Mapping[str, Any]:
    item = resolve_ref(source.document, (source.document.get("paths") or {}).get(resolved.path) or {})
    return (item or {}).get(resolved.method.lower()) or {}
