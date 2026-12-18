"""Before and after on Microcks, like for like (P07-T03).

Both plans run with the same runner, through the same recorder routes, against
the same Microcks instance. The deltas are measured on the recorded entries;
two effects that a mock cannot show are modelled and listed as assumptions:
a conditional request whose ``If-None-Match`` matches the response ETag is
counted as ``304 Not Modified`` (headers only), and a response the client
asked to compress is counted at its local gzip estimate when the mock sent it
uncompressed.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from greenapi.analysis.assembly import exchange_bytes
from greenapi.analysis.footprint import energy_delta, significant

NOT_MODELLED = ["orchestrator CPU", "real database", "network topology"]
LEVEL = "dependency calls on Microcks"


def _g(entry: Mapping[str, Any]) -> Mapping[str, Any]:
    return entry.get("_greenapi") or {}


def measure(entries: Sequence[Mapping[str, Any]], *, model: bool = True) -> tuple[dict[str, Any], dict[str, int]]:
    """Calls, wire bytes and latency of a plan replay; returns the modelled adjustments too."""

    calls = 0
    wire = 0
    latency = 0.0
    adjustments = {"conditional_304": 0, "compression_estimate": 0, "bytes_removed": 0}
    per_operation: dict[str, int] = {}
    for entry in entries:
        meta = _g(entry)
        if meta.get("refused"):
            continue
        calls += 1
        size = exchange_bytes(meta)
        body = max(meta.get("wire_bytes") or 0, 0)
        if model and meta.get("if_none_match") and meta.get("if_none_match") == meta.get("etag"):
            adjustments["conditional_304"] += 1
            adjustments["bytes_removed"] += body
            size -= body
        elif model and "gzip" in (meta.get("accept_encoding") or "").lower() and meta.get("gzip_estimate_bytes") is not None:
            saved = body - int(meta["gzip_estimate_bytes"])
            if saved > 0:
                adjustments["compression_estimate"] += 1
                adjustments["bytes_removed"] += saved
                size -= saved
        wire += size
        latency += float(meta.get("duration_ms") or 0.0)
        key = f"{meta.get('service')} {(entry.get('request') or {}).get('method', '')} {meta.get('path_template')}"
        per_operation[key] = per_operation.get(key, 0) + 1
    return {"calls": calls, "wire_bytes": wire, "latency_ms": round(latency, 3), "per_operation": per_operation}, adjustments


def simulation_block(
    *,
    variant: str,
    baseline_plan: str,
    optimised_plan: str,
    before_entries: Sequence[Mapping[str, Any]],
    after_entries: Sequence[Mapping[str, Any]],
    methodology: Mapping[str, Any],
    applied: Sequence[Mapping[str, Any]] = (),
    resolved_signals: Sequence[str] = (),
) -> dict[str, Any]:
    before, _ = measure(before_entries, model=False)
    after, adjustments = measure(after_entries, model=True)
    delta_calls = after["calls"] - before["calls"]
    delta_bytes = after["wire_bytes"] - before["wire_bytes"]
    delta_latency = round(after["latency_ms"] - before["latency_ms"], 3)
    energy = energy_delta(delta_bytes, 0.0, delta_calls, methodology)
    carbon_coefficient = methodology.get("carbon_intensity_g_per_kwh") or {}
    if carbon_coefficient.get("value") is None:
        carbon = {"value": None, "low": None, "high": None}
    else:
        bounds = [energy["low"] / 1000.0 * carbon_coefficient["low"], energy["high"] / 1000.0 * carbon_coefficient["high"]]
        carbon = {
            "value": significant(energy["value"] / 1000.0 * carbon_coefficient["value"]),
            "low": significant(min(bounds)),
            "high": significant(max(bounds)),
        }
    assumptions = []
    if adjustments["conditional_304"]:
        assumptions.append(
            f"{adjustments['conditional_304']} conditional request(s) counted as 304 Not Modified (headers only): Microcks mocks do not evaluate If-None-Match."
        )
    if adjustments["compression_estimate"]:
        assumptions.append(
            f"{adjustments['compression_estimate']} response(s) counted at the local gzip estimate (level 6): the mock did not compress."
        )
    return {
        "variant": variant,
        "level": LEVEL,
        "baseline_plan": baseline_plan,
        "optimised_plan": optimised_plan,
        "before": {key: before[key] for key in ("calls", "wire_bytes", "latency_ms")},
        "after": {key: after[key] for key in ("calls", "wire_bytes", "latency_ms")},
        "delta": {
            "calls": delta_calls,
            "wire_bytes": delta_bytes,
            "latency_ms": delta_latency,
            "energy_wh": energy,
            "carbon_g": carbon,
            "calls_pct": _pct(delta_calls, before["calls"]),
            "wire_bytes_pct": _pct(delta_bytes, before["wire_bytes"]),
        },
        "not_modelled": list(NOT_MODELLED),
        "projected_budget": {"status": "not_configured", "rules": [], "label": "projected from simulation"},
        "assumptions": assumptions,
        "applied": list(applied),
        "resolved_signals": sorted(set(resolved_signals)),
        "label": "simulated on mocks",
    }


def _pct(delta: float, base: float) -> float | None:
    return round(delta / base * 100.0, 1) if base else None
