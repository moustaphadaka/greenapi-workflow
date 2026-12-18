from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from greenapi.schema import validate_schema

SCHEMA_PATH = files("greenapi.resources").joinpath("greenapi.schema.json")
# Profile defaults (P10-T01). Each value is visible, with its origin, through
# ``greenapi config show``. ``demo`` and ``lab`` may write and keep their
# recordings because their hosts are loopback and their data synthetic.
PROFILES: dict[str, dict[str, Any]] = {
    "local": {},
    "demo": {
        "report": {"lang": "fr", "open": True},
        "safety": {"allow_writes": True, "keep_recordings": True},
    },
    "ci": {"ci": {"strict": True}, "report": {"open": False}},
    "lab": {
        "report": {"open": False},
        "safety": {"allow_writes": True, "keep_recordings": True},
        "services": {"offline": True},
    },
}
PATH_KEYS = frozenset(
    {"openapi", "contract", "arazzo", "inputs", "har", "dir", "baseline", "adr_dir"}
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
    "endpoints": {"min_score": None, "repeat": 3, "spec_only": False, "adr_dir": None},
    "services": {
        "runtime": "auto",
        "microcks": {
            "mode": "auto",
            "url": None,
            "allow_import_on_named": False,
            "flush_delay_s": 3,
        },
        "collector": {"mode": "auto", "url": None, "dir": None},
        "ports": {},
        "offline": False,
        "stage_timeout_s": 900,
    },
    "analysis": {
        "min_confidence": "high",
        "signals": {},
        "disabled": [],
        "min_value_length": 4,
        "min_link_confidence": "medium",
    },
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
    "ci": {"strict": False, "baseline": None, "allow_no_baseline": False},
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


def validate_config(values: Mapping[str, Any]) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = validate_schema(values, schema)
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
    normalized_path = resolve_key_path(target, path.split("."), from_environment=False)
    _set_path(target, normalized_path, value)
    _set_origin(origins, normalized_path, value, "--set")


def _schema() -> dict[str, Any]:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        _SCHEMA_CACHE = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return _SCHEMA_CACHE


_SCHEMA_CACHE: dict[str, Any] | None = None


def resolve_key_path(values: Mapping[str, Any], segments: Sequence[str], *, from_environment: bool) -> str:
    """The dotted path of an override, with the case of each key decided by the schema.

    Keys the schema defines are lower case; a key that already exists keeps its
    case (``budgets.getQuote``); other keys of a user map are kept as written
    (``target.start.env.SERVER_PORT``), except that a name from an environment
    variable is lowered unless the map holds strings (environment maps).
    """

    schema: Any = _schema()
    current: Any = values
    resolved = []
    for segment in segments:
        if not segment:
            raise ConfigError(f"Invalid configuration path: {'.'.join(segments)!r}")
        properties = schema.get("properties") if isinstance(schema, Mapping) else None
        additional = schema.get("additionalProperties") if isinstance(schema, Mapping) else None
        existing = None
        if isinstance(current, Mapping):
            existing = next((key for key in current if str(key).lower() == segment.lower()), None)
        if properties and segment.lower() in properties:
            name = segment.lower()
        elif existing is not None:
            name = str(existing)
        elif from_environment and not (isinstance(additional, Mapping) and additional.get("type") == "string"):
            name = segment.lower()
        else:
            name = segment
        resolved.append(name)
        if properties and name in properties:
            schema = properties[name]
        elif isinstance(additional, Mapping):
            schema = additional
        else:
            schema = {}
        current = current.get(name) if isinstance(current, Mapping) else None
    return ".".join(resolved)


def _environment_overrides(
    environment: Mapping[str, str],
) -> list[tuple[list[str], str, Any]]:
    overrides: list[tuple[list[str], str, Any]] = []
    for name, raw_value in sorted(environment.items()):
        if not name.startswith(ENV_PREFIX) or "__" not in name:
            continue
        segments = name[len(ENV_PREFIX) :].split("__")
        try:
            value = yaml.safe_load(raw_value)
        except yaml.YAMLError as error:
            raise ConfigError(f"Invalid value in environment variable {name}: {error}") from error
        overrides.append((segments, name, value))
    return overrides


def normalise_modes(value: Any, key: str | None = None) -> Any:
    """YAML 1.1 reads ``off`` and ``on`` as booleans; a ``mode`` is always a word."""

    if isinstance(value, dict):
        return {name: normalise_modes(child, name) for name, child in value.items()}
    if isinstance(value, list):
        return [normalise_modes(child, key) for child in value]
    if key == "mode" and isinstance(value, bool):
        return "on" if value else "off"
    return value


def _resolve_paths(value: Any, base: Path, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {name: _resolve_paths(child, base, name) for name, child in value.items()}
    if isinstance(value, list):
        return [_resolve_paths(child, base, key) for child in value]
    if key in PATH_KEYS and isinstance(value, str) and "://" not in value:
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
    raw_config = normalise_modes(raw_config)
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

    for segments, name, value in _environment_overrides(
        os.environ if environment is None else environment
    ):
        dotted_path = resolve_key_path(values, segments, from_environment=True)
        _set_path(values, dotted_path, value)
        _set_origin(origins, dotted_path, value, f"environment:{name}")
    for expression in set_values:
        _apply_set(values, origins, expression)
    if flags:
        _merge(values, flags, origins, "command-line")

    values = normalise_modes(values)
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
