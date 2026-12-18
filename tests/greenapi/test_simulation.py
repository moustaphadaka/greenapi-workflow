from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from greenapi.analysis.assembly import JourneyAssembler
from greenapi.analysis.compare import compare_reports, render_comparison
from greenapi.analysis.footprint import build_methodology
from greenapi.analysis.gate import (
    GateOutcome,
    adr_gate,
    endpoint_gate,
    evaluate_rules,
    gate_journeys,
    journey_values,
    observer_gate,
    projected_budget,
    verdict,
)
from greenapi.analysis.plans import (
    build_variant,
    observed_calls,
    optimise,
    plan_document,
    services_with_variants,
    unflatten,
)
from greenapi.analysis.report import journey_entry
from greenapi.analysis.signals import detect_signals
from greenapi.analysis.simulate import measure, simulation_block
from greenapi.arazzo.model import build_document, validate
from greenapi.errors import InputError
from greenapi.observers.microcks import bundle_openapi
from tests.greenapi.journey_builder import JourneyBuilder, quote_journey

ROOT = Path(__file__).resolve().parents[2]
PRICING = ROOT / "tests" / "fixtures" / "contracts" / "pricing.openapi.yaml"
MODES = {"customers": "mock", "pricing": "mock", "stock": "mock"}


def simple_contract(title, path, parameter):
    return {
        "openapi": "3.0.3",
        "info": {"title": title, "version": "1.0.0"},
        "paths": {
            path: {
                "get": {
                    "operationId": f"get{title}",
                    "parameters": [{"name": parameter, "in": "path", "required": True, "schema": {"type": "string"}, "examples": {"one": {"value": "X-1"}}}],
                    "responses": {"200": {"description": "ok", "content": {"application/json": {"examples": {"one": {"value": {"a": 1, "b": 2, "c": 3}}}}}}},
                }
            }
        },
    }


def contracts():
    return {
        "pricing": bundle_openapi(PRICING),
        "customers": simple_contract("Customers", "/clients/{clientId}", "clientId"),
        "stock": simple_contract("Stock", "/stock/{sku}", "sku"),
    }


def analysed(builder, methodology=None):
    journey = JourneyAssembler(builder.journey, dependencies=MODES).assemble(builder.runs, builder.entries)
    signals = detect_signals(journey, contracts=contracts())
    entry = journey_entry(journey, signals=signals, methodology=methodology or build_methodology({}), modes=MODES)
    return journey, signals, entry


def report_with(*entries, run_id="r1"):
    return {"run": {"id": run_id, "profile": "local", "timestamp": "t"}, "journeys": list(entries)}


