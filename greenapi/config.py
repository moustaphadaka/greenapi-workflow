from __future__ import annotations

import copy
import difflib
import json
import os
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

SCHEMA_PATH = files("greenapi.resources").joinpath("greenapi.schema.json")
PROFILES: dict[str, dict[str, Any]] = {
    "local": {},
    "demo": {"report": {"lang": "fr"}},
    "ci": {"ci": {"strict": True}},
    "lab": {"safety": {"keep_recordings": True}},
}
PATH_KEYS = frozenset(
    {"openapi", "contract", "arazzo", "inputs", "har", "dir", "baseline"}
)
ENV_PREFIX = "GREENAPI_"

DEFAULTS: dict[str, Any] = {
    "version": 1,
    "profile": "local",
    "project": {"name": "greenapi-project"},
    "target": {
        "url": "http://127.0.0.1:8081",
        "openapi": None,
        "java_agent": True,
        "auth": {"bearer_env": None},
        "start": {
            "command": None,
            "env": {},
            "health": "/actuator/health",
            "timeout_s": 90,
        },
    },
    "dependencies": [],
    "journeys": [],
    "record": {"source": "auto", "command": None, "har": None, "timeout_s": 120},
    "stages": {
        "endpoints": True,
        "record": True,
        "mock": True,
        "model": True,
        "replay": True,
        "analyze": True,
        "simulate": True,
        "gate": True,
    },
    "endpoints": {"min_score": None, "repeat": 3},
    "services": {
        "runtime": "auto",
        "microcks": {"mode": "auto", "url": None, "allow_import_on_named": False},
        "collector": {"mode": "auto"},
        "ports": {},
    },
    "analysis": {"min_confidence": "high", "signals": {}},
    "methodology": {
        "network_kwh_per_gb": {},
        "server_power_w": {},
        "carbon_intensity_g_per_kwh": {},
        "mock_wh_per_call": 0,
    },
    "budgets": {},
    "simulation": {
        "variant_version": "{version}-optimised",
        "apply": ["batch", "fields", "dedupe", "compression", "conditional_get"],
    },
    "report": {"dir": "reports/greenapi", "lang": "fr", "open": False, "keep_runs": 20},
    "safety": {
        "allow_hosts": ["127.0.0.1", "localhost"],
        "allow_writes": False,
        "capture_bodies": False,
        "keep_recordings": False,
        "bind": "127.0.0.1",
        "secret_headers": [],
        "secret_fields": [],
    },
    "ci": {"strict": True, "baseline": None, "allow_no_baseline": False},
    "plugins": [],
}


class ConfigError(ValueError):
    """Raised when a GreenAPI configuration is invalid."""


@dataclass(frozen=True)
class LoadedConfig:
    values: dict[str, Any]
    origins: dict[str, str]
    path: Path

    def redacted(self) -> dict[str, Any]:
        return redact(self.values)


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


def _validate(instance: Any, schema: Mapping[str, Any], location: str) -> list[str]:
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
                    errors.extend(_validate(value, additional, f"{location}.{key}"))
            else:
                errors.extend(_validate(value, child_schema, f"{location}.{key}"))
    elif isinstance(instance, list) and isinstance(schema.get("items"), dict):
        for index, value in enumerate(instance):
            errors.extend(_validate(value, schema["items"], f"{location}[{index}]"))
    return errors


def validate_config(values: Mapping[str, Any]) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = _validate(values, schema, "$")
    if errors:
        raise ConfigError("\n".join(errors))


def _set_path(target: dict[str, Any], dotted_path: str, value: Any) -> None:
    keys = dotted_path.split(".")
    if not all(keys):
        raise ConfigError(f"Invalid configuration path: {dotted_path!r}")
    current = target
    for key in keys[:-1]:
        child = current.get(key)
        if not isinstance(child, dict):
            child = {}
            current[key] = child
        current = child
    current[keys[-1]] = value


def _set_origin(origins: dict[str, str], path: str, value: Any, origin: str) -> None:
    if isinstance(value, dict) and value:
        for key, child in value.items():
            _set_origin(origins, f"{path}.{key}" if path else key, child, origin)
    else:
        origins[path] = origin


