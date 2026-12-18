"""Small OpenAPI helpers: loading, operations, path templates, example values.

Only local ``$ref`` pointers are followed; the tool never fetches remote
references (NFR-007).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping

import yaml

from greenapi.errors import InputError
from greenapi.safety import json_pointer_escape

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


@dataclass(frozen=True)
class Operation:
    method: str
    path: str
    operation_id: str
    summary: str
    parameters: tuple[Mapping[str, Any], ...]
    request_body: Mapping[str, Any] | None
    responses: Mapping[str, Any]
    explicit_id: bool


def load_document(path: Path | str) -> dict[str, Any]:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as error:
        raise InputError(f"Cannot read {source}: {error}") from error
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise InputError(f"{source} is not valid YAML or JSON: {error}") from error
    if not isinstance(document, dict):
        raise InputError(f"{source} does not contain an object at its root.")
    return document


def dump_document(document: Mapping[str, Any], path: Path | str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".json":
        target.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        target.write_text(
            yaml.safe_dump(dict(document), sort_keys=False, allow_unicode=True), encoding="utf-8"
        )


def info(document: Mapping[str, Any]) -> tuple[str, str]:
    block = document.get("info") or {}
    return str(block.get("title") or "api"), str(block.get("version") or "1.0.0")


def resolve(document: Mapping[str, Any], node: Any, *, depth: int = 0) -> Any:
    """Follow a local ``$ref`` (``#/components/...``), up to a small depth."""

    while isinstance(node, Mapping) and isinstance(node.get("$ref"), str) and depth < 16:
        reference = node["$ref"]
        if not reference.startswith("#/"):
            return node
        current: Any = document
        for token in reference[2:].split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if not isinstance(current, Mapping) or token not in current:
                return node
            current = current[token]
        node = current
        depth += 1
    return node


def default_operation_id(method: str, path: str) -> str:
    parts = [method.lower()]
    for segment in path.strip("/").split("/"):
        if not segment:
            continue
        if segment.startswith("{") and segment.endswith("}"):
            parts.append("By" + segment[1:-1][:1].upper() + segment[1:-1][1:])
        else:
            cleaned = "".join(ch if ch.isalnum() else " " for ch in segment).title().replace(" ", "")
            parts.append(cleaned)
    return "".join(parts) or method.lower()


def operations(document: Mapping[str, Any] | None) -> list[Operation]:
    if not isinstance(document, Mapping):
        return []
    found: list[Operation] = []
    for path, item in (document.get("paths") or {}).items():
        item = resolve(document, item)
        if not isinstance(item, Mapping):
            continue
        shared = [resolve(document, p) for p in item.get("parameters") or []]
        for method in HTTP_METHODS:
            operation = item.get(method)
            if not isinstance(operation, Mapping):
                continue
            own = [resolve(document, p) for p in operation.get("parameters") or []]
            merged: dict[tuple[str, str], Mapping[str, Any]] = {}
            for parameter in [*shared, *own]:
                if isinstance(parameter, Mapping):
                    merged[(str(parameter.get("name")), str(parameter.get("in")))] = parameter
            explicit = isinstance(operation.get("operationId"), str)
            found.append(
                Operation(
                    method=method.upper(),
                    path=str(path),
                    operation_id=str(operation["operationId"]) if explicit else default_operation_id(method, path),
                    summary=str(operation.get("summary") or ""),
                    parameters=tuple(merged.values()),
                    request_body=resolve(document, operation.get("requestBody")),
                    responses=operation.get("responses") or {},
                    explicit_id=explicit,
                )
            )
    return found


def operation_index(document: Mapping[str, Any] | None) -> dict[tuple[str, str], str]:
    return {(op.method, op.path): op.operation_id for op in operations(document)}


def example_values(document: Mapping[str, Any], origin: str) -> Iterator[tuple[Any, str]]:
    """Every ``example``, ``examples`` value, ``enum`` member and ``default``."""

    def walk(node: Any, pointer: str) -> Iterator[tuple[Any, str]]:
        if isinstance(node, Mapping):
            for key, child in node.items():
                child_pointer = f"{pointer}/{json_pointer_escape(str(key))}"
                if key == "example":
                    yield child, f"{origin}#{child_pointer}"
                elif key == "examples" and isinstance(child, Mapping):
                    for name, example in child.items():
                        value = example.get("value") if isinstance(example, Mapping) else example
                        yield value, f"{origin}#{child_pointer}/{json_pointer_escape(str(name))}"
                elif key == "examples" and isinstance(child, list):
                    for index, value in enumerate(child):
                        yield value, f"{origin}#{child_pointer}/{index}"
                elif key == "enum" and isinstance(child, list):
                    for index, value in enumerate(child):
                        yield value, f"{origin}#{child_pointer}/{index}"
                elif key == "default" and not isinstance(child, (Mapping, list)):
                    yield child, f"{origin}#{child_pointer}"
                if key not in ("example",):
                    yield from walk(child, child_pointer)
        elif isinstance(node, list):
            for index, child in enumerate(node):
                yield from walk(child, f"{pointer}/{index}")

    yield from walk(document, "")