class PlanTest(unittest.TestCase):
    def setUp(self):
        builder = JourneyBuilder(synthetic=[(f"P-{i:03d}", "inputs") for i in range(1, 5)] + [("C-0001", "inputs")])
        self.journey, self.signals, _ = analysed(quote_journey(builder, runs=1, products=4))

    def test_baseline_calls_use_synthetic_or_example_values(self):
        calls = observed_calls(self.journey, contracts())
        self.assertEqual(7, len(calls))
        pricing = [call for call in calls if call.service == "pricing"]
        self.assertEqual(["P-001", "P-002", "P-003", "P-004"], [call.parameters[0]["value"] for call in pricing])
        self.assertEqual(["synthetic"], pricing[0].value_sources)
        self.assertEqual("getTarif", pricing[0].operation_id)
        stock = [call for call in calls if call.service == "stock"]
        self.assertEqual(("P-001", ["synthetic"]), (stock[0].parameters[0]["value"], stock[0].value_sources))
        unknown, _, _ = analysed(quote_journey(runs=1, products=3))
        fallback = [call for call in observed_calls(unknown, contracts()) if call.service in ("pricing", "stock")]
        self.assertEqual({"contract-example"}, {source for call in fallback for source in call.value_sources})
        self.assertEqual("X-1", fallback[-1].parameters[0]["value"])
        examples = [call.parameters[0]["value"] for call in fallback if call.service == "pricing"]
        self.assertEqual(examples[0], examples[2])  # contract examples are reused in turn
        self.assertNotEqual(examples[0], examples[1])

    def test_optimised_plan_applies_batch_fields_and_dedupe(self):
        calls = observed_calls(self.journey, contracts())
        optimised, applied = optimise(calls, self.signals, contracts=contracts())
        transforms = {item["transform"] for item in applied}
        self.assertEqual({"batch", "dedupe", "fields"}, transforms)
        self.assertEqual(3, len(optimised))  # customers with fields, one batch, one stock
        batch = next(call for call in optimised if call.service == "pricing")
        self.assertEqual("POST /tarifs/batch", batch.operation)
        self.assertEqual("getTarifsBatch", batch.operation_id)
        self.assertEqual(4, len(batch.replaces))
        customers = next(call for call in optimised if call.service == "customers")
        self.assertIn("fields", [p["name"] for p in customers.parameters])
        with self.assertRaises(InputError):
            optimise(calls, self.signals, apply=["teleport"])

    def test_plan_documents_are_valid_arazzo_and_resolve(self):
        calls = observed_calls(self.journey, contracts())
        optimised, _ = optimise(calls, self.signals, contracts=contracts())
        sources = {"pricing": "../contracts/pricing.bundled.yaml", "customers": "../contracts/customers.bundled.yaml", "stock": "../contracts/stock.bundled.yaml"}
        for kind, planned in (("baseline", calls), ("optimised", optimised)):
            document = plan_document("getQuote", planned, kind=kind, sources=sources, run_id="r1")
            self.assertEqual([], validate(document))
            self.assertEqual("1.0.1", document["arazzo"])
            loaded = build_document(json.loads(json.dumps(document)), sources_override=contracts())
            for step in loaded.workflow()["steps"]:
                self.assertTrue(loaded.resolve_operation(step).path.startswith("/"))
        text = json.dumps(plan_document("getQuote", calls, kind="baseline", sources=sources))
        self.assertNotIn("Synthetic Customer", text)

    def test_variant_contract_and_overlay(self):
        pricing_signals = [s for s in self.signals if s["evidence"].get("service") == "pricing"]
        self.assertIn("pricing", services_with_variants(self.signals))
        fields_signal = {
            "kind": "over_fetching",
            "evidence": {"service": "pricing", "operation": "GET /tarifs/{productId}"},
            "recommendation": {"parameters": {"fields": ["productId", "price"]}},
        }
        etag_signal = {"kind": "uncached_exchange", "evidence": {"service": "pricing", "operation": "GET /tarifs/{productId}"}, "recommendation": {"parameters": {}}}
        variant, overlay = build_variant(
            bundle_openapi(PRICING),
            service="pricing",
            signals=[*pricing_signals, fields_signal, etag_signal],
            version_template="{version}-optimised",
            source_file="pricing.bundled.yaml",
        )
        self.assertEqual("1.0.0-optimised", variant["info"]["version"])
        operation = variant["paths"]["/tarifs/{productId}"]["get"]
        names = [p.get("name") for p in operation["parameters"]]
        self.assertIn("fields", names)
        examples = operation["responses"]["200"]["content"]["application/json"]["examples"]
        for example in examples.values():
            self.assertLessEqual(set(example["value"]), {"productId", "price"})
        self.assertIn("ETag", operation["responses"]["200"]["headers"])
        self.assertEqual("1.0.0", overlay["overlay"])
        self.assertEqual("pricing.bundled.yaml", overlay["extends"])
        self.assertGreaterEqual(len(overlay["actions"]), 3)

    def test_variant_adds_a_batch_operation_when_missing(self):
        contract = simple_contract("Stock", "/stock/{sku}", "sku")
        signal = {
            "kind": "n_plus_one",
            "evidence": {"service": "stock", "operation": "GET /stock/{sku}"},
            "recommendation": {"parameters": {"batch_operation": "POST /stock/batch", "parameter": "sku"}},
        }
        variant, overlay = build_variant(contract, service="stock", signals=[signal], version_template="v2 optimisé", source_file="stock.yaml")
        self.assertEqual("v2 optimisé", variant["info"]["version"])
        batch = variant["paths"]["/stock/batch"]["post"]
        self.assertEqual({"ids": ["X-1"]}, batch["requestBody"]["content"]["application/json"]["examples"]["batch"]["value"])
        self.assertEqual("getStockBatch", batch["operationId"])

    def test_unflatten(self):
        self.assertEqual({"ids": ["a", "b"], "n": {"x": 1}}, unflatten([("/ids/0", "a"), ("/ids/1", "b"), ("/n/x", 1)]))
        self.assertEqual([{"a": 1}], unflatten([("/0/a", 1)]))