def _merge(
    target: dict[str, Any],
    overlay: Mapping[str, Any],
    origins: dict[str, str],
    origin: str,
    prefix: str = "",
) -> None:
    for key, value in overlay.items():
        path = f"{prefix}.{key}" if prefix else key
        existing = target.get(key)
        if isinstance(existing, dict) and isinstance(value, Mapping):
            _merge(existing, value, origins, origin, path)
        else:
            target[key] = copy.deepcopy(value)
            _set_origin(origins, path, value, origin)


def _apply_set(
    target: dict[str, Any], origins: dict[str, str], expression: str
) -> None:
    path, separator, raw_value = expression.partition("=")
    if not separator or not path:
        raise ConfigError(f"Expected KEY=VALUE for --set, got {expression!r}")
    try:
        value = yaml.safe_load(raw_value)
    except yaml.YAMLError as error:
        raise ConfigError(f"Invalid value in --set {expression!r}: {error}") from error
    normalized_path = ".".join(part.lower() for part in path.split("."))
    _set_path(target, normalized_path, value)
    _set_origin(origins, normalized_path, value, "--set")


def _environment_overrides(
    environment: Mapping[str, str],
) -> list[tuple[str, str, Any]]:
    overrides: list[tuple[str, str, Any]] = []
    for name, raw_value in sorted(environment.items()):
        if not name.startswith(ENV_PREFIX) or "__" not in name:
            continue
        path = ".".join(part.lower() for part in name[len(ENV_PREFIX) :].split("__"))
        try:
            value = yaml.safe_load(raw_value)
        except yaml.YAMLError as error:
            raise ConfigError(f"Invalid value in environment variable {name}: {error}") from error
        overrides.append((path, name, value))
    return overrides


def _resolve_paths(value: Any, base: Path, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {name: _resolve_paths(child, base, name) for name, child in value.items()}
    if isinstance(value, list):
        return [_resolve_paths(child, base, key) for child in value]
    if key in PATH_KEYS and isinstance(value, str):
        path = Path(value).expanduser()
        return str(path if path.is_absolute() else (base / path).resolve())
    return value


def load_config(
    path: Path | str = Path("greenapi.yaml"),
    *,
    profile: str | None = None,
    set_values: Sequence[str] = (),
    environment: Mapping[str, str] | None = None,
    flags: Mapping[str, Any] | None = None,
) -> LoadedConfig:
    config_path = Path(path).expanduser().resolve()
    try:
        raw_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ConfigError(f"Cannot read configuration file {config_path}: {error}") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"Invalid YAML in {config_path}: {error}") from error
    if raw_config is None:
        raw_config = {}
    if not isinstance(raw_config, dict):
        raise ConfigError(f"Configuration in {config_path} must be a YAML mapping.")
    validate_config(raw_config)

    selected_profile = profile or raw_config.get("profile") or "local"
    if selected_profile not in PROFILES:
        raise ConfigError(
            f"Unknown profile {selected_profile!r}; choose from {', '.join(PROFILES)}."
        )

    values = copy.deepcopy(DEFAULTS)
    origins: dict[str, str] = {}
    _set_origin(origins, "", values, "built-in")
    _merge(values, PROFILES[selected_profile], origins, f"profile:{selected_profile}")
    _merge(values, raw_config, origins, f"file:{config_path}")
    values["profile"] = selected_profile
    if profile is not None:
        origins["profile"] = "--profile"

    for dotted_path, name, value in _environment_overrides(
        os.environ if environment is None else environment
    ):
        _set_path(values, dotted_path, value)
        _set_origin(origins, dotted_path, value, f"environment:{name}")
    for expression in set_values:
        _apply_set(values, origins, expression)
    if flags:
        _merge(values, flags, origins, "command-line")

    validate_config(values)
    values = _resolve_paths(values, config_path.parent)
    return LoadedConfig(values=values, origins=origins, path=config_path)


def redact(value: Any, key: str | None = None) -> Any:
    if key is not None and key.endswith("_env") and value is not None:
        return "<redacted>"
    if isinstance(value, dict):
        return {name: redact(child, name) for name, child in value.items()}
    if isinstance(value, list):
        return [redact(child, key) for child in value]
    return value
