from __future__ import annotations

import difflib
import re
from typing import Any, Mapping


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def validate_schema(
    instance: Any,
    schema: Mapping[str, Any],
    location: str = "$",
) -> list[str]:
    errors: list[str] = []
    expected_types = schema.get("type")
    if expected_types is not None:
        allowed_types = (
            [expected_types] if isinstance(expected_types, str) else expected_types
        )
        if not any(_type_matches(instance, item) for item in allowed_types):
            errors.append(f"{location} must be of type {' or '.join(allowed_types)}")
            return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{location} must be one of {schema['enum']!r}")
    if "pattern" in schema and isinstance(instance, str):
        if re.search(schema["pattern"], instance) is None:
            errors.append(f"{location} does not match pattern {schema['pattern']!r}")

    if isinstance(instance, dict):
        properties = schema.get("properties", {})
        for required in schema.get("required", []):
            if required not in instance:
                errors.append(f"{location}.{required} is required")
        for key, value in instance.items():
            child_schema = properties.get(key)
            if child_schema is None:
                additional = schema.get("additionalProperties", True)
                if additional is False:
                    suggestion = difflib.get_close_matches(
                        key, properties.keys(), n=1, cutoff=0.6
                    )
                    hint = f"; did you mean {suggestion[0]!r}?" if suggestion else ""
                    errors.append(f"unknown key {location}.{key}{hint}")
                elif isinstance(additional, dict):
                    errors.extend(
                        validate_schema(value, additional, f"{location}.{key}")
                    )
            else:
                errors.extend(
                    validate_schema(value, child_schema, f"{location}.{key}")
                )
    elif isinstance(instance, list) and isinstance(schema.get("items"), dict):
        for index, value in enumerate(instance):
            errors.extend(
                validate_schema(value, schema["items"], f"{location}[{index}]")
            )
    return errors
