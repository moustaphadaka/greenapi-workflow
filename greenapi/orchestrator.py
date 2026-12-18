"""``greenapi run`` (P10-T01): preflight, lock, services, stages, teardown, verdict.

One line per stage states the result, the key figure and the next command;
the last line states the verdict, the exit code and the dashboard path.
"""

from __future__ import annotations

import json
import sys
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from greenapi import __version__
from greenapi.config import LoadedConfig
from greenapi.doctor import DoctorContext, preflight
from greenapi.errors import EXIT_INTERRUPTED, GreenapiError
from greenapi.lock import RunLock, lock_path
from greenapi.pipeline import STAGE_ORDER, combine_exit_codes, run_pipeline, select_stages
from greenapi.plugins import PluginError, PluginNotFoundError, Registry, StageResult, load_plugins
from greenapi.run_store import (
    RunDirectory,
    RunStoreError,
    create_run_directory,
    latest_run,
    open_run_directory,
    prune_runs,
    purge_raw_artifacts,
)
from greenapi.runtime import Hooks, Runtime
from greenapi.stages import register_built_ins

DOWNSTREAM_STAGES = {"mock", "model", "replay", "analyze", "simulate", "gate"}


@dataclass
class RunOptions:
    only: list[str] | None = None
    skip: list[str] = field(default_factory=list)
    from_stage: str | None = None
    to_stage: str | None = None
    resume: Path | None = None
    baseline: Path | None = None
    run_root: Path | None = None
    json_output: bool = False
    interactive: bool = True
    open_report: bool | None = None
    single_stage: str | None = None
    preflight: bool = True
    # Called after each stage, services still running: greenapi demo pauses there for the speaker.
    after_stage: Callable[[str, StageResult], None] | None = None


def build_registry(config: LoadedConfig) -> Registry:
    registry = register_built_ins(Registry())
    return load_plugins(config.values["plugins"], registry)


def _say(stream: TextIO, line: str) -> None:
    print(line, file=stream, flush=True)


def _resume_selection(run: RunDirectory, stages: Sequence[str]) -> str | None:
    statuses = run.stage_statuses()
    for name in stages:
        if statuses.get(name) not in ("ok", "skipped"):
            return name
    return None