def entry(service, method, path, *, wire=100, headers=50, duration=10.0, etag=None, inm=None, accept=None, estimate=None):
    return {
        "request": {"method": method},
        "_greenapi": {
            "service": service,
            "path_template": path,
            "wire_bytes": wire,
            "response_headers_bytes": headers,
            "request_headers_bytes": headers,
            "request_wire_bytes": 0,
            "duration_ms": duration,
            "etag": etag,
            "if_none_match": inm,
            "accept_encoding": accept,
            "gzip_estimate_bytes": estimate,
        },
    }


class SimulationTest(unittest.TestCase):
    def test_measure_models_conditional_and_compression(self):
        before = [entry("pricing", "GET", "/tarifs/{id}") for _ in range(4)]
        after = [
            entry("pricing", "POST", "/tarifs/batch", wire=300),
            entry("pricing", "GET", "/tarifs/{id}", etag="h1", inm="h1"),
            entry("pricing", "GET", "/tarifs/{id}", accept="gzip", estimate=40),
        ]
        measured, adjustments = measure(after)
        self.assertEqual(1, adjustments["conditional_304"])
        self.assertEqual(1, adjustments["compression_estimate"])
        self.assertEqual(3, measured["calls"])
        self.assertEqual((300 + 100) + (0 + 100) + (40 + 100), measured["wire_bytes"])
        block = simulation_block(
            variant="pricing:1.0.0-optimised",
            baseline_plan="plans/a.yaml",
            optimised_plan="plans/b.yaml",
            before_entries=before,
            after_entries=after,
            methodology=build_methodology({"carbon_intensity_g_per_kwh": {"value": 41.2, "low": 40.3, "high": 78.6, "source": "Ember", "year": 2025}}),
            resolved_signals=["n_plus_one-1"],
        )
        self.assertEqual(-1, block["delta"]["calls"])
        self.assertEqual(4 * 200 - measured["wire_bytes"], -block["delta"]["wire_bytes"])
        energy = block["delta"]["energy_wh"]
        self.assertLessEqual(energy["low"], energy["high"])
        self.assertLess(energy["value"], 0)
        self.assertEqual(["orchestrator CPU", "real database", "network topology"], block["not_modelled"])
        self.assertEqual(2, len(block["assumptions"]))
        self.assertLess(block["delta"]["carbon_g"]["value"], 0)


