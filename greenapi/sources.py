"""Traffic sources of the record stage (P04-T06).

Each source is a ``traffic_source`` plugin with ``run(context)``. The record
stage opens the recording session around a live source; the ``har`` source
imports external calls from a file and needs no live service.

``context`` holds ``runtime`` (:class:`greenapi.runtime.Runtime`), ``journey``
(its configuration entry) and ``recording`` (the HAR path to write).
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from greenapi.errors import EnvironmentProblem, InputError
from greenapi.har import EntryBuilder, exchange_from_har, iter_entries, load_har, write_har
from greenapi.openapi import operation_index
from greenapi.safety import PathTemplater, openapi_path_templates

SOURCES = ("arazzo", "command", "manual", "har")
STATIC_TYPES = ("text/html", "text/css", "javascript", "image/", "font/", "audio/", "video/")


@dataclass
class SourceResult:
    source: str
    message: str
    live: bool = True
    imported: int = 0
    failed: bool = False


def choose_source(config: Mapping[str, Any], journey: Mapping[str, Any]) -> str:
    """``record.source``; ``auto`` picks arazzo, then command, then manual."""

    source = str(config["record"].get("source") or "auto")
    if source != "auto":
        return source
    if journey.get("arazzo"):
        return "arazzo"
    if config["record"].get("command"):
        return "command"
    return "manual"


class CommandSource:
    """Runs ``record.command`` with ``GREENAPI_BASE_URL`` set to the ingress route."""

    name = "command"
    live = True

    def run(self, context: Mapping[str, Any]) -> SourceResult:
        runtime = context["runtime"]
        journey = context["journey"]
        command = runtime.config["record"].get("command")
        if not command:
            raise InputError(
                "record.source is command but record.command is not set.",
                fix="Set record.command to the command that plays the journey (tests, Newman, a script).",
            )
        timeout = float(runtime.config["record"].get("timeout_s") or 120)
        environment = dict(runtime.environment)
        environment.update(
            {
                "GREENAPI_BASE_URL": runtime.ingress_url(),
                "GREENAPI_JOURNEY": str(journey["id"]),
                "GREENAPI_RUN_ID": runtime.run_id,
            }
        )
        if journey.get("inputs"):
            environment["GREENAPI_INPUTS"] = str(journey["inputs"])
        log = runtime.run_dir / "logs" / f"record-{journey['id']}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("w", encoding="utf-8") as handle:
            try:
                completed = subprocess.run(
                    str(command), shell=True, cwd=str(runtime.base_dir), env=environment,
                    stdout=handle, stderr=subprocess.STDOUT, timeout=timeout, check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise EnvironmentProblem(
                    f"record.command did not finish within {timeout:g} s for journey {journey['id']}.",
                    fix=f"Raise record.timeout_s, or read logs/{log.name}.",
                ) from error
        if completed.returncode != 0:
            return SourceResult(
                self.name,
                f"record.command exited with code {completed.returncode}; see logs/{log.name}",
                failed=True,
            )
        return SourceResult(self.name, f"record.command played the journey (log: logs/{log.name})")


class ManualSource:
    """Keeps the routes open until Enter or ``record.timeout_s`` and prints the ingress URL."""

    name = "manual"
    live = True

    def run(self, context: Mapping[str, Any]) -> SourceResult:
        runtime = context["runtime"]
        journey = context["journey"]
        if not runtime.interactive:
            raise InputError(
                f"Journey {journey['id']} would be recorded by hand, but this run is non-interactive.",
                fix="Set record.source to command, har or arazzo, or give the journey an Arazzo file (journeys[].arazzo).",
            )
        timeout = float(runtime.config["record"].get("timeout_s") or 120)
        url = runtime.ingress_url()
        runtime.out(f"Play journey {journey['id']} against {url} (instead of {runtime.config['target']['url']}).")
        runtime.out(f"Press Enter when it is done; recording stops by itself after {timeout:g} s.")
        reader = runtime.hooks.read_line or input
        done = threading.Event()

        def wait() -> None:
            try:
                reader("")
            except (EOFError, OSError):
                pass
            finally:
                done.set()

        threading.Thread(target=wait, name="greenapi-manual-record", daemon=True).start()
        finished = done.wait(timeout)
        how = "ended with Enter" if finished else f"ended after the {timeout:g} s timeout"
        return SourceResult(self.name, f"manual recording {how}")


class HarSource:
    """Imports a HAR file (a browser export) as the journey's external calls."""

    name = "har"
    live = False

    def run(self, context: Mapping[str, Any]) -> SourceResult:
        runtime = context["runtime"]
        journey = context["journey"]
        path = runtime.config["record"].get("har")
        if not path:
            raise InputError("record.source is har but record.har is not set.", fix="Set record.har to the HAR file to import.")
        document = load_har(path)
        target_doc = runtime.target_document()
        templates = openapi_path_templates(target_doc) if target_doc else []
        operations = operation_index(target_doc) if target_doc else {}
        builder = EntryBuilder(
            runtime.hasher,
            runtime.policy,
            templater=PathTemplater(tuple(templates)),
            operations=operations,
            dictionary=runtime.dictionary(),
        )
        target = urlsplit(str(runtime.config["target"]["url"]))
        known_paths = [PathTemplater((template,)) for template in templates]
        entries = []
        skipped = 0
        for raw in iter_entries(document):
            exchange = exchange_from_har(raw)
            parts = urlsplit(exchange.url)
            same_origin = (parts.hostname, parts.port) == (target.hostname, target.port)
            documented = any(t.template(parts.path or "/")[0] in templates for t in known_paths)
            content_type = next((value.lower() for name, value in exchange.response_headers if name.lower() == "content-type"), "")
            static = any(marker in content_type for marker in STATIC_TYPES)
            if static or not (same_origin or documented):
                skipped += 1
                continue
            entries.append(
                builder.build(
                    exchange,
                    route="ingress",
                    direction="ingress",
                    service=str(runtime.config["project"]["name"]),
                    mode="real",
                    session=f"{journey['id']}.record",
                    journey=str(journey["id"]),
                    seq=len(entries) + 1,
                )
            )
        recording = Path(context["recording"])
        write_har(
            recording,
            entries,
            session=f"{journey['id']}.record",
            journey=str(journey["id"]),
            capture_bodies=runtime.policy.capture_bodies,
            values="keyed hashes; the per-run key is never written",
            imported_from="har",
        )
        message = f"imported {len(entries)} external call(s) from {Path(path).name}"
        if skipped:
            message += f", skipped {skipped} other request(s)"
        message += "; internal calls need a live run (replay)"
        return SourceResult(self.name, message, live=False, imported=len(entries))


