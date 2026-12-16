from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping

from greenapi.config import LoadedConfig
from greenapi.plugins import StageResult
from greenapi.schema import validate_schema

RUN_DIRECTORIES = (
    "endpoints",
    "arazzo",
    "plans",
    "contracts",
    "logs",
    "recordings",
    "traces",
)
OBSERVER_STATUSES = {"ok", "skipped", "failed", "shared"}


class RunStoreError(ValueError):
    """Raised when a run artifact violates its contract."""


def _utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise RunStoreError("Run timestamps must include a timezone.")
    return current.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".greenapi-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(value, temporary_file, indent=2, sort_keys=True)
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunStoreError(f"Cannot read run artifact {path}: {error}") from error
    if not isinstance(value, dict):
        raise RunStoreError(f"Run artifact {path} must contain a JSON object.")
    return value


def _validate_artifact(value: Mapping[str, Any], schema_name: str) -> None:
    schema_path = files("greenapi.resources").joinpath(schema_name)
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = validate_schema(value, schema)
    if errors:
        raise RunStoreError("\n".join(errors))


def _empty_journeys_report(
    *,
    run_id: str,
    profile: str,
    timestamp: str,
    tool_version: str,
    config: Mapping[str, Any],
    observers: Mapping[str, str],
    fallback: bool,
    exit_code: int,
    partial: bool,
    reasons: list[str],
) -> dict[str, Any]:
    methodology = config.get("methodology", {})
    endpoints = config.get("endpoints", {})
    return {
        "schema": "greenapi.journeys/v1",
        "tool": {"name": "greenapi", "version": tool_version},
        "run": {
            "id": run_id,
            "profile": profile,
            "timestamp": timestamp,
            "fallback": fallback,
            "partial": partial,
            "observers": {
                name: observers.get(name, "skipped")
                for name in ("runner", "recorder", "traces", "microcks")
            },
        },
        "methodology": {
            "functional_unit": "completed journey",
            "network_kwh_per_gb": methodology.get("network_kwh_per_gb", {}),
            "server_power_w": methodology.get("server_power_w", {}),
            "carbon_intensity_g_per_kwh": methodology.get(
                "carbon_intensity_g_per_kwh", {}
            ),
            "mock_wh_per_call": methodology.get("mock_wh_per_call", 0),
            "embodied": (
                "excluded; deviation from ISO/IEC 21031, which requires embodied emissions"
            ),
        },
        "endpoints": {
            "status": "skipped",
            "score": None,
            "min_score": endpoints.get("min_score"),
            "report": None,
            "dashboard": None,
        },
        "journeys": [],
        "microcks": {
            "version": None,
            "instance": None,
            "imported": [],
            "invocations_delta": {},
            "cross_check": "skipped",
        },
        "adr": {"status": "skipped", "results": []},
        "verdict": {
            "status": "passed" if exit_code == 0 else "failed",
            "exit_code": exit_code,
            "reasons": reasons,
        },
    }