class CompareAndGateTest(unittest.TestCase):
    def setUp(self):
        _, _, self.baseline = analysed(quote_journey(runs=2, products=4))
        _, _, self.fixed = analysed(quote_journey(runs=2, products=4, batch=True))

    def test_compare_reports(self):
        comparison = compare_reports(report_with(self.baseline, run_id="a"), report_with(self.fixed, run_id="b"))
        journey = comparison["journeys"][0]
        self.assertEqual("both", journey["presence"])
        self.assertLess(journey["metrics"]["internal_calls"]["delta"], 0)
        self.assertTrue(any(key.startswith("n_plus_one") for key in journey["signals"]["disappeared"]))
        self.assertIn("pricing POST /tarifs/batch", [d["operation"] for d in journey["dependencies"]])
        text = render_comparison(comparison)
        self.assertIn("signal disappeared: n_plus_one", text)
        other = dict(self.fixed, id="otherJourney")
        presence = {j["id"]: j["presence"] for j in compare_reports(report_with(self.baseline), report_with(other))["journeys"]}
        self.assertEqual({"getQuote": "only_a", "otherJourney": "only_b"}, presence)

    def test_simulation_gap(self):
        simulated = dict(self.baseline, simulation={"delta": {"calls": -4, "wire_bytes": -1000}})
        comparison = compare_reports(report_with(simulated), report_with(self.fixed))
        gap = comparison["journeys"][0]["simulation_gap"]
        self.assertEqual(-4, gap["calls"]["simulated_delta"])
        self.assertEqual(-4, gap["calls"]["measured_delta"])
        self.assertEqual(0.0, gap["calls"]["gap_pct"])

    def test_budget_rules_and_confidence_filter(self):
        values = journey_values(self.baseline)
        self.assertEqual(4 + 7, values["calls"])
        status, rules = evaluate_rules(values, self.baseline["signals"], {"max_calls": 10, "max_wire_kb": 1000, "forbid": ["n_plus_one", "over_fetching"]})
        self.assertEqual("failed", status)
        by_rule = {rule["rule"]: rule for rule in rules}
        self.assertEqual("failed", by_rule["max_calls"]["status"])
        self.assertEqual("passed", by_rule["max_wire_kb"]["status"])
        self.assertEqual(["n_plus_one"], by_rule["forbid"]["actual"])  # over-fetching is medium confidence
        self.assertTrue(by_rule["forbid"]["below_min_confidence"])
        status, rules = evaluate_rules(values, [], {"max_latency_ms": 0.001}, profile="ci")
        self.assertEqual(("passed", "advisory"), (status, rules[0]["status"]))
        status, rules = evaluate_rules(values, [], {"max_latency_ms": 0.001, "enforce_timing": True}, profile="ci")
        self.assertEqual("failed", status)
        status, rules = evaluate_rules(values, [], {"max_carbon_g": 1})
        self.assertEqual("not_evaluated", rules[0]["status"])
        self.assertEqual(("not_configured", []), evaluate_rules(values, [], {}))

    def test_gate_regressions_baseline_and_strict_mode(self):
        budgets = {"getQuote": {"max_calls": 100, "regression": {"calls_pct": 0, "wire_bytes_pct": 5}}}
        current = report_with(copy.deepcopy(self.baseline))
        better = report_with(copy.deepcopy(self.fixed))
        outcome = gate_journeys(better, budgets, baseline=current, baseline_state="ok", profile="ci", strict=True, allow_no_baseline=False)
        self.assertEqual(0, outcome.exit_code)
        self.assertEqual("passed", better["journeys"][0]["budget"]["status"])
        worse = report_with(copy.deepcopy(self.baseline))
        outcome = gate_journeys(worse, budgets, baseline=better, baseline_state="ok", profile="ci", strict=True, allow_no_baseline=False)
        self.assertEqual(3, outcome.exit_code)
        self.assertTrue(any("regressed" in reason for reason in outcome.reasons))

        missing = report_with(copy.deepcopy(self.fixed))
        lenient = gate_journeys(missing, budgets, baseline=None, baseline_state="missing", profile="local", strict=False, allow_no_baseline=False)
        self.assertEqual(0, lenient.exit_code)
        self.assertTrue(lenient.notices)
        strict = gate_journeys(report_with(copy.deepcopy(self.fixed)), budgets, baseline=None, baseline_state="unreadable", profile="ci", strict=True, allow_no_baseline=False)
        self.assertEqual(4, strict.exit_code)
        self.assertTrue(strict.partial)
        allowed = gate_journeys(report_with(copy.deepcopy(self.fixed)), budgets, baseline=None, baseline_state="missing", profile="ci", strict=True, allow_no_baseline=True)
        self.assertEqual(0, allowed.exit_code)

    def test_failed_journeys_and_exit_code_combination(self):
        failed = dict(copy.deepcopy(self.fixed), status="failed", reason="no observation")
        lenient = gate_journeys(report_with(failed), {}, baseline=None, baseline_state="missing", profile="local", strict=False, allow_no_baseline=False)
        self.assertEqual(3, lenient.exit_code)
        strict = gate_journeys(report_with(copy.deepcopy(failed)), {}, baseline=None, baseline_state="missing", profile="ci", strict=True, allow_no_baseline=False)
        self.assertEqual(4, strict.exit_code)

        outcome = GateOutcome()
        endpoint_gate({"status": "ok", "score": {"total": 80, "max": 123}, "min_score": 90}, outcome)
        adr_gate({"results": [{"id": "0002", "ok": False}, {"id": "0011", "ok": False, "skipped": True}]}, outcome)
        observer_gate({"run": {"observers": {"traces": "failed"}}}, outcome, strict=True)
        result = verdict(outcome)
        self.assertEqual(4, result["exit_code"])
        self.assertEqual(3, len(result["reasons"]))
        self.assertEqual("failed", result["status"])
        self.assertEqual({"status": "passed", "exit_code": 0, "reasons": []}, verdict(GateOutcome()))

    def test_projected_budget(self):
        journey = copy.deepcopy(self.baseline)
        n_plus_one = next(s["id"] for s in journey["signals"] if s["kind"] == "n_plus_one")
        journey["simulation"] = {"delta": {"calls": -4, "wire_bytes": -800, "latency_ms": -20}, "resolved_signals": [n_plus_one]}
        status, _ = projected_budget(journey, {"max_calls": 8, "forbid": ["n_plus_one"]})
        self.assertEqual("would_pass", status)
        status, _ = projected_budget(journey, {"max_calls": 5})
        self.assertEqual("would_fail", status)


if __name__ == "__main__":
    unittest.main()