class ArazzoSource:
    """Replays the journey's existing Arazzo workflow once through the ingress route."""

    name = "arazzo"
    live = True

    def run(self, context: Mapping[str, Any]) -> SourceResult:
        from greenapi.arazzo.model import load_arazzo

        runtime = context["runtime"]
        journey = context["journey"]
        path = journey.get("arazzo")
        if not path:
            raise InputError(
                f"record.source is arazzo but journey {journey['id']} has no Arazzo file.",
                fix=f"Set journeys[{journey['id']}].arazzo, or choose another record.source.",
            )
        document = load_arazzo(path, policy=runtime.policy)
        runner = runtime.journey_runner(document, str(journey["id"]))
        workflow_id = _workflow_for(document, str(journey["id"]))
        run = runner.run(workflow_id, runtime.journey_inputs(journey), run_index=0)
        if run.status != "ok":
            return SourceResult(self.name, f"the Arazzo workflow failed while recording: {run.reason}", failed=True)
        return SourceResult(self.name, f"replayed workflow {run.workflow_id} once ({len(run.attempts)} call(s))")


def _workflow_for(document: Any, journey: str) -> str | None:
    workflows = document.data.get("workflows") or []
    for workflow in workflows:
        if workflow.get("workflowId") == journey:
            return journey
    return None


BUILT_IN_SOURCES = {
    "arazzo": ArazzoSource(),
    "command": CommandSource(),
    "manual": ManualSource(),
    "har": HarSource(),
}


def register_sources(registry: Any) -> None:
    for name, source in BUILT_IN_SOURCES.items():
        registry.register("traffic_source", name, source)
