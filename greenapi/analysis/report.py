"""Build the per-journey entries of the journeys report from assembled journeys."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from greenapi.analysis.anchors import FIELDS_USED_DEFINITION, attribution
from greenapi.analysis.assembly import AssembledJourney
from greenapi.analysis.footprint import compute_footprint
from greenapi.analysis.signals import assessability


def journey_entry(
    journey: AssembledJourney,
    *,
    signals: Sequence[Mapping[str, Any]],
    methodology: Mapping[str, Any],
    modes: Mapping[str, str],
) -> dict[str, Any]:
    footprint = compute_footprint(journey.components, methodology)
    if journey.status != "completed":
        footprint["notes"].append("The journey did not complete: figures cover the observed runs only.")
    return {
        "id": journey.id,
        "origin": journey.origin,
        "status": journey.status,
        "reason": journey.reason,
        "runs": len(journey.runs),
        "completed_runs": len(journey.completed_runs),
        "metrics": dict(journey.metrics),
        "footprint": footprint,
        "steps": journey.steps_report(),
        "signals": [dict(signal) for signal in signals],
        "assessability": assessability(journey, modes),
        "fields_used_definition": FIELDS_USED_DEFINITION,
        "warnings": list(journey.warnings),
        "uncorrelated_calls": len(journey.uncorrelated),
        "observation": {"traces": journey.has_traces, "database_spans": journey.has_database_spans},
        "simulation": None,
        "budget": {"status": "not_configured", "rules": [], "baseline": None, "regressions": []},
    }


def anchors_attribution() -> dict[str, Any]:
    return attribution()
