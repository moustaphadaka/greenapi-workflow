"""Observation stages: endpoints, record, mock, model and replay."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Mapping

from greenapi.arazzo.generate import generate_workflow
from greenapi.arazzo.lint import lint_arazzo
from greenapi.arazzo.model import load_arazzo
from greenapi.endpoints import describe, endpoint_exit_code, run_endpoints, summarise_for_report
from greenapi.errors import InputError
from greenapi.har import iter_entries, load_har
from greenapi.observers.microcks import operation_probe_paths, split_har_for_microcks
from greenapi.openapi import load_document
from greenapi.plugins import StageResult
from greenapi.sources import choose_source
from greenapi.stages.common import (
    MODEL_FILE,
    model_state,
    next_command,
    plural,
    read_json,
    recording_path,
    relative,
    replay_state_path,
    run_path,
    write_json,
    write_yaml,
)


def _entries(path: Path) -> list[dict[str, Any]]:
    return list(iter_entries(load_har(path))) if path.is_file() else []


def _directions(entries: list[Mapping[str, Any]]) -> tuple[int, int]:
    ingress = sum(1 for entry in entries if (entry.get("_greenapi") or {}).get("direction") == "ingress")
    egress = sum(1 for entry in entries if (entry.get("_greenapi") or {}).get("direction") == "egress")
    return ingress, egress


class EndpointsStage:
    """Scores the endpoints with the unchanged season-1 analyzer (P06-T04)."""

    name = "endpoints"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        config = runtime.config
        if not config["endpoints"].get("spec_only"):
            runtime.ensure_target()
        block = run_endpoints(
            config,
            runtime.run_dir,
            policy=runtime.policy,
            environment=runtime.environment,
        )
        report = context["report"]
        report["endpoints"] = summarise_for_report(block)
        season1 = block.get("adr_results") or []
        if season1:
            report["adr"] = {
                "status": "failed" if any(r.get("ok") is False and not r.get("skipped") for r in season1) else "ok",
                "results": season1,
            }
        return StageResult(
            "ok",
            describe(block),
            next_command=next_command(self.name, runtime.run_dir),
            exit_code=endpoint_exit_code(block),
        )


class RecordStage:
    """Plays each journey once through the recorder (P04-T06)."""

    name = "record"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        registry = context["registry"]
        journeys = runtime.journeys
        if not journeys:
            return StageResult("skipped", "no journey configured", next_command="add journeys to greenapi.yaml")
        lines, problems = [], []
        for journey in journeys:
            journey_id = str(journey["id"])
            source_name = choose_source(runtime.config, journey)
            source = registry.get("traffic_source", source_name)
            recording = recording_path(runtime.run_dir, journey_id, "record")
            source_context = {"runtime": runtime, "journey": journey, "recording": recording}
            if getattr(source, "live", True):
                runtime.ensure_target()
                proxy = runtime.proxy
                proxy.open_session(f"{journey_id}.record", path=recording, journey=journey_id)
                try:
                    result = source.run(source_context)
                finally:
                    proxy.close_session()
            else:
                result = source.run(source_context)
            external, internal = _directions(_entries(recording))
            if result.failed:
                problems.append(f"{journey_id}: {result.message}")
            if external == 0:
                problems.append(f"{journey_id}: no external call was recorded (source {source_name})")
            elif internal == 0 and runtime.dependencies and getattr(source, "live", True):
                runtime.notices.append(
                    f"Journey {journey_id}: the recording holds no internal call; the target may not use the egress routes."
                )
            lines.append(f"{journey_id} via {source_name}: {plural(external, 'external call')}, {plural(internal, 'internal call')}")
        message = "; ".join(lines)
        if problems:
            return StageResult("partial", message + " | " + "; ".join(problems), next_command=next_command(self.name, runtime.run_dir))
        return StageResult("ok", message, next_command=next_command(self.name, runtime.run_dir))


class MockStage:
    """Contracts (and recorded examples) in Microcks, then a probe of each mock."""

    name = "mock"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        mocked = [str(dep["name"]) for dep in runtime.dependencies if (dep.get("mode") or "mock") == "mock"]
        if not mocked:
            return StageResult("skipped", "no mocked dependency", next_command=next_command(self.name, runtime.run_dir))
        microcks = runtime.ensure_microcks()
        added = 0
        notes = []
        if runtime.policy.capture_bodies:
            for journey_id in [str(j["id"]) for j in runtime.journeys]:
                recording = recording_path(runtime.run_dir, journey_id, "record")
                if not recording.is_file():
                    continue
                split = split_har_for_microcks(
                    recording,
                    runtime.run_dir / "recordings" / "mocks" / journey_id,
                    {dep: microcks.services[dep] for dep in mocked if dep in microcks.services},
                )
                for dependency, path in split.items():
                    microcks.import_secondary(dependency, path)
                    added += 1
        else:
            notes.append("recorded examples not added (safety.capture_bodies is false): mocks answer with contract examples")
        contracts = runtime.contracts()
        probes = {}
        for dependency in mocked:
            paths = operation_probe_paths(contracts.get(dependency) or {})
            if paths:
                probes[dependency] = paths[0]
        problems = microcks.check_mocks(probes)
        _microcks_block(context["report"], runtime)
        context["report"]["microcks"]["mocks"] = [
            {"dependency": dep, "probe": probes.get(dep), "ok": not any(p.startswith(f"{dep}:") for p in problems)}
            for dep in mocked
        ]
        message = f"{plural(len(mocked), 'mocked dependency')} in Microcks ({'named' if microcks.named else 'run-scoped'})"
        if added:
            message += f", {plural(added, 'recorded example set')} added"
        if notes:
            message += "; " + "; ".join(notes)
        if problems:
            return StageResult("partial", message + " | " + "; ".join(problems), next_command=next_command(self.name, runtime.run_dir))
        return StageResult("ok", message, next_command=next_command(self.name, runtime.run_dir))


def _microcks_block(report: dict[str, Any], runtime: Any) -> None:
    microcks = runtime.microcks
    block = report.setdefault("microcks", {})
    if microcks is None:
        return
    block["version"] = runtime.microcks_version
    block["instance"] = "named" if microcks.named else "run-scoped"
    block["imported"] = [
        {
            "dependency": record.dependency,
            "service": record.service,
            "version": record.version,
            "artifact": record.artifact,
            "main": record.main,
            "reused": record.reused,
        }
        for record in microcks.imports
    ]
    block["flush_delay_s"] = float(microcks.flush_delay_s)


class ModelStage:
    """The journey's Arazzo: the provided one, or one generated from the recording (P05)."""

    name = "model"

    def run(self, context: dict[str, Any]) -> StageResult:
        runtime = context["runtime"]
        config = runtime.config
        run_dir = runtime.run_dir
        folder = run_dir / "arazzo"
        folder.mkdir(parents=True, exist_ok=True)
        state: dict[str, Any] = {}
        problems, lines = [], []
        target_openapi = (config.get("target") or {}).get("openapi")
        for journey in runtime.journeys:
            journey_id = str(journey["id"])
            destination = folder / f"{journey_id}.arazzo.yaml"
            if journey.get("arazzo"):
                _copy_arazzo(Path(journey["arazzo"]), destination)
                load_arazzo(destination, policy=runtime.policy)
                state[journey_id] = {"file": run_path(run_dir, destination), "origin": "arazzo", "inputs": None, "links": [], "warnings": []}
                lines.append(f"{journey_id}: provided Arazzo")
                continue
            recording = recording_path(run_dir, journey_id, "record")
            entries = _entries(recording)
            if not entries:
                problems.append(f"{journey_id}: no recording to model (run the record stage)")
                continue
            source_url = _source_url(target_openapi, run_dir, folder)
            generated = generate_workflow(
                entries,
                journey=journey_id,
                source_name="api",
                source_url=source_url,
                min_value_length=int(config["analysis"].get("min_value_length", 4)),
                min_link_confidence=str(config["analysis"].get("min_link_confidence", "medium")),
            )
            workflow = generated.document["workflows"][0]
            if not workflow.get("steps"):
                problems.append(f"{journey_id}: " + "; ".join(generated.warnings or ["nothing to model"]))
                continue
            if generated.openapi is not None:
                write_yaml(folder / f"{journey_id}.openapi.yaml", generated.openapi)
            write_yaml(destination, generated.document)
            inputs_file = None
            if generated.inputs:
                inputs_file = write_yaml(folder / f"{journey_id}.inputs.yaml", {"inputs": generated.inputs})
            load_arazzo(destination, policy=runtime.policy)
            state[journey_id] = {
                "file": run_path(run_dir, destination),
                "origin": "generated",
                "inputs": run_path(run_dir, inputs_file) if inputs_file else None,
                "links": [link.to_json() for link in generated.links],
                "warnings": list(generated.warnings),
            }
            for warning in generated.warnings:
                runtime.notices.append(f"Journey {journey_id}: {warning}")
            lines.append(f"{journey_id}: generated, {plural(len(workflow['steps']), 'step')}, {plural(len(generated.links), 'link')}")
        documents = [run_dir / item["file"] for item in state.values()]
        notices = lint_arazzo(documents) if documents else []
        by_name = {notice.file: notice for notice in notices}
        for journey_id, item in state.items():
            notice = by_name.get(Path(item["file"]).name)
            item["lint"] = (
                {"status": notice.status, "message": notice.message, "findings": list(notice.findings or [])}
                if notice
                else {"status": "skipped", "message": "not linted", "findings": []}
            )
        write_json(run_dir / MODEL_FILE, state)
        lint = sorted({item["lint"]["status"] for item in state.values()})
        message = "; ".join(lines) or "no journey modelled"
        if lint:
            message += f" (lint: {', '.join(lint)})"
        if problems:
            return StageResult("partial", message + " | " + "; ".join(problems), next_command=next_command(self.name, run_dir))
        return StageResult("ok", message, next_command=next_command(self.name, run_dir))


