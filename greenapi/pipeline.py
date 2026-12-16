from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from greenapi.plugins import PluginError, Registry, StageResult

STAGE_ORDER = (
    "endpoints",
    "record",
    "mock",
    "model",
    "replay",
    "analyze",
    "simulate",
    "gate",
)


@dataclass(frozen=True)
class PipelineResult:
    stages: tuple[tuple[str, StageResult], ...]
    exit_code: int


def combine_exit_codes(exit_codes: Sequence[int]) -> int:
    if 130 in exit_codes:
        return 130
    if not exit_codes:
        return 0
    return max(exit_codes)


def select_stages(
    *,
    only: Sequence[str] | None = None,
    skip: Sequence[str] = (),
    from_stage: str | None = None,
    to_stage: str | None = None,
) -> tuple[str, ...]:
    requested = set(only or STAGE_ORDER)
    excluded = set(skip)
    unknown = (requested | excluded) - set(STAGE_ORDER)
    if unknown:
        raise PluginError(f"Unknown stage(s): {', '.join(sorted(unknown))}.")

    start = STAGE_ORDER.index(from_stage) if from_stage else 0
    end = STAGE_ORDER.index(to_stage) if to_stage else len(STAGE_ORDER) - 1
    if start > end:
        raise PluginError("--from stage must not come after --to stage.")
    return tuple(
        name
        for index, name in enumerate(STAGE_ORDER)
        if start <= index <= end and name in requested and name not in excluded
    )


def run_pipeline(
    registry: Registry,
    *,
    only: Sequence[str] | None = None,
    skip: Sequence[str] = (),
    from_stage: str | None = None,
    to_stage: str | None = None,
    context: Mapping[str, Any] | None = None,
    on_stage_complete: (
        Callable[[str, StageResult, datetime, datetime], None] | None
    ) = None,
) -> PipelineResult:
    stages_to_run = select_stages(
        only=only,
        skip=skip,
        from_stage=from_stage,
        to_stage=to_stage,
    )
    if not stages_to_run:
        raise PluginError("The selected run contains no stages.")

    results: list[tuple[str, StageResult]] = []
    exit_codes: list[int] = []
    run_context: dict[str, Any] = dict(context or {})
    for name in stages_to_run:
        stage = registry.get("stage", name)
        run = getattr(stage, "run", None)
        if not callable(run):
            raise PluginError(f"Stage {name!r} does not expose run(context).")
        started_at = datetime.now(timezone.utc)
        result = run(run_context)
        ended_at = datetime.now(timezone.utc)
        if not isinstance(result, StageResult):
            raise PluginError(f"Stage {name!r} did not return a StageResult.")
        if on_stage_complete is not None:
            on_stage_complete(name, result, started_at, ended_at)
        if result.exit_code not in {0, 1, 2, 3, 4, 5, 6, 130}:
            raise PluginError(
                f"Stage {name!r} returned unsupported exit code {result.exit_code}."
            )
        exit_code = result.exit_code
        if result.status == "failed" and exit_code == 0:
            exit_code = 6
        exit_codes.append(exit_code)
        results.append((name, result))
        if result.status == "failed":
            break
    return PipelineResult(tuple(results), combine_exit_codes(exit_codes))
