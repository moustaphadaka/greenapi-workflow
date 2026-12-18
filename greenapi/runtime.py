"""Services shared by the stages of one run (P10-T01).

The runtime starts what a stage needs, once and only when a stage needs it:
Microcks (a run-scoped container, a named instance or none), the trace
collector, the recording proxy (an ingress route to the target and one egress
route per dependency) and the target itself. Teardown runs in reverse start
order on success, failure and Ctrl+C, and never raises.

The per-run HMAC key of the keyed hashes lives in memory only (NFR-006): a
resumed run gets a new key, which is safe because every comparison of hashes
happens inside one recording.
"""

from __future__ import annotations

import os
import secrets
import shutil
import sys
import time
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Callable, Mapping

from greenapi.errors import EnvironmentProblem, InputError
from greenapi.observers.containers import ArtefactCache, ContainerSpec, Mount, Port, ServiceManager, require_runtime
from greenapi.observers.microcks import MicrocksAdapter, MicrocksClient, bundle_openapi
from greenapi.observers.recorder import RecordingProxy, wait_for_port
from greenapi.observers.target import TargetWiring, agent_environment, http_ok
from greenapi.openapi import example_values, operation_index
from greenapi.ports import free_port
from greenapi.safety import KeyedHasher, SafetyPolicy, ValueDictionary, openapi_path_templates

OBSERVERS = ("runner", "recorder", "traces", "microcks")
DEFAULT_REPEAT = 3


@dataclass
class Hooks:
    """Seams for tests and embedders; the defaults start real services."""

    start_microcks: Callable[["Runtime"], str] | None = None
    start_collector: Callable[["Runtime"], str] | None = None
    microcks_client: Callable[[str], MicrocksClient] = MicrocksClient
    target_probe: Callable[[str], bool] = http_ok
    transport: Any = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time
    ids: Callable[[int], str] = secrets.token_hex
    read_line: Callable[[str], str] | None = None
    environment: Mapping[str, str] | None = None
    trace_flush_s: float = 1.0


@dataclass
class TeardownStep:
    name: str
    action: Callable[[], Any]


