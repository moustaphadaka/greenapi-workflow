"""Per-journey footprint (P06-T03): physical metrics first, energy and CO2e with ranges.

* Network energy uses wire bytes in decimal GB (10^9 bytes). The season-1
  ``bytes_to_wh`` divides by 1024^3 (GiB) and stays unchanged for the 123-point
  model: for the same coefficient its figures are about 7 % lower.
* Server energy uses the exclusive time of measured real components only (the
  target, real dependencies, database calls); mocked dependencies add calls and
  bytes, and energy only through ``methodology.mock_wh_per_call`` (default 0).
* Every coefficient carries a value, a low and a high bound and its source.
  Carbon intensity has no default: without a cited value the carbon figures are
  null and the report says why.
* Embodied emissions are excluded: an SCI-inspired operational estimate, which
  deviates from ISO/IEC 21031.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any, Mapping

from greenapi.errors import InputError

DECIMAL_GB = 1_000_000_000
GIB = 1024**3
GIB_DIFFERENCE_PCT = round((1 - DECIMAL_GB / GIB) * 100, 1)  # 6.9

SOURCES_READ_ON = "2026-12-18"
DEFAULT_COEFFICIENTS: dict[str, dict[str, Any]] = {
    "network_kwh_per_gb": {
        "value": 0.059,
        "low": 0.059,
        "high": 0.81,
        "unit": "kWh per decimal GB",
        "source": (
            "value and low: Sustainable Web Design model v4, networks, operational energy "
            "intensity 0.059 kWh/GB (https://sustainablewebdesign.org/estimating-digital-emissions/); "
            "high: Sustainable Web Design model v3 (legacy), whole-system intensity 0.81 kWh/GB "
            "(https://sustainablewebdesign.org/estimating-digital-emissions-version-3); read on 2026-12-18. "
            "Unit convention: decimal GB (the v3 figure is derived from TWh per EB with SI prefixes; "
            "the v4 page states no convention, so decimal GB is assumed: a GiB reading would raise "
            "figures by about 7 %)."
        ),
    },
    "server_power_w": {
        "value": 25.0,
        "low": 12.5,
        "high": 37.5,
        "unit": "W per busy real component",
        "source": (
            "value: season-1 analyzer assumption DEFAULT_SERVER_POWER_W = 25 W; low and high are "
            "an explicit assumption of plus or minus 50 %, since no published spread is attached "
            "to that value."
        ),
    },
    "carbon_intensity_g_per_kwh": {
        "value": None,
        "low": None,
        "high": None,
        "unit": "gCO2e per kWh",
        "source": None,
        "year": None,
    },
}

FUNCTIONAL_UNIT = "completed journey"
EMBODIED = "excluded; deviation from ISO/IEC 21031, which requires embodied emissions"
STATEMENT = (
    "SCI-inspired operational estimate per completed journey, not an SCI score. "
    "The completed-journey functional unit follows Green Software Foundation guidance that is "
    "still a draft, not endorsed. Physical metrics (calls, bytes, time) come first; energy and "
    "CO2e are derived from them with the coefficients below and carry low and high bounds. "
    "Network energy uses wire bytes in decimal GB; the season-1 123-point model divides by "
    f"1024^3 bytes (GiB), so its figures are about {GIB_DIFFERENCE_PCT:g} % lower for the same coefficient. "
    "Bytes-based network energy is an acknowledged weak proxy. Server energy uses the exclusive "
    "time of measured real components only; mocked dependencies add energy only through "
    "mock_wh_per_call."
)
EXCLUDED = [
    "embodied emissions (hardware manufacturing)",
    "client devices",
    "work inside mocked dependencies (only mock_wh_per_call)",
    "idle and baseline power of the infrastructure",
]
NOT_CONFIGURED_CARBON = (
    "Carbon figures are not computed: methodology.carbon_intensity_g_per_kwh has no value. "
    "Set value, low, high, source and year (for example a published grid factor)."
)


def significant(value: float | None, digits: int = 4) -> float | None:
    """Round to significant digits so tiny energy figures stay readable and stable."""

    if value is None:
        return None
    if value == 0 or not math.isfinite(value):
        return 0.0 if value == 0 else value
    return round(value, digits - 1 - int(math.floor(math.log10(abs(value)))))


def _coefficient(name: str, configured: Mapping[str, Any] | None) -> dict[str, Any]:
    merged = copy.deepcopy(DEFAULT_COEFFICIENTS[name])
    configured = dict(configured or {})
    if not configured:
        return merged
    if "value" in configured and configured["value"] is not None:
        value = configured["value"]
        if not isinstance(value, (int, float)) or value < 0:
            raise InputError(
                f"methodology.{name}.value must be a number of at least 0.",
                fix=f"Set methodology.{name}.value to a non-negative number.",
            )
        merged["value"] = float(value)
        # A new value without its own bounds gets no inherited spread.
        merged["low"] = float(configured.get("low", value))
        merged["high"] = float(configured.get("high", value))
        merged["source"] = configured.get("source")
        if "year" in merged or "year" in configured:
            merged["year"] = configured.get("year")
    else:
        for key in ("low", "high"):
            if key in configured:
                merged[key] = configured[key]
    for key, item in configured.items():
        if key not in ("value", "low", "high"):
            merged[key] = item
    if merged["value"] is not None:
        if not (merged["low"] <= merged["value"] <= merged["high"]):
            raise InputError(
                f"methodology.{name} must satisfy low <= value <= high.",
                fix=f"Check methodology.{name}.low, value and high.",
            )
        if not merged.get("source"):
            raise InputError(
                f"methodology.{name} has a value without a source.",
                fix=f"Add methodology.{name}.source (and year for a carbon intensity).",
            )
        if name == "carbon_intensity_g_per_kwh" and not merged.get("year"):
            raise InputError(
                "methodology.carbon_intensity_g_per_kwh has a value without a year.",
                fix="Add methodology.carbon_intensity_g_per_kwh.year.",
            )
    return merged


def build_methodology(config_methodology: Mapping[str, Any] | None) -> dict[str, Any]:
    """The report's ``methodology`` block from the configuration and the cited defaults."""

    configured = dict(config_methodology or {})
    mock_wh = configured.get("mock_wh_per_call", 0) or 0
    if not isinstance(mock_wh, (int, float)) or mock_wh < 0:
        raise InputError(
            "methodology.mock_wh_per_call must be a number of at least 0.",
            fix="Set methodology.mock_wh_per_call to 0 or a positive number of Wh per mocked call.",
        )
    return {
        "functional_unit": FUNCTIONAL_UNIT,
        "network_kwh_per_gb": _coefficient("network_kwh_per_gb", configured.get("network_kwh_per_gb")),
        "server_power_w": _coefficient("server_power_w", configured.get("server_power_w")),
        "carbon_intensity_g_per_kwh": _coefficient(
            "carbon_intensity_g_per_kwh", configured.get("carbon_intensity_g_per_kwh")
        ),
        "mock_wh_per_call": float(mock_wh),
        "embodied": EMBODIED,
        "statement": STATEMENT,
        "excluded": list(EXCLUDED),
    }