@dataclass
class RunDirectory:
    path: Path
    reports_root: Path
    config: Mapping[str, Any]
    keep_recordings: bool

    @property
    def run_id(self) -> str:
        return self.path.name

    @property
    def manifest_path(self) -> Path:
        return self.path / "run.json"

    @property
    def report_path(self) -> Path:
        return self.path / "journeys-report.json"

    def record_stage(
        self,
        name: str,
        result: StageResult,
        *,
        started_at: datetime,
        ended_at: datetime,
    ) -> None:
        started = _utc(started_at)
        ended = _utc(ended_at)
        duration = (ended - started).total_seconds()
        if duration < 0:
            raise RunStoreError("Stage end time cannot be before its start time.")
        if result.status not in {"ok", "skipped", "partial", "failed"}:
            raise RunStoreError(f"Unsupported stage status: {result.status}")

        manifest = _read_json(self.manifest_path)
        manifest["stages"][name] = {
            "status": result.status,
            "started_at": _iso(started),
            "ended_at": _iso(ended),
            "duration_s": duration,
            "message": result.message,
            "next_command": result.next_command,
        }
        _validate_artifact(manifest, "run.schema.json")
        _write_json(self.manifest_path, manifest)

    def finalize(
        self,
        exit_code: int,
        *,
        fallback: bool = False,
        observers: Mapping[str, str] | None = None,
        journeys_report: Mapping[str, Any] | None = None,
        ended_at: datetime | None = None,
        reasons: list[str] | None = None,
    ) -> None:
        if exit_code not in {0, 1, 2, 3, 4, 5, 6, 130}:
            raise RunStoreError(f"Unsupported run exit code: {exit_code}")
        ended = _utc(ended_at)
        manifest = _read_json(self.manifest_path)
        started = datetime.fromisoformat(
            manifest["run"]["started_at"].replace("Z", "+00:00")
        )
        duration = (ended - started).total_seconds()
        if duration < 0:
            raise RunStoreError("Run end time cannot be before its start time.")

        observer_status = dict(manifest["observers"])
        if observers:
            for name, status in observers.items():
                if status not in OBSERVER_STATUSES:
                    raise RunStoreError(f"Unsupported observer status: {status}")
                observer_status[name] = status
        manifest["run"]["ended_at"] = _iso(ended)
        manifest["run"]["duration_s"] = duration
        manifest["observers"] = observer_status
        manifest["fallback"] = fallback
        manifest["exit_code"] = exit_code
        _validate_artifact(manifest, "run.schema.json")

        report = dict(
            journeys_report
            or _empty_journeys_report(
                run_id=self.run_id,
                profile=manifest["run"]["profile"],
                timestamp=manifest["run"]["timestamp"],
                tool_version=manifest["tool"]["version"],
                config=self.config,
                observers=observer_status,
                fallback=fallback,
                exit_code=exit_code,
                partial=exit_code == 4,
                reasons=reasons
                if reasons is not None
                else ([] if exit_code == 0 else [f"Pipeline exited with code {exit_code}."]),
            )
        )
        report["run"] = dict(report["run"])
        report["run"]["fallback"] = fallback
        report["run"]["partial"] = exit_code == 4 or any(
            stage["status"] == "partial" for stage in manifest["stages"].values()
        )
        report["run"]["observers"] = {
            name: observer_status.get(name, "skipped")
            for name in ("runner", "recorder", "traces", "microcks")
        }
        report["verdict"] = {
            "status": "passed" if exit_code == 0 else "failed",
            "exit_code": exit_code,
            "reasons": reasons
            if reasons is not None
            else ([] if exit_code == 0 else [f"Pipeline exited with code {exit_code}."]),
        }
        _validate_artifact(report, "journeys-report.schema.json")
        _write_json(self.report_path, report)
        _write_json(self.manifest_path, manifest)

        if exit_code == 0 and not self.keep_recordings:
            self._remove_raw_artifacts()

    def _remove_raw_artifacts(self) -> None:
        for name in ("recordings", "traces"):
            artifact_path = self.path / name
            if artifact_path.is_symlink():
                artifact_path.unlink()
            elif artifact_path.is_dir():
                shutil.rmtree(artifact_path)


def create_run_directory(
    reports_root: Path | str,
    config: LoadedConfig,
    *,
    tool_version: str,
    timestamp: datetime | None = None,
) -> RunDirectory:
    profile = config.values["profile"]
    started = _utc(timestamp)
    run_id = f"{started.strftime('%Y%m%d-%H%M%S')}-{profile}"
    root = Path(reports_root).expanduser().resolve()
    run_path = root / "runs" / run_id
    try:
        run_path.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise RunStoreError(f"Run directory already exists: {run_path}") from error

    for name in RUN_DIRECTORIES:
        (run_path / name).mkdir()
    started_text = _iso(started)
    manifest = {
        "tool": {"name": "greenapi", "version": tool_version},
        "run": {
            "id": run_id,
            "profile": profile,
            "timestamp": started_text,
            "started_at": started_text,
            "ended_at": None,
            "duration_s": None,
        },
        "config": config.redacted(),
        "images": {},
        "java_agent": None,
        "stages": {},
        "observers": {
            "runner": "skipped",
            "recorder": "skipped",
            "traces": "skipped",
            "microcks": "skipped",
        },
        "fallback": False,
        "exit_code": None,
    }
    _validate_artifact(manifest, "run.schema.json")
    _write_json(run_path / "run.json", manifest)
    report = _empty_journeys_report(
        run_id=run_id,
        profile=profile,
        timestamp=started_text,
        tool_version=tool_version,
        config=config.values,
        observers=manifest["observers"],
        fallback=False,
        exit_code=6,
        partial=True,
        reasons=["Run has not completed."],
    )
    _validate_artifact(report, "journeys-report.schema.json")
    _write_json(run_path / "journeys-report.json", report)

    root.mkdir(parents=True, exist_ok=True)
    index_path = root / "index.json"
    if index_path.exists():
        index = _read_json(index_path)
        if index.get("schema") != "greenapi.run-index/v1" or not isinstance(
            index.get("runs"), list
        ):
            raise RunStoreError(f"Run history index has an invalid shape: {index_path}")
    else:
        index = {"schema": "greenapi.run-index/v1", "runs": []}
    if not any(item.get("id") == run_id for item in index["runs"] if isinstance(item, dict)):
        index["runs"].append(
            {"id": run_id, "profile": profile, "timestamp": started_text}
        )
    _write_json(index_path, index)
    _write_json(root / "latest.json", {"run_id": run_id, "path": f"runs/{run_id}"})
    return RunDirectory(
        path=run_path,
        reports_root=root,
        config=config.values,
        keep_recordings=bool(config.values["safety"]["keep_recordings"]),
    )