class Runtime:
    def __init__(
        self,
        config: Mapping[str, Any],
        run_dir: Path | str,
        *,
        base_dir: Path | str | None = None,
        interactive: bool = True,
        out: Callable[[str], None] | None = None,
        hooks: Hooks | None = None,
        registry: Any = None,
    ) -> None:
        self.config = config
        self.run_dir = Path(run_dir)
        self.run_id = self.run_dir.name
        self.base_dir = Path(base_dir) if base_dir else Path.cwd()
        self.interactive = interactive
        self.out = out or (lambda line: print(line, file=sys.stderr, flush=True))
        self.hooks = hooks or Hooks()
        self.registry = registry
        self.policy = SafetyPolicy.from_config(config)
        self.hasher = KeyedHasher()
        self.observers: dict[str, str] = {name: "skipped" for name in OBSERVERS}
        self.notices: list[str] = []
        self.teardown_problems: list[str] = []
        self._teardown: list[TeardownStep] = []
        self._dictionary: ValueDictionary | None = None
        self._contracts: dict[str, dict[str, Any]] | None = None
        self._target_document: dict[str, Any] | None | bool = False
        self.manager: ServiceManager | None = None
        self.cache: ArtefactCache | None = None
        self.microcks: MicrocksAdapter | None = None
        self.microcks_version: str | None = None
        self.microcks_residue: list[str] = []
        self.proxy: RecordingProxy | None = None
        self.target: TargetWiring | None = None
        self.target_status: str | None = None
        self.collector_endpoint: str | None = None
        self._collector_started = False
        self.agent_env: dict[str, str] | None = None

    # -- configuration helpers -------------------------------------------------
    @property
    def environment(self) -> Mapping[str, str]:
        return os.environ if self.hooks.environment is None else self.hooks.environment

    @property
    def offline(self) -> bool:
        return bool(self.config["services"].get("offline"))

    @property
    def dependencies(self) -> list[Mapping[str, Any]]:
        return list(self.config.get("dependencies") or [])

    @property
    def modes(self) -> dict[str, str]:
        return {str(dep["name"]): str(dep.get("mode") or "mock") for dep in self.dependencies}

    @property
    def journeys(self) -> list[Mapping[str, Any]]:
        return list(self.config.get("journeys") or [])

    def journey(self, journey_id: str) -> Mapping[str, Any]:
        for journey in self.journeys:
            if journey["id"] == journey_id:
                return journey
        raise InputError(f"Journey {journey_id!r} is not configured.")

    def repeat(self, journey: Mapping[str, Any]) -> int:
        value = int(journey.get("repeat") or DEFAULT_REPEAT)
        if value < 1:
            raise InputError(f"journeys[{journey['id']}].repeat must be at least 1.")
        return value

    def port(self, key: str) -> int:
        configured = (self.config["services"].get("ports") or {}).get(key)
        return int(configured) if configured else 0

    def contracts(self) -> dict[str, dict[str, Any]]:
        """Bundled contract of every dependency that has one."""

        if self._contracts is None:
            contracts = {}
            for dependency in self.dependencies:
                path = dependency.get("contract")
                if not path:
                    continue
                if not Path(path).is_file():
                    raise InputError(
                        f"The contract of dependency {dependency['name']} does not exist: {path}",
                        fix=f"Fix dependencies[{dependency['name']}].contract.",
                    )
                contracts[str(dependency["name"])] = bundle_openapi(path)
            self._contracts = contracts
        return self._contracts

    def contract_path(self, dependency: str) -> Path | None:
        for item in self.dependencies:
            if item["name"] == dependency and item.get("contract"):
                return Path(item["contract"])
        return None

    def target_document(self) -> dict[str, Any] | None:
        if self._target_document is False:
            path = (self.config.get("target") or {}).get("openapi")
            if path and Path(path).is_file():
                self._target_document = bundle_openapi(path)
            elif path and "://" not in str(path):
                raise InputError(f"target.openapi does not exist: {path}", fix="Fix target.openapi or set it to null.")
            else:
                self._target_document = None
        return self._target_document  # type: ignore[return-value]

    def journey_inputs(self, journey: Mapping[str, Any]) -> dict[str, Any]:
        from greenapi.arazzo.runner import load_inputs

        return load_inputs(journey.get("inputs"))

    def dictionary(self) -> ValueDictionary:
        """Known synthetic values: journey inputs and contract examples."""

        if self._dictionary is None:
            dictionary = ValueDictionary(self.hasher)
            for journey in self.journeys:
                inputs = self.journey_inputs(journey)
                if inputs:
                    dictionary.add(inputs, f"inputs:{journey['id']}")
            for name, document in sorted(self.contracts().items()):
                for value, origin in example_values(document, f"contract:{name}"):
                    dictionary.add(value, origin)
            target = self.target_document()
            if target:
                for value, origin in example_values(target, "contract:target"):
                    dictionary.add(value, origin)
            self._dictionary = dictionary
        return self._dictionary

    # -- teardown --------------------------------------------------------------
    def on_teardown(self, name: str, action: Callable[[], Any]) -> None:
        self._teardown.append(TeardownStep(name, action))

    def close(self) -> list[str]:
        """Reverse-order teardown; never raises; returns the problems met."""

        problems: list[str] = []
        while self._teardown:
            step = self._teardown.pop()
            try:
                result = step.action()
            except BaseException as error:  # noqa: BLE001 - teardown must finish
                problems.append(f"{step.name}: {error}")
                continue
            if isinstance(result, list):
                problems.extend(f"{step.name}: {item}" for item in result)
        self.teardown_problems.extend(problems)
        return problems

    # -- containers ------------------------------------------------------------
    def artefacts(self) -> ArtefactCache:
        if self.cache is None:
            self.cache = ArtefactCache()
        return self.cache

    def container_manager(self) -> ServiceManager:
        if self.manager is None:
            runtime = require_runtime(str(self.config["services"].get("runtime") or "auto"))
            manager = ServiceManager(runtime, self.run_id, self.run_dir / "logs")
            removed = manager.remove_orphans()
            if removed:
                self.notices.append(f"Removed {len(removed)} container(s) left by an earlier run: {', '.join(removed)}.")
            self.manager = manager
            self.on_teardown("containers", manager.teardown)
        return self.manager

    # -- Microcks --------------------------------------------------------------
    def microcks_mode(self) -> str:
        return str(self.config["services"]["microcks"].get("mode") or "auto")

    def ensure_microcks(self) -> MicrocksAdapter | None:
        """Microcks with the contract of every mocked dependency imported."""

        if self.microcks is not None:
            return self.microcks
        mocked = [dep for dep in self.dependencies if (dep.get("mode") or "mock") == "mock"]
        mode = self.microcks_mode()
        settings = self.config["services"]["microcks"]
        if mode == "off":
            if mocked:
                raise InputError(
                    f"Dependency {mocked[0]['name']} is in mock mode but services.microcks.mode is off.",
                    fix="Set services.microcks.mode to auto or url, or the dependency's mode to real with its url.",
                )
            return None
        for dependency in mocked:
            if not dependency.get("contract"):
                raise InputError(
                    f"Dependency {dependency['name']} is mocked but has no contract.",
                    fix=f"Set dependencies[{dependency['name']}].contract to its OpenAPI file.",
                )
        if mode == "url":
            base = settings.get("url")
            if not base:
                raise InputError("services.microcks.mode is url but services.microcks.url is not set.",
                                 fix="Set services.microcks.url, or use mode auto.")
            client = self.hooks.microcks_client(str(base))
            if not client.healthy():
                raise EnvironmentProblem(f"Microcks does not answer at {base}.", fix="Start it, or use services.microcks.mode: auto.")
            named = True
        else:
            starter = self.hooks.start_microcks or start_microcks_container
            base = starter(self)
            client = self.hooks.microcks_client(str(base))
            named = False
            self.policy = self.policy.with_trusted(client.base_url)
        adapter = MicrocksAdapter(
            client,
            named=named,
            allow_import_on_named=bool(settings.get("allow_import_on_named")),
            flush_delay_s=float(settings.get("flush_delay_s", 3)),
            work_dir=self.run_dir / "contracts",
            sleep=self.hooks.sleep,
        )
        self.microcks = adapter
        if named:
            self.on_teardown("microcks", self._cleanup_microcks)
        self.microcks_version = client.version() or (None if named else _pinned_tag("microcks"))
        for dependency in mocked:
            adapter.import_contract(str(dependency["name"]), str(dependency["contract"]))
        self.observers["microcks"] = "ok" if not named else "shared"
        return adapter

    def _cleanup_microcks(self) -> list[str]:
        if self.microcks is None:
            return []
        residue = self.microcks.cleanup()
        self.microcks_residue = residue
        return [f"{item} could not be removed from the named Microcks" for item in residue]

    # -- collector -------------------------------------------------------------
    def collector_mode(self) -> str:
        return str(self.config["services"]["collector"].get("mode") or "auto")

    def ensure_collector(self) -> str | None:
        if self._collector_started:
            return self.collector_endpoint
        self._collector_started = True
        mode = self.collector_mode()
        if mode == "off":
            return None
        if mode == "url":
            url = self.config["services"]["collector"].get("url")
            if not url:
                raise InputError("services.collector.mode is url but services.collector.url is not set.",
                                 fix="Set services.collector.url (OTLP over HTTP) and services.collector.dir.")
            self.collector_endpoint = str(url).rstrip("/")
        else:
            starter = self.hooks.start_collector or start_collector_container
            self.collector_endpoint = starter(self)
        return self.collector_endpoint

    def trace_directories(self) -> list[Path]:
        folders = [self.run_dir / "traces"]
        extra = self.config["services"]["collector"].get("dir")
        if self.collector_mode() == "url" and extra:
            folders.append(Path(extra))
        return folders

    # -- recorder --------------------------------------------------------------
    def ensure_proxy(self) -> RecordingProxy:
        """The recorder with its ingress route and one egress route per dependency."""

        if self.proxy is not None:
            return self.proxy
        microcks = self.ensure_microcks()
        proxy = RecordingProxy(policy=self.policy, hasher=self.hasher, dictionary=self.dictionary(), log=self.out)
        self.proxy = proxy
        self.on_teardown("recorder", proxy.stop)
        target = self.config["target"]
        document = self.target_document()
        proxy.add_route(
            "ingress",
            str(target["url"]),
            direction="ingress",
            service=str(self.config["project"]["name"]),
            mode="real",
            port=self.port("ingress"),
            templates=openapi_path_templates(document) if document else None,
            operations=operation_index(document) if document else None,
            port_key="ingress",
        )
        contracts = self.contracts()
        for dependency in self.dependencies:
            name = str(dependency["name"])
            mode = str(dependency.get("mode") or "mock")
            if mode == "mock":
                assert microcks is not None
                upstream = microcks.mock_url(name)
            else:
                upstream = dependency.get("url")
                if not upstream:
                    raise InputError(f"Dependency {name} is real but has no url.", fix=f"Set dependencies[{name}].url.")
            contract = contracts.get(name)
            proxy.add_route(
                name,
                str(upstream),
                direction="egress",
                service=name,
                mode=mode,
                port=self.port(name),
                templates=openapi_path_templates(contract) if contract else None,
                operations=operation_index(contract) if contract else None,
                port_key=name,
            )
        self.observers["recorder"] = "ok"
        return proxy

    def egress_urls(self) -> dict[str, str]:
        proxy = self.ensure_proxy()
        return {name: route.url for name, route in proxy.routes.items() if route.direction == "egress"}

    def ingress_url(self) -> str:
        return self.ensure_proxy().routes["ingress"].url

    # -- target ----------------------------------------------------------------
    def ensure_target(self) -> str:
        if self.target is not None and self.target_status:
            return self.target.ensure_started()
        egress = self.egress_urls()
        collector = self.ensure_collector()
        target = self.config["target"]
        start = target.get("start") or {}
        agent_env = None
        if collector and target.get("java_agent"):
            jar = self.artefacts().agent_jar(download=not self.offline)
            agent_env = agent_environment(
                agent_jar=jar,
                endpoint=collector,
                service=str(self.config["project"]["name"]),
                run_id=self.run_id,
                existing_java_tool_options=(start.get("env") or {}).get("JAVA_TOOL_OPTIONS")
                or self.environment.get("JAVA_TOOL_OPTIONS"),
            )
        self.agent_env = agent_env
        wiring = TargetWiring(
            self.config,
            run_dir=self.run_dir,
            egress_urls=egress,
            agent_env=agent_env,
            cwd=self.base_dir,
            probe=self.hooks.target_probe,
            sleep=self.hooks.sleep,
            out=self.out,
        )
        self.target = wiring
        self.on_teardown("target", wiring.stop)
        self.target_status = wiring.ensure_started()
        if self.target_status == "external" and self.dependencies:
            self.notices.append(
                "The target was already running: its dependency base URLs may not point to the recorder's egress routes."
            )
        return self.target_status

    def traces_expected(self) -> bool:
        """Spans are expected when a collector runs and greenapi wired the agent into a target it started."""

        return bool(self.collector_endpoint) and bool(self.agent_env) and self.target_status == "started"

    # -- runner ----------------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        name = ((self.config.get("target") or {}).get("auth") or {}).get("bearer_env")
        if not name:
            return {}
        token = self.environment.get(str(name))
        if not token:
            raise InputError(
                f"target.auth.bearer_env names {name}, which is not set.",
                fix=f"Set the environment variable {name} to the bearer token (it is never written to disk).",
            )
        return {"Authorization": f"Bearer {token}"}

    def journey_runner(self, document: Any, journey: str) -> Any:
        from greenapi.arazzo.runner import ArazzoRunner

        return ArazzoRunner(
            document,
            journey=journey,
            base_urls={"*": self.ingress_url()},
            safety_urls={"*": str(self.config["target"]["url"])},
            policy=self.policy,
            transport=self.hooks.transport,
            clock=self.hooks.clock,
            sleep=self.hooks.sleep,
            ids=self.hooks.ids,
            extra_headers=self.auth_headers(),
        )

    def wait_for_traces(self) -> None:
        """Give the collector one flush interval before the trace files are read."""

        if self.collector_endpoint and self.hooks.trace_flush_s > 0:
            self.hooks.sleep(self.hooks.trace_flush_s)


