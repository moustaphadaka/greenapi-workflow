"""Budgets, regressions and the run verdict (P08-T01).

No composite journey score (D9): the verdict is the budget, physical metrics
first. Exit codes follow the binding contract: 1 endpoint score, 2 ADR,
3 journey budget or regression, 4 incomplete observation in strict mode; the
process returns the highest outcome and the verdict lists every reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from greenapi.analysis.signals import confidence_at_least

TIMING_RULES = frozenset({"max_latency_ms", "max_carbon_g"})
TIMING_METRICS = frozenset({"latency_ms", "carbon_g"})
ADVISORY_TIMING_PROFILES = frozenset({"ci", "lab"})
BUDGET_RULES = ("max_calls", "max_wire_kb", "max_latency_ms", "max_carbon_g")
REGRESSION_METRICS = {
    "calls_pct": "calls",
    "wire_bytes_pct": "wire_bytes",
    "latency_ms_pct": "latency_ms",
    "carbon_g_pct": "carbon_g",
    "db_calls_pct": "db_calls",
}


def journey_values(journey: Mapping[str, Any]) -> dict[str, Any]:
    """The values budgets look at: calls are HTTP calls (external and internal)."""

    metrics = journey.get("metrics") or {}
    carbon = ((journey.get("footprint") or {}).get("carbon_g") or {}).get("high")
    return {
        "calls": (metrics.get("external_calls") or 0) + (metrics.get("internal_calls") or 0),
        "wire_bytes": metrics.get("wire_bytes") or 0,
        "wire_kb": round((metrics.get("wire_bytes") or 0) / 1000.0, 3),
        "latency_ms": metrics.get("latency_ms") or 0,
        "carbon_g": carbon,
        "db_calls": metrics.get("db_calls") or 0,
    }


def timing_advisory(profile: str, budget: Mapping[str, Any]) -> bool:
    return profile in ADVISORY_TIMING_PROFILES and not bool(budget.get("enforce_timing"))


def evaluate_rules(
    values: Mapping[str, Any],
    signals: Sequence[Mapping[str, Any]],
    budget: Mapping[str, Any] | None,
    *,
    min_confidence: str = "high",
    profile: str = "local",
) -> tuple[str, list[dict[str, Any]]]:
    """Budget rules of one journey; returns the status and one entry per rule."""

    if not budget:
        return "not_configured", []
    advisory = timing_advisory(profile, budget)
    mapping = {"max_calls": "calls", "max_wire_kb": "wire_kb", "max_latency_ms": "latency_ms", "max_carbon_g": "carbon_g"}
    rules: list[dict[str, Any]] = []
    for rule in BUDGET_RULES:
        if budget.get(rule) is None:
            continue
        limit = budget[rule]
        actual = values.get(mapping[rule])
        entry: dict[str, Any] = {"rule": rule, "limit": limit, "actual": actual, "advisory": rule in TIMING_RULES and advisory}
        if actual is None:
            entry.update(status="not_evaluated", reason="carbon intensity is not configured" if rule == "max_carbon_g" else "no value")
        elif actual > limit:
            entry["status"] = "advisory" if entry["advisory"] else "failed"
            entry["reason"] = f"{mapping[rule]} {actual} > {limit}" + (" (high bound)" if rule == "max_carbon_g" else "")
        else:
            entry["status"] = "passed"
        rules.append(entry)
    forbidden = list(budget.get("forbid") or [])
    if forbidden:
        counted = [s for s in signals if s["kind"] in forbidden and confidence_at_least(s.get("confidence", "low"), min_confidence)]
        below = [s for s in signals if s["kind"] in forbidden and s not in counted]
        entry = {
            "rule": "forbid",
            "limit": forbidden,
            "actual": sorted({s["kind"] for s in counted}),
            "advisory": False,
            "status": "failed" if counted else "passed",
            "signals": [s["id"] for s in counted],
        }
        if counted:
            entry["reason"] = "forbidden signal(s): " + ", ".join(sorted({s["kind"] for s in counted}))
        if below:
            entry["below_min_confidence"] = [s["id"] for s in below]
        rules.append(entry)
    status = "failed" if any(rule["status"] == "failed" for rule in rules) else "passed"
    return status, rules


def regressions(
    current: Mapping[str, Any],
    baseline: Mapping[str, Any] | None,
    budget: Mapping[str, Any] | None,
    *,
    profile: str = "local",
) -> list[dict[str, Any]]:
    limits = dict((budget or {}).get("regression") or {})
    if not limits or baseline is None:
        return []
    advisory = timing_advisory(profile, budget or {})
    now, before = journey_values(current), journey_values(baseline)
    found = []
    for key, limit in sorted(limits.items()):
        metric = REGRESSION_METRICS.get(key)
        if metric is None or limit is None:
            continue
        a, b = before.get(metric), now.get(metric)
        if a is None or b is None:
            found.append({"metric": metric, "limit_pct": limit, "baseline": a, "current": b, "status": "not_evaluated"})
            continue
        pct = 0.0 if a == b else (float("inf") if a == 0 else (b - a) / a * 100.0)
        entry = {
            "metric": metric,
            "limit_pct": limit,
            "baseline": a,
            "current": b,
            "change_pct": None if pct == float("inf") else round(pct, 2),
            "advisory": metric in TIMING_METRICS and advisory,
        }
        if pct > limit:
            entry["status"] = "advisory" if entry["advisory"] else "failed"
        else:
            entry["status"] = "passed"
        found.append(entry)
    return found


@dataclass
class GateOutcome:
    exit_codes: list[int] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    partial: bool = False

    def fail(self, code: int, reason: str) -> None:
        self.exit_codes.append(code)
        self.reasons.append(reason)

    @property
    def exit_code(self) -> int:
        return max(self.exit_codes) if self.exit_codes else 0


def gate_journeys(
    report: dict[str, Any],
    budgets: Mapping[str, Any],
    *,
    baseline: Mapping[str, Any] | None,
    baseline_state: str,
    profile: str,
    strict: bool,
    allow_no_baseline: bool,
    min_confidence: str = "high",
    outcome: GateOutcome | None = None,
) -> GateOutcome:
    """Fill each journey's ``budget`` block and collect exit codes and reasons.

    ``baseline_state`` is ``ok``, ``missing`` or ``unreadable``.
    """

    outcome = outcome or GateOutcome()
    baseline_journeys = {j["id"]: j for j in (baseline or {}).get("journeys", []) if isinstance(j, Mapping)}
    if baseline_state != "ok":
        needs_baseline = any((budgets.get(j["id"]) or {}).get("regression") for j in report.get("journeys", []))
        if needs_baseline:
            message = f"No baseline report ({baseline_state}): regression rules pass with a notice."
            if strict and not allow_no_baseline:
                outcome.partial = True
                outcome.fail(4, f"Strict mode: the baseline report is {baseline_state} (set ci.baseline or ci.allow_no_baseline).")
            else:
                outcome.notices.append(message)
    for journey in report.get("journeys", []):
        budget = budgets.get(journey["id"]) or {}
        if journey.get("status") == "failed":
            reason = journey.get("reason") or "failed"
            if strict and reason == "no observation":
                outcome.partial = True
                outcome.fail(4, f"Journey {journey['id']} has no observation (strict mode).")
            else:
                outcome.fail(3, f"Journey {journey['id']} failed: {reason}.")
        status, rules = evaluate_rules(
            journey_values(journey), journey.get("signals") or [], budget, min_confidence=min_confidence, profile=profile
        )
        base = baseline_journeys.get(journey["id"]) if baseline_state == "ok" else None
        found = regressions(journey, base, budget, profile=profile)
        if any(item["status"] == "failed" for item in found):
            status = "failed"
        journey["budget"] = {
            "status": status if (budget or found) else "not_configured",
            "rules": rules,
            "baseline": {"run": (baseline or {}).get("run", {}).get("id"), "metrics": base.get("metrics")} if base else None,
            "regressions": found,
        }
        if journey.get("status") == "failed":
            continue
        for rule in rules:
            if rule["status"] == "failed":
                outcome.fail(3, f"Journey {journey['id']}: {rule['rule']} failed ({rule.get('reason', '')}).")
            elif rule["status"] == "advisory":
                outcome.notices.append(f"Journey {journey['id']}: {rule['rule']} exceeded, advisory in profile {profile} ({rule.get('reason', '')}).")
        for item in found:
            if item["status"] == "failed":
                outcome.fail(3, f"Journey {journey['id']}: {item['metric']} regressed by {item['change_pct']} % (limit {item['limit_pct']} %).")
            elif item["status"] == "advisory":
                outcome.notices.append(f"Journey {journey['id']}: {item['metric']} regression is advisory in profile {profile}.")
        if journey.get("simulation"):
            projected_status, projected_rules = projected_budget(journey, budget, min_confidence=min_confidence, profile=profile)
            journey["simulation"]["projected_budget"] = {
                "status": projected_status,
                "rules": projected_rules,
                "label": "projected from simulation",
            }
    return outcome


def projected_budget(
    journey: Mapping[str, Any],
    budget: Mapping[str, Any] | None,
    *,
    min_confidence: str = "high",
    profile: str = "local",
) -> tuple[str, list[dict[str, Any]]]:
    """Budget on the projected after-state (metrics plus the simulated delta); never changes the exit code."""

    if not budget:
        return "not_configured", []
    simulation = journey.get("simulation") or {}
    delta = simulation.get("delta") or {}
    values = journey_values(journey)
    projected = dict(values)
    projected["calls"] = max(values["calls"] + (delta.get("calls") or 0), 0)
    projected["wire_bytes"] = max(values["wire_bytes"] + (delta.get("wire_bytes") or 0), 0)
    projected["wire_kb"] = round(projected["wire_bytes"] / 1000.0, 3)
    projected["latency_ms"] = max(values["latency_ms"] + (delta.get("latency_ms") or 0), 0)
    if values.get("carbon_g") is not None and (delta.get("carbon_g") or {}).get("high") is not None:
        projected["carbon_g"] = max(values["carbon_g"] + delta["carbon_g"]["high"], 0)
    resolved = set(simulation.get("resolved_signals") or [])
    remaining = [signal for signal in journey.get("signals") or [] if signal["id"] not in resolved]
    status, rules = evaluate_rules(projected, remaining, budget, min_confidence=min_confidence, profile=profile)
    return ("would_fail" if status == "failed" else "would_pass"), rules


def endpoint_gate(endpoints: Mapping[str, Any], outcome: GateOutcome) -> None:
    score = endpoints.get("score")
    minimum = endpoints.get("min_score")
    if endpoints.get("status") != "ok" or score is None or minimum is None:
        return
    if score["total"] < minimum:
        outcome.fail(1, f"Endpoint score {score['total']} is below endpoints.min_score {minimum}.")


def adr_gate(adr: Mapping[str, Any], outcome: GateOutcome) -> None:
    for result in adr.get("results") or []:
        if result.get("ok") is False and not result.get("skipped"):
            number, file = result.get("adr") or result.get("id"), result.get("file")
            label = f"{number} ({file})" if number and file else (number or file or "?")
            outcome.fail(2, f"ADR {label} failed ({result.get('origin', 'adr')} check).")


def observer_gate(report: Mapping[str, Any], outcome: GateOutcome, *, strict: bool, allowed: Sequence[str] = ()) -> None:
    observers = (report.get("run") or {}).get("observers") or {}
    for name, status in observers.items():
        if status == "failed" and name not in allowed:
            if strict:
                outcome.partial = True
                outcome.fail(4, f"Observer {name} failed (strict mode).")
            else:
                outcome.notices.append(f"Observer {name} failed; the report may be incomplete.")


def verdict(outcome: GateOutcome) -> dict[str, Any]:
    return {
        "status": "passed" if outcome.exit_code == 0 else "failed",
        "exit_code": outcome.exit_code,
        "reasons": list(outcome.reasons),
    }
