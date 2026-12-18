"""Evaluation stages: analyze, simulate and gate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from greenapi.analysis.anchors import attribution
from greenapi.analysis.assembly import JourneyAssembler, cross_check
from greenapi.analysis.footprint import build_methodology
from greenapi.analysis.gate import GateOutcome, adr_gate, endpoint_gate, gate_journeys, observer_gate
from greenapi.analysis.plans import (
    build_variant,
    observed_calls,
    optimise,
    plan_document,
    services_with_variants,
)
from greenapi.analysis.report import journey_entry
from greenapi.analysis.signals import BUILT_IN_DETECTORS, detect_signals
from greenapi.analysis.simulate import simulation_block
from greenapi.arazzo.model import build_document
from greenapi.arazzo.runner import ArazzoRunner
from greenapi.har import iter_entries, load_har
from greenapi.observers.traces import TraceImporter, trace_files
from greenapi.openapi import info
from greenapi.plugins import StageResult
from greenapi.safety import PathTemplater, openapi_path_templates
from greenapi.stages.common import (
    model_state,
    next_command,
    plural,
    read_json,
    recording_path,
    relative,
    replay_state_path,
    run_path,
    write_yaml,
)


def _detectors(registry: Any) -> list[Any]:
    detectors = list(BUILT_IN_DETECTORS)
    if registry is None:
        return detectors
    built_in = {detector.name for detector in BUILT_IN_DETECTORS}
    for record in registry.list():
        if record.kind == "signal_detector" and record.name not in built_in:
            detectors.append(record.plugin)
    return detectors


def _load_traces(runtime: Any, replays: Mapping[str, Mapping[str, Any]]) -> Any:
    paths = [path for folder in runtime.trace_directories() for path in trace_files(folder)]
    if not paths:
        return None
    contracts = runtime.contracts()
    templaters: dict[str, PathTemplater] = {}
    for replay in replays.values():
        for name, url in (replay.get("routes") or {}).items():
            netloc = url.split("://", 1)[-1].rstrip("/")
            document = contracts.get(name) if name != "ingress" else runtime.target_document()
            if document:
                templaters[netloc] = PathTemplater(tuple(openapi_path_templates(document)))
    return TraceImporter(hasher=runtime.hasher, templaters=templaters).load(paths)


def _traces_status(runtime: Any, traces: Any, replays: Mapping[str, Mapping[str, Any]]) -> str:
    if traces is not None and traces.spans:
        return "ok"
    started = any(replay.get("target") == "started" for replay in replays.values())
    expected = runtime.collector_mode() != "off" and bool(runtime.config["target"].get("java_agent")) and started
    return "failed" if expected else "skipped"


class AnalyzeStage:
    """Assembly, signals, footprint and call plans for every journey (P06, P07-T01)."""

    name = "analyze"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        config = runtime.config
        run_dir = runtime.run_dir
        report = context["report"]
        model = model_state(run_dir)
        modes = runtime.modes
        contracts = runtime.contracts()
        methodology = build_methodology(config["methodology"])
        replays = {str(j["id"]): read_json(replay_state_path(run_dir, str(j["id"])), {}) or {} for j in runtime.journeys}
        traces = _load_traces(runtime, replays)
        traces_status = _traces_status(runtime, traces, replays)
        runtime.observers["traces"] = traces_status
        if traces_status == "failed":
            runtime.notices.append("No span reached the collector although the Java agent was wired: internal times use the recorder only.")
        if traces is not None and traces.problems:
            runtime.notices.extend(f"Traces: {problem}" for problem in traces.problems[:5])
        detectors = _detectors(context.get("registry"))
        entries_out, assembled_all, deltas = [], [], {}
        lines = []
        for journey in runtime.journeys:
            journey_id = str(journey["id"])
            replay = replays.get(journey_id) or {}
            entries = list(iter_entries(load_har(recording_path(run_dir, journey_id, "replay")))) if recording_path(run_dir, journey_id, "replay").is_file() else []
            origin = (model.get(journey_id) or {}).get("origin") or ("arazzo" if journey.get("arazzo") else "generated")
            assembled = JourneyAssembler(journey_id, origin=origin, dependencies=modes, traces=traces).assemble(
                replay.get("runs") or [], entries
            )
            signals = detect_signals(
                assembled,
                detectors=detectors,
                thresholds=config["analysis"].get("signals") or {},
                contracts=contracts,
                disabled=config["analysis"].get("disabled") or [],
            )
            entry = journey_entry(assembled, signals=signals, methodology=methodology, modes=modes)
            if journey_id in model:
                entry["arazzo"] = {
                    "file": model[journey_id]["file"],
                    "origin": model[journey_id]["origin"],
                    "lint": (model[journey_id].get("lint") or {}).get("status", "skipped"),
                    "links": len(model[journey_id].get("links") or []),
                }
            if assembled.status == "completed":
                entry["plans"] = self._plans(runtime, journey_id, assembled, signals, contracts)
            entries_out.append(entry)
            assembled_all.append(assembled)
            if replay.get("microcks_delta"):
                deltas[journey_id] = replay["microcks_delta"]
            metrics = entry["metrics"]
            lines.append(
                f"{journey_id}: {entry['status']}, {int(metrics['external_calls'] + metrics['internal_calls'])} calls, "
                f"{plural(len(signals), 'signal')}"
            )
        report["journeys"] = entries_out
        report["methodology"] = methodology
        report["attribution"] = attribution()
        microcks = report.setdefault("microcks", {})
        named = microcks.get("instance") == "named"
        status, details = cross_check(assembled_all, deltas, named_instance=named)
        microcks["cross_check"] = status
        if details:
            microcks["cross_check_details"] = details
        message = "; ".join(lines) or "no journey analysed"
        message += f" (traces {traces_status}, Microcks cross-check {status})"
        failed = [entry for entry in entries_out if entry["status"] == "failed"]
        result_status = "partial" if failed else "ok"
        return StageResult(result_status, message, next_command=next_command(self.name, run_dir))

    @staticmethod
    def _plans(runtime: Any, journey_id: str, assembled: Any, signals: list[dict[str, Any]], contracts: Mapping[str, Any]) -> dict[str, Any]:
        run_dir = runtime.run_dir
        folder = run_dir / "plans"
        baseline = observed_calls(assembled, contracts)
        optimised, applied = optimise(
            baseline,
            signals,
            apply=runtime.config["simulation"].get("apply") or [],
            contracts=contracts,
        )
        sources = {}
        for name in contracts:
            path = runtime.contract_path(name)
            if path is not None:
                sources[name] = relative(path, folder)
        run_id = runtime.run_id
        baseline_file = write_yaml(
            folder / f"{journey_id}.baseline-plan.arazzo.yaml",
            plan_document(journey_id, baseline, kind="baseline", sources=sources, run_id=run_id),
        )
        optimised_file = write_yaml(
            folder / f"{journey_id}.optimised-plan.arazzo.yaml",
            plan_document(journey_id, optimised, kind="optimised", sources=sources, run_id=run_id),
        )
        return {
            "baseline": run_path(run_dir, baseline_file),
            "optimised": run_path(run_dir, optimised_file),
            "applied": applied,
            "calls": {"baseline": len(baseline), "optimised": len(optimised)},
        }


class SimulateStage:
    """Variant contracts on Microcks and both call plans replayed through the recorder (P07)."""

    name = "simulate"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        run_dir = runtime.run_dir
        report = context["report"]
        journeys = [entry for entry in report.get("journeys") or [] if entry.get("plans")]
        if not report.get("journeys"):
            return StageResult("skipped", "no analysed journey (run the analyze stage)", next_command=next_command(self.name, run_dir))
        if not journeys:
            return StageResult("skipped", "no completed journey with a call plan", next_command=next_command(self.name, run_dir))
        mocked = {name for name, mode in runtime.modes.items() if mode == "mock"}
        if not mocked:
            return StageResult("skipped", "no mocked dependency: the simulation replays plans on Microcks only",
                               next_command=next_command(self.name, run_dir))
        microcks = runtime.ensure_microcks()
        proxy = runtime.ensure_proxy()
        contracts = runtime.contracts()
        template = str(runtime.config["simulation"].get("variant_version") or "{version}-optimised")
        lines, problems = [], []
        for entry in journeys:
            journey_id = entry["id"]
            signals = entry.get("signals") or []
            variants: dict[str, dict[str, Any]] = {}
            for service in services_with_variants(signals):
                if service not in mocked or service not in contracts:
                    continue
                path = runtime.contract_path(service)
                document, overlay = build_variant(
                    contracts[service],
                    service=service,
                    signals=[s for s in signals if s["evidence"].get("service") == service],
                    version_template=template,
                    source_file=path.name if path else f"{service}.yaml",
                )
                variant_file = write_yaml(run_dir / "contracts" / f"{service}.optimised.yaml", document)
                write_yaml(run_dir / "contracts" / f"{service}.overlay.yaml", overlay)
                key = f"{service}@variant"
                if key not in microcks.services:
                    microcks.import_contract(key, variant_file)
                variants[service] = document
            plans = entry["plans"]
            baseline_data = _mocked_only(_load_yaml(run_dir / plans["baseline"]), mocked)
            optimised_data = _mocked_only(_load_yaml(run_dir / plans["optimised"]), mocked)
            before = self._measure(runtime, proxy, microcks, journey_id, "before", baseline_data, contracts, {})
            after = self._measure(runtime, proxy, microcks, journey_id, "after", optimised_data, contracts, variants)
            applied = plans.get("applied") or []
            label = ", ".join(f"{service} {info(document)[1]}" for service, document in sorted(variants.items()))
            block = simulation_block(
                variant=label or "client-side changes only (no contract variant)",
                baseline_plan=plans["baseline"],
                optimised_plan=plans["optimised"],
                before_entries=before["entries"],
                after_entries=after["entries"],
                methodology=report["methodology"],
                applied=applied,
                resolved_signals=[item["signal"] for item in applied if item.get("signal")],
            )
            skipped_real = sorted({s for s in _plan_services(_load_yaml(run_dir / plans["baseline"])) if s not in mocked})
            if skipped_real:
                block["assumptions"].append(
                    f"Calls to real dependencies ({', '.join(skipped_real)}) are not replayed: the simulation runs on mocks only."
                )
            failures = before["failures"] + after["failures"]
            block["status"] = "failed" if before["failed"] or after["failed"] else "ok"
            block["reason"] = "; ".join(failures[:3]) if failures else None
            entry["simulation"] = block
            delta = block["delta"]
            lines.append(
                f"{journey_id}: {delta['calls']:+d} calls, {delta['wire_bytes']:+d} bytes on mocks"
                + (f" ({delta['wire_bytes_pct']:+.1f} %)" if delta.get("wire_bytes_pct") is not None else "")
            )
            if failures:
                problems.append(f"{journey_id}: {failures[0]}")
        message = "; ".join(lines) + " — simulated on mocks"
        if problems:
            return StageResult("partial", message + " | " + "; ".join(problems), next_command=next_command(self.name, run_dir))
        return StageResult("ok", message, next_command=next_command(self.name, run_dir))

    @staticmethod
    def _measure(
        runtime: Any,
        proxy: Any,
        microcks: Any,
        journey_id: str,
        phase: str,
        data: dict[str, Any],
        contracts: Mapping[str, Any],
        variants: Mapping[str, Any],
    ) -> dict[str, Any]:
        services = _plan_services(data)
        base_urls, safety_urls, overrides = {}, {}, {}
        for service in services:
            variant = service in variants
            key = f"{service}@variant" if variant else service
            route_name = f"sim-{service}{'-variant' if variant else ''}"
            upstream = microcks.mock_url(key)
            if route_name not in proxy.routes:
                document = variants.get(service) or contracts.get(service)
                proxy.add_route(
                    route_name, upstream, direction="egress", service=service, mode="mock",
                    templates=openapi_path_templates(document) if document else None,
                )
            base_urls[service] = proxy.routes[route_name].url
            safety_urls[service] = upstream
            overrides[service] = variants.get(service) or contracts[service]
        session_name = f"{journey_id}.simulate-{phase}"
        if not services:
            return {"entries": [], "failures": [], "failed": False}
        document = build_document(data, policy=runtime.policy, sources_override=overrides)
        runner = ArazzoRunner(
            document,
            journey=journey_id,
            base_urls=base_urls,
            safety_urls=safety_urls,
            policy=runtime.policy,
            transport=runtime.hooks.transport,
            clock=runtime.hooks.clock,
            sleep=runtime.hooks.sleep,
            ids=runtime.hooks.ids,
        )
        proxy.open_session(session_name, path=runtime.run_dir / "recordings" / f"{session_name}.har", journey=journey_id)
        try:
            run = runner.run(None, {}, run_index=1)
        finally:
            session = proxy.close_session()
        failures = [
            f"{attempt.step_id} answered {attempt.status}" for attempt in run.attempts if attempt.outcome != "success"
        ]
        return {"entries": session.entries, "failures": failures, "failed": run.status != "ok" and not session.entries}


def _load_yaml(path: Path) -> dict[str, Any]:
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _plan_services(data: Mapping[str, Any]) -> list[str]:
    services = []
    for workflow in data.get("workflows") or []:
        for step in workflow.get("steps") or []:
            service = (step.get("x-greenapi-plan") or {}).get("service")
            if service and service not in services:
                services.append(service)
    return services


def _mocked_only(data: dict[str, Any], mocked: set[str]) -> dict[str, Any]:
    for workflow in data.get("workflows") or []:
        workflow["steps"] = [
            step for step in workflow.get("steps") or [] if (step.get("x-greenapi-plan") or {}).get("service") in mocked
        ]
    used = set(_plan_services(data))
    data["sourceDescriptions"] = [item for item in data.get("sourceDescriptions") or [] if item.get("name") in used]
    return data


# -- gate -------------------------------------------------------------------------------------------
def load_baseline(path: str | Path | None) -> tuple[dict[str, Any] | None, str]:
    if not path:
        return None, "missing"
    source = Path(path)
    if not source.is_file():
        return None, "missing"
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "unreadable"
    if not isinstance(data, dict) or data.get("schema") != "greenapi.journeys/v1":
        return None, "unreadable"
    return data, "ok"


def journey_adr_results(adr_dir: str | Path | None, report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """``journey_budget`` checks of the ADRs, evaluated on the journeys report (P08-T02)."""

    if not adr_dir or not Path(adr_dir).is_dir():
        return []
    from greenapi.season1 import load_adr_rules

    rules = load_adr_rules()
    evaluated = rules.evaluate_adrs(adr_dir=str(adr_dir), spec={}, journeys=dict(report))
    results = []
    for item in evaluated.get("results") or []:
        checks = [check for check in item.get("checks") or [] if check.get("kind") == "journey_budget"]
        if not checks:
            continue
        verified = [check for check in checks if check.get("verified", True)]
        results.append(
            {
                "adr": item.get("adr"),
                "title": item.get("title"),
                "file": Path(str(item.get("file"))).name,
                "status": item.get("status"),
                "ok": all(check.get("ok") for check in verified),
                "skipped": not verified,
                "checks": checks,
                "origin": "journey",
            }
        )
    return results


def merged_observers(run_dir: Path, runtime: Any) -> dict[str, str]:
    manifest = read_json(run_dir / "run.json", {}) or {}
    observers = dict(manifest.get("observers") or {})
    observers.update({name: status for name, status in runtime.observers.items() if status != "skipped"})
    return observers


class GateStage:
    """Budgets, regressions, ADRs, endpoint score and strict mode give the verdict (P08-T01)."""

    name = "gate"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        config = runtime.config
        report = context["report"]
        strict = bool(config["ci"].get("strict"))
        baseline_path = context.get("baseline") or config["ci"].get("baseline")
        baseline, baseline_state = load_baseline(baseline_path)
        outcome = GateOutcome()
        endpoint_gate(report.get("endpoints") or {}, outcome)
        journey_results = journey_adr_results(config["endpoints"].get("adr_dir"), report)
        if journey_results:
            adr = report.setdefault("adr", {"status": "skipped", "results": []})
            adr["results"] = [r for r in adr.get("results") or [] if r.get("origin") != "journey"] + journey_results
            failed = any(r.get("ok") is False and not r.get("skipped") for r in adr["results"])
            adr["status"] = "failed" if failed else "ok"
        adr_gate(report.get("adr") or {}, outcome)
        gate_journeys(
            report,
            config.get("budgets") or {},
            baseline=baseline,
            baseline_state=baseline_state,
            profile=str(config["profile"]),
            strict=strict,
            allow_no_baseline=bool(config["ci"].get("allow_no_baseline")),
            min_confidence=str(config["analysis"].get("min_confidence") or "high"),
            outcome=outcome,
        )
        if runtime.journeys and not report.get("journeys"):
            if strict:
                outcome.partial = True
                outcome.fail(4, "No journey was analysed (strict mode).")
            else:
                outcome.fail(3, "No journey was analysed.")
        view = {"run": {"observers": merged_observers(runtime.run_dir, runtime)}}
        observer_gate(view, outcome, strict=strict)
        context["gate"] = outcome
        verdict = "passed" if outcome.exit_code == 0 else f"failed (exit {outcome.exit_code})"
        budgets = [entry["budget"]["status"] for entry in report.get("journeys") or []]
        summary = f"verdict {verdict}; budgets: " + (", ".join(budgets) if budgets else "none")
        if outcome.reasons:
            summary += " — " + outcome.reasons[0]
        return StageResult(
            "partial" if outcome.partial else "ok",
            summary,
            next_command=next_command(self.name, runtime.run_dir),
            exit_code=outcome.exit_code,
        )


def gate_reasons(context: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    outcome = context.get("gate")
    if outcome is None:
        return [], []
    return list(outcome.reasons), list(outcome.notices)


def describe_simulation(entry: Mapping[str, Any]) -> str:
    simulation = entry.get("simulation") or {}
    delta = simulation.get("delta") or {}
    return f"{delta.get('calls', 0):+d} calls, {delta.get('wire_bytes', 0):+d} bytes"


def journeys_summary(report: Mapping[str, Any]) -> Sequence[str]:
    return [f"{entry['id']}: {entry['status']}" for entry in report.get("journeys") or []]