@dataclass(frozen=True)
class Components:
    """Physical inputs of one completed journey (per run)."""

    wire_bytes: float
    real_ms: float
    mocked_calls: float = 0.0
    target_ms: float = 0.0
    real_dependency_ms: float = 0.0
    database_ms: float = 0.0


def _bounds(coefficient: Mapping[str, Any]) -> dict[str, float | None]:
    return {key: coefficient.get(key) for key in ("value", "low", "high")}


def compute_footprint(components: Components, methodology: Mapping[str, Any]) -> dict[str, Any]:
    """Energy (Wh) and carbon (g CO2e) with value, low and high bounds."""

    network = _bounds(methodology["network_kwh_per_gb"])
    power = _bounds(methodology["server_power_w"])
    carbon = _bounds(methodology["carbon_intensity_g_per_kwh"])
    mock_wh = float(methodology.get("mock_wh_per_call", 0) or 0) * components.mocked_calls

    network_wh = {key: components.wire_bytes / DECIMAL_GB * float(coef) * 1000.0 for key, coef in network.items()}
    server_wh = {key: components.real_ms / 1000.0 / 3600.0 * float(watts) for key, watts in power.items()}
    energy = {key: network_wh[key] + server_wh[key] + mock_wh for key in ("value", "low", "high")}

    notes: list[str] = []
    if carbon["value"] is None:
        carbon_g: dict[str, float | None] = {"value": None, "low": None, "high": None}
        notes.append(NOT_CONFIGURED_CARBON)
    else:
        carbon_g = {key: energy[key] / 1000.0 * float(carbon[key]) for key in ("value", "low", "high")}

    return {
        "energy_wh": {key: significant(value) for key, value in energy.items()},
        "carbon_g": {key: significant(value) for key, value in carbon_g.items()},
        "breakdown": {
            "network_wh": {key: significant(value) for key, value in network_wh.items()},
            "server_wh": {key: significant(value) for key, value in server_wh.items()},
            "mock_wh": significant(mock_wh),
            "wire_bytes": round(components.wire_bytes, 3),
            "real_component_ms": round(components.real_ms, 3),
            "target_exclusive_ms": round(components.target_ms, 3),
            "real_dependency_ms": round(components.real_dependency_ms, 3),
            "database_ms": round(components.database_ms, 3),
            "mocked_calls": components.mocked_calls,
        },
        "notes": notes,
    }


def energy_delta(
    wire_bytes_delta: float,
    real_ms_delta: float,
    mocked_calls_delta: float,
    methodology: Mapping[str, Any],
) -> dict[str, float | None]:
    """Energy change for a simulated delta, low and high bounds kept ordered."""

    raw = compute_footprint(
        Components(wire_bytes=wire_bytes_delta, real_ms=real_ms_delta, mocked_calls=mocked_calls_delta),
        methodology,
    )["energy_wh"]
    values = [raw["low"], raw["high"]]
    return {"value": raw["value"], "low": min(values), "high": max(values)}


def season1_network_wh(size_bytes: float, kwh_per_gb: float) -> float:
    """The season-1 convention (GiB), kept for documentation and tests only."""

    return (size_bytes / GIB) * kwh_per_gb * 1000.0
