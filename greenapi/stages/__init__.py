"""Built-in stages, traffic sources, signal detectors and renderers (registered before plugins)."""

from __future__ import annotations

from typing import Any

from greenapi.stages.evaluate import AnalyzeStage, GateStage, SimulateStage
from greenapi.stages.observe import EndpointsStage, MockStage, ModelStage, RecordStage, ReplayStage

BUILT_IN_STAGES = (
    EndpointsStage(),
    RecordStage(),
    MockStage(),
    ModelStage(),
    ReplayStage(),
    AnalyzeStage(),
    SimulateStage(),
    GateStage(),
)


def register_built_ins(registry: Any) -> Any:
    from greenapi.analysis.signals import register_detectors
    from greenapi.render import register_renderers
    from greenapi.sources import register_sources

    for stage in BUILT_IN_STAGES:
        registry.register("stage", stage.name, stage)
    register_sources(registry)
    register_detectors(registry)
    register_renderers(registry)
    return registry
