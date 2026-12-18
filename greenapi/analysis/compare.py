"""Compare two journeys reports (P07-T04).

By journey id and dependency operation: metrics, signals that appeared or
disappeared, budget status, and, when the first run carries a simulation, the
gap between the simulated delta and the measured delta. The ``comparison``
object feeds ``greenapi compare --json``, the dashboard and the regression gate.
"""

from __future__ import annotations

from typing import Any, Mapping

METRICS = ("external_calls", "internal_calls", "db_calls", "fan_out", "wire_bytes", "decoded_bytes", "latency_ms", "exclusive_ms")


def _change(a: float | None, b: float | None) -> dict[str, Any]:
    if a is None or b is None:
        return {"a": a, "b": b, "delta": None, "pct": None}
    delta = round(b - a, 3)
    return {"a": a, "b": b, "delta": delta, "pct": round(delta / a * 100.0, 1) if a else None}


def _signal_key(signal: Mapping[str, Any]) -> str:
    evidence = signal.get("evidence") or {}
    where = " ".join(str(evidence.get(key)) for key in ("service", "operation", "step") if evidence.get(key))
    return f"{signal['kind']} {where}".strip()


def _dependency_calls(journey: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    found: dict[str, dict[str, float]] = {}
    for step in journey.get("steps") or []:
        for call in step.get("internal_calls") or []:
            key = f"{call['service']} {call['operation']}"
            item = found.setdefault(key, {"calls": 0, "wire_bytes": 0})
            item["calls"] += 1
            item["wire_bytes"] += call.get("wire_bytes") or 0
    return found


def _simulation_gap(simulated: Mapping[str, Any], a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Simulated dependency-call delta against the measured one, in percent of the simulated delta."""

    gap = {}
    measured_calls = (b["metrics"].get("internal_calls") or 0) - (a["metrics"].get("internal_calls") or 0)
    measured_bytes = sum(item["wire_bytes"] for item in _dependency_calls(b).values()) - sum(
        item["wire_bytes"] for item in _dependency_calls(a).values()
    )
    for metric, measured in (("calls", measured_calls), ("wire_bytes", measured_bytes)):
        expected = (simulated.get("delta") or {}).get(metric)
        if expected is None:
            continue
        gap[metric] = {
            "simulated_delta": expected,
            "measured_delta": measured,
            "gap_pct": round((measured - expected) / abs(expected) * 100.0, 1) if expected else None,
        }
    return gap


def compare_reports(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    journeys_a = {j["id"]: j for j in a.get("journeys") or []}
    journeys_b = {j["id"]: j for j in b.get("journeys") or []}
    journeys = []
    for journey_id in sorted(set(journeys_a) | set(journeys_b)):
        left, right = journeys_a.get(journey_id), journeys_b.get(journey_id)
        if left is None or right is None:
            journeys.append({"id": journey_id, "presence": "only_b" if left is None else "only_a"})
            continue
        signals_a = {_signal_key(s): s["kind"] for s in left.get("signals") or []}
        signals_b = {_signal_key(s): s["kind"] for s in right.get("signals") or []}
        deps_a, deps_b = _dependency_calls(left), _dependency_calls(right)
        item: dict[str, Any] = {
            "id": journey_id,
            "presence": "both",
            "status": {"a": left.get("status"), "b": right.get("status")},
            "metrics": {name: _change(left["metrics"].get(name), right["metrics"].get(name)) for name in METRICS},
            "energy_wh": _change(
                ((left.get("footprint") or {}).get("energy_wh") or {}).get("value"),
                ((right.get("footprint") or {}).get("energy_wh") or {}).get("value"),
            ),
            "dependencies": [
                {
                    "operation": key,
                    "calls": _change((deps_a.get(key) or {}).get("calls", 0), (deps_b.get(key) or {}).get("calls", 0)),
                    "wire_bytes": _change((deps_a.get(key) or {}).get("wire_bytes", 0), (deps_b.get(key) or {}).get("wire_bytes", 0)),
                }
                for key in sorted(set(deps_a) | set(deps_b))
            ],
            "signals": {
                "appeared": sorted(set(signals_b) - set(signals_a)),
                "disappeared": sorted(set(signals_a) - set(signals_b)),
                "persisting": sorted(set(signals_a) & set(signals_b)),
            },
            "budget": {"a": (left.get("budget") or {}).get("status"), "b": (right.get("budget") or {}).get("status")},
        }
        if left.get("simulation"):
            item["simulation_gap"] = _simulation_gap(left["simulation"], left, right)
        journeys.append(item)
    return {
        "schema": "greenapi.comparison/v1",
        "a": {key: (a.get("run") or {}).get(key) for key in ("id", "profile", "timestamp")},
        "b": {key: (b.get("run") or {}).get(key) for key in ("id", "profile", "timestamp")},
        "journeys": journeys,
    }


def render_comparison(comparison: Mapping[str, Any]) -> str:
    lines = [f"Compare {comparison['a'].get('id')} -> {comparison['b'].get('id')}"]
    for journey in comparison["journeys"]:
        if journey["presence"] != "both":
            lines.append(f"\n{journey['id']}: only in run {'A' if journey['presence'] == 'only_a' else 'B'}")
            continue
        lines.append(f"\n{journey['id']} ({journey['status']['a']} -> {journey['status']['b']}, budget {journey['budget']['a']} -> {journey['budget']['b']})")
        for name, change in journey["metrics"].items():
            if change["delta"] in (None, 0):
                continue
            pct = f" ({change['pct']:+.1f} %)" if change["pct"] is not None else ""
            lines.append(f"  {name}: {change['a']} -> {change['b']}{pct}")
        for label in ("appeared", "disappeared"):
            for key in journey["signals"][label]:
                lines.append(f"  signal {label}: {key}")
        for metric, gap in (journey.get("simulation_gap") or {}).items():
            pct = f"{gap['gap_pct']:+.1f} %" if gap["gap_pct"] is not None else "n/a"
            lines.append(f"  simulated vs measured {metric}: {gap['simulated_delta']} vs {gap['measured_delta']} (gap {pct})")
    return "\n".join(lines)