def execute(
    config: LoadedConfig,
    options: RunOptions,
    *,
    hooks: Hooks | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    doctor_context: Callable[[Sequence[str]], DoctorContext] | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    values = config.values
    try:
        registry = build_registry(config)
    except (ImportError, PluginError) as error:
        _say(err, str(error))
        return 6 if isinstance(error, PluginNotFoundError) else 5

    report_root = options.run_root or Path(values["report"]["dir"])
    resume = options.resume
    if resume is None and options.single_stage in DOWNSTREAM_STAGES:
        resume = latest_run(report_root)
        if resume is None:
            _say(err, f"No earlier run in {report_root} to continue with '{options.single_stage}'.")
            _say(err, "  Fix: run 'greenapi run' first, or pass --resume RUN_DIR.")
            return 5
        _say(err, f"Continuing the latest run: {resume}")

    disabled = [name for name, enabled in values["stages"].items() if not enabled]
    try:
        selected = select_stages(
            only=options.only, skip=[*options.skip, *disabled], from_stage=options.from_stage, to_stage=options.to_stage
        )
    except PluginError as error:
        _say(err, str(error))
        return 5
    try:
        if resume is not None:
            run = open_run_directory(resume, config)
            explicit = options.only or options.from_stage or options.to_stage
            if not explicit:
                first = _resume_selection(run, selected)
                if first is None:
                    _say(err, f"Every stage of {run.run_id} completed; nothing to resume.")
                    previous = json.loads(run.report_path.read_text(encoding="utf-8"))["verdict"]["exit_code"]
                    return int(previous) if previous in (0, 1, 2, 3, 4, 5, 6, 130) else 0
                selected = tuple(name for name in selected if STAGE_ORDER.index(name) >= STAGE_ORDER.index(first))
        else:
            run = create_run_directory(report_root, config, tool_version=__version__)
            if not values["safety"]["keep_recordings"]:
                purge_raw_artifacts(run.reports_root, keep=run.path)
            prune_runs(run.reports_root, int(values["report"].get("keep_runs") or 0), current=run.run_id)
    except RunStoreError as error:
        _say(err, str(error))
        return 6
    if not selected:
        _say(err, "The selected run contains no stages.")
        run.finalize(5, reasons=["The selected run contains no stages."])
        return 5

    runtime = Runtime(
        values,
        run.path,
        base_dir=config.path.parent,
        interactive=options.interactive,
        out=lambda line: _say(err, line),
        hooks=hooks,
        registry=registry,
    )
    report = run.load_report()
    context: dict[str, Any] = {
        "config": values,
        "run_dir": str(run.path),
        "resume": str(resume) if resume else None,
        "baseline": str(options.baseline) if options.baseline else None,
        "runtime": runtime,
        "registry": registry,
        "report": report,
    }
    results: list[tuple[str, StageResult]] = []
    lock = RunLock(lock_path(values), run_id=run.run_id)
    exit_code = 0
    reasons: list[str] = []
    interrupted = False

    def on_start(name: str) -> None:
        _say(err, f"... {name}")

    def on_complete(name: str, result: StageResult, started: Any, ended: Any) -> None:
        run.record_stage(name, result, started_at=started, ended_at=ended)
        results.append((name, result))
        line = f"[{result.status}] {name}: {result.message}"
        if result.next_command and result.status != "failed":
            line += f"  -> next: {result.next_command}"
        _say(err, line)
        try:
            run.save_draft(report, observers=runtime.observers)
        except RunStoreError as error:
            _say(err, f"  (draft report not saved: {error})")
        if options.after_stage is not None:
            options.after_stage(name, result)

    try:
        notice = lock.acquire()
        if notice:
            runtime.notices.append(notice)
        if options.preflight:
            checks = (doctor_context or (lambda stages: DoctorContext(config=values, stages=stages)))(selected)
            for result in preflight(checks):
                if result.status == "warn":
                    runtime.notices.append(f"Preflight: {result.name}: {result.message}")
        pipeline = run_pipeline(
            registry,
            only=list(selected),
            context=context,
            on_stage_complete=on_complete,
            on_stage_start=on_start,
            stage_timeout_s=float(values["services"].get("stage_timeout_s") or 0) or None,
        )
        exit_code = pipeline.exit_code
    except KeyboardInterrupt:
        interrupted = True
        exit_code = EXIT_INTERRUPTED
        reasons.append("Interrupted (Ctrl+C); raw recordings and traces are kept for --resume.")
    except GreenapiError as error:
        exit_code = error.exit_code
        reasons.append(str(error))
        _say(err, error.describe())
    except (PluginError, ImportError) as error:
        exit_code = 6 if isinstance(error, PluginNotFoundError) else 5
        reasons.append(str(error))
        _say(err, str(error))
    finally:
        problems = runtime.close()
        lock.release()

    gate = context.get("gate")
    notices = list(runtime.notices)
    if gate is not None and not interrupted:
        reasons = list(gate.reasons) + reasons
        notices = list(gate.notices) + notices
    for name, result in results:
        if result.status == "failed" and result.exit_code:
            reasons.append(f"{name}: {result.message}")
    notices.extend(f"Teardown: {problem}" for problem in problems)
    microcks = report.setdefault("microcks", {})
    if runtime.microcks_residue:
        microcks["residue"] = list(runtime.microcks_residue)
    exit_code = combine_exit_codes([exit_code] + ([gate.exit_code] if gate is not None and not interrupted else []))
    report["tool"] = {"name": "greenapi", "version": __version__}
    try:
        run.finalize(
            exit_code,
            observers={name: status for name, status in runtime.observers.items() if status != "skipped"},
            journeys_report=report,
            reasons=reasons if exit_code else [],
            notices=notices,
        )
    except RunStoreError as error:
        _say(err, f"The journeys report does not match its schema: {error}")
        run.finalize(6, reasons=[f"Invalid journeys report: {error}"])
        exit_code = 6

    dashboard = _render(run, values, err, registry)
    verdict = "passed" if exit_code == 0 else "failed"
    for notice in notices[:8]:
        _say(err, f"  note: {notice}")
    if options.json_output:
        print(
            json.dumps(
                {
                    "run_id": run.run_id,
                    "run_dir": str(run.path),
                    "stages": [
                        {
                            "stage": name,
                            "status": result.status,
                            "message": result.message,
                            "next_command": result.next_command,
                            "exit_code": result.exit_code,
                        }
                        for name, result in results
                    ],
                    "verdict": verdict,
                    "exit_code": exit_code,
                    "reasons": reasons if exit_code else [],
                    "dashboard": str(dashboard) if dashboard else None,
                },
                indent=2,
            ),
            file=out,
            flush=True,
        )
    else:
        _say(out, f"Run directory: {run.path}")
    location = f" - dashboard: {dashboard}" if dashboard else ""
    _say(out if not options.json_output else err, f"Verdict: {verdict} (exit {exit_code}){location}")
    should_open = options.open_report if options.open_report is not None else bool(values["report"].get("open"))
    if dashboard and should_open and options.interactive and not interrupted:
        try:
            webbrowser.open(Path(dashboard).resolve().as_uri())
        except Exception:  # noqa: BLE001 - opening a browser is a convenience
            pass
    return exit_code


def _render(run: RunDirectory, values: dict[str, Any], err: TextIO, registry: Registry | None = None) -> Path | None:
    from greenapi.render import render_run

    try:
        return render_run(run.path, lang=str(values["report"].get("lang") or "fr"), registry=registry, err=err)
    except Exception as error:  # noqa: BLE001 - a rendering problem must not hide the verdict
        _say(err, f"The dashboard could not be rendered: {error}")
        return None