def _external_references(value: Any) -> bool:
    if isinstance(value, Mapping):
        reference = value.get("$ref")
        if isinstance(reference, str) and not reference.startswith("#"):
            return True
        return any(_external_references(child) for child in value.values())
    if isinstance(value, list):
        return any(_external_references(child) for child in value)
    return False


def run_local_copy(source: Path, run_dir: Path) -> Path | None:
    """A copy of a single-file API description in the run's ``contracts/`` folder.

    The Arazzo then names ``../contracts/<file>``, so a run folder (CI artefact,
    fallback run) is self-contained and never reveals the local directory
    layout. A description with external ``$ref`` stays where it is.
    """

    try:
        if not source.is_file() or _external_references(load_document(source)):
            return None
        content = source.read_bytes()
    except (OSError, InputError, ValueError):
        return None
    contracts = run_dir / "contracts"
    contracts.mkdir(parents=True, exist_ok=True)
    destination = contracts / source.name
    if destination.exists() and destination.read_bytes() != content:
        destination = contracts / f"source-{source.name}"
    destination.write_bytes(content)
    return destination


def _source_url(target_openapi: Any, run_dir: Path, folder: Path) -> str | None:
    if not target_openapi:
        return None
    if "://" in str(target_openapi):
        return str(target_openapi)
    copy = run_local_copy(Path(target_openapi), run_dir)
    return relative(copy or Path(target_openapi), folder)


