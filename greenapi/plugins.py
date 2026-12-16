from __future__ import annotations

import importlib
from dataclasses import dataclass
from importlib.metadata import entry_points
from types import ModuleType
from typing import Any, Literal, Mapping, Protocol, Sequence

PLUGIN_API = 1
PLUGIN_ENTRY_POINT = "greenapi.plugins"
PluginKind = Literal["stage", "traffic_source", "observer", "signal_detector", "renderer"]
PLUGIN_KINDS = frozenset(
    {"stage", "traffic_source", "observer", "signal_detector", "renderer"}
)


class PluginError(RuntimeError):
    """Raised when a plugin cannot be safely registered."""


class PluginApiVersionError(PluginError):
    """Raised when a plugin targets a different plugin API version."""


class PluginNotFoundError(PluginError):
    """Raised when a requested kind and name are not registered."""


@dataclass(frozen=True)
class StageResult:
    status: Literal["ok", "skipped", "partial", "failed"]
    message: str
    next_command: str | None = None
    exit_code: int = 0


class Stage(Protocol):
    name: str
    needs: Sequence[str]
    provides: Sequence[str]

    def run(self, context: Mapping[str, Any]) -> StageResult: ...


class TrafficSource(Protocol):
    name: str

    def run(self, context: Mapping[str, Any]) -> Any: ...


class Observer(Protocol):
    name: str

    def start(self, context: Mapping[str, Any]) -> None: ...

    def stop(self) -> None: ...


class SignalDetector(Protocol):
    name: str

    def detect(self, journey: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]: ...


class Renderer(Protocol):
    name: str

    def render(self, report: Mapping[str, Any]) -> str: ...


@dataclass(frozen=True)
class PluginRecord:
    kind: PluginKind
    name: str
    plugin: object
    origin: str
    api_version: int


class Registry:
    def __init__(self) -> None:
        self._plugins: dict[tuple[str, str], PluginRecord] = {}

    def register(
        self,
        kind: PluginKind,
        name: str,
        plugin: object,
        *,
        origin: str = "built-in",
        api_version: int = PLUGIN_API,
    ) -> None:
        if kind not in PLUGIN_KINDS:
            raise PluginError(f"Unknown plugin kind: {kind}")
        if not name.strip():
            raise PluginError("Plugin name cannot be empty.")
        if api_version != PLUGIN_API:
            raise PluginApiVersionError(
                f"Plugin {name!r} uses API {api_version}; this version requires API {PLUGIN_API}."
            )

        key = (kind, name)
        if key in self._plugins:
            raise PluginError(f"Plugin {kind}:{name} is already registered.")
        self._plugins[key] = PluginRecord(kind, name, plugin, origin, api_version)

    def get(self, kind: PluginKind, name: str) -> object:
        try:
            return self._plugins[(kind, name)].plugin
        except KeyError as error:
            raise PluginNotFoundError(
                f"Plugin {kind}:{name} is not registered."
            ) from error

    def list(self) -> tuple[PluginRecord, ...]:
        return tuple(sorted(self._plugins.values(), key=lambda item: (item.kind, item.name)))


class _PluginRegistrar:
    def __init__(self, registry: Registry, origin: str, api_version: int) -> None:
        self._registry = registry
        self._origin = origin
        self._api_version = api_version

    def register(self, kind: PluginKind, name: str, plugin: object) -> None:
        self._registry.register(
            kind,
            name,
            plugin,
            origin=self._origin,
            api_version=self._api_version,
        )


def _register_module(module: ModuleType, registry: Registry, origin: str) -> None:
    api_version = getattr(module, "PLUGIN_API", None)
    if api_version != PLUGIN_API:
        raise PluginApiVersionError(
            f"Plugin {origin!r} uses API {api_version!r}; this version requires API {PLUGIN_API}."
        )
    register = getattr(module, "register", None)
    if not callable(register):
        raise PluginError(f"Plugin {origin!r} does not expose register(registry).")
    register(_PluginRegistrar(registry, origin, api_version))


def load_plugins(
    configured_modules: Sequence[str] = (),
    registry: Registry | None = None,
    *,
    discover_entry_points: bool = True,
) -> Registry:
    target_registry = registry or Registry()
    for module_name in configured_modules:
        module = importlib.import_module(module_name)
        _register_module(module, target_registry, f"configuration:{module_name}")

    if discover_entry_points:
        for plugin_entry in entry_points(group=PLUGIN_ENTRY_POINT):
            plugin = plugin_entry.load()
            if not isinstance(plugin, ModuleType):
                raise PluginError(
                    f"Entry point {plugin_entry.name!r} must resolve to a plugin module."
                )
            _register_module(
                plugin,
                target_registry,
                f"entry-point:{plugin_entry.name}",
            )
    return target_registry