def _pinned_tag(service: str) -> str | None:
    from greenapi.observers.containers import load_versions

    pin = load_versions()["images"].get(service) or {}
    return pin.get("tag")


def _port_or_free(runtime: Runtime, key: str) -> int:
    return runtime.port(key) or free_port(runtime.policy.bind if runtime.policy.bind in ("127.0.0.1", "localhost") else "127.0.0.1")


def start_microcks_container(runtime: Runtime) -> str:
    manager = runtime.container_manager()
    cache = runtime.artefacts()
    image = cache.ensure_image(manager.runtime, "microcks", pull=not runtime.offline)
    port = _port_or_free(runtime, "microcks")
    client = runtime.hooks.microcks_client(f"http://127.0.0.1:{port}")
    manager.start(
        ContainerSpec(
            "microcks",
            image,
            ports=[Port(port, 8080)],
            memory=cache.memory_limit("microcks"),
            ready=client.healthy,
            ready_timeout_s=180,
        )
    )
    return client.base_url


def start_collector_container(runtime: Runtime) -> str:
    manager = runtime.container_manager()
    cache = runtime.artefacts()
    image = cache.ensure_image(manager.runtime, "collector", pull=not runtime.offline)
    port = _port_or_free(runtime, "collector")
    traces = runtime.run_dir / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    config_file = runtime.run_dir / "logs" / "otel-collector.yaml"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(files("greenapi.resources").joinpath("otel-collector.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    user = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else None
    manager.start(
        ContainerSpec(
            "collector",
            image,
            ports=[Port(port, 4318)],
            mounts=[Mount(traces, "/data"), Mount(config_file, "/etc/greenapi/otel-collector.yaml", read_only=True)],
            memory=cache.memory_limit("collector"),
            args=["--config=/etc/greenapi/otel-collector.yaml"],
            ready=lambda: wait_for_port("127.0.0.1", port, 0.5),
            ready_timeout_s=60,
            user=user,
        )
    )
    return f"http://127.0.0.1:{port}"


def remove_tree(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