def _copy_arazzo(source: Path, destination: Path) -> None:
    """Copy a provided Arazzo; relative source URLs point to run-local copies, or stay valid."""

    if not source.is_file():
        raise InputError(f"The Arazzo file {source} does not exist.", fix="Fix journeys[].arazzo.")
    data = load_document(source)
    run_dir = destination.parent.parent
    for description in data.get("sourceDescriptions") or []:
        url = str(description.get("url") or "")
        if url and "://" not in url:
            original = source.parent / url
            copy = run_local_copy(original, run_dir) if description.get("type", "openapi") == "openapi" else None
            description["url"] = relative(copy or original, destination.parent)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == ".json":
        shutil.copyfile(source, destination.with_suffix(".source.json"))
    write_yaml(destination, data)


class ReplayStage:
    """Replays each journey's Arazzo ``repeat`` times through the ingress route (P05-T03)."""

    name = "replay"

    def run(self, context: dict[str, Any]) -> StageResult:
        from greenapi.arazzo.runner import load_inputs
        from greenapi.sources import _workflow_for

        runtime = context["runtime"]
        run_dir = runtime.run_dir
        model = model_state(run_dir)
        if not model:
            return StageResult("failed", "no modelled journey (run the model stage first)", exit_code=5,
                               next_command=f"greenapi model --resume {run_dir}")
        runtime.ensure_target()
        proxy = runtime.proxy
        microcks = runtime.microcks
        lines, problems = [], []
        for journey in runtime.journeys:
            journey_id = str(journey["id"])
            item = model.get(journey_id)
            if not item:
                problems.append(f"{journey_id}: not modelled")
                continue
            document = load_arazzo(run_dir / item["file"], policy=runtime.policy)
            inputs = {}
            if item.get("inputs"):
                inputs.update(load_inputs(str(run_dir / item["inputs"])))
            inputs.update(runtime.journey_inputs(journey))
            runner = runtime.journey_runner(document, journey_id)
            workflow_id = _workflow_for(document, journey_id)
            before = microcks.snapshot() if microcks else {}
            proxy.open_session(f"{journey_id}.replay", path=recording_path(run_dir, journey_id, "replay"), journey=journey_id)
            runs = []
            try:
                for index in range(1, runtime.repeat(journey) + 1):
                    runs.append(runner.run(workflow_id, inputs, run_index=index).to_json())
            finally:
                session = proxy.close_session()
            delta: dict[str, int] = {}
            if microcks:
                counted = microcks.session_delta(before)
                for dependency, (name, version) in microcks.services.items():
                    if f"{name}:{version}" in counted and not dependency.endswith("@variant"):
                        delta[dependency] = counted[f"{name}:{version}"]
            write_json(
                replay_state_path(run_dir, journey_id),
                {
                    "journey": journey_id,
                    "runs": runs,
                    "microcks_delta": delta,
                    "target": runtime.target_status,
                    "routes": {name: route.url for name, route in proxy.routes.items()},
                    "late_entries": session.late,
                },
            )
            failed = [run for run in runs if run["status"] != "ok"]
            lines.append(f"{journey_id}: {len(runs) - len(failed)}/{len(runs)} runs ok, {plural(len(session.entries), 'recorded call')}")
            if failed:
                problems.append(f"{journey_id}: {failed[0]['reason']}")
            runtime.observers["runner"] = "ok"
        runtime.wait_for_traces()
        message = "; ".join(lines) or "no journey replayed"
        if problems:
            return StageResult("partial", message + " | " + "; ".join(problems), next_command=next_command(self.name, run_dir))
        return StageResult("ok", message, next_command=next_command(self.name, run_dir))


def replay_state(run_dir: Path, journey: str) -> dict[str, Any]:
    return read_json(replay_state_path(run_dir, journey), {}) or {}
