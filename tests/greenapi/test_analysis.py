from __future__ import annotations

import json
import unittest

from greenapi.analysis.anchors import ADR_TEMPLATES, SIGNAL_KINDS, anchors_for
from greenapi.analysis.assembly import JourneyAssembler, cross_check
from greenapi.analysis.footprint import (
    Components,
    DECIMAL_GB,
    GIB,
    build_methodology,
    compute_footprint,
    season1_network_wh,
)
from greenapi.analysis.signals import (
    BUILT_IN_DETECTORS,
    assessability,
    detect_signals,
    normalise_finding,
)
from greenapi.errors import InputError
from greenapi.observers.traces import Span, TraceSet
from tests.greenapi.journey_builder import JourneyBuilder, quote_journey

MODES = {"customers": "mock", "pricing": "mock", "stock": "mock"}


def assemble(builder: JourneyBuilder, traces=None, modes=MODES):
    return JourneyAssembler(builder.journey, dependencies=modes, traces=traces).assemble(builder.runs, builder.entries)


def kinds(signals):
    return sorted({signal["kind"] for signal in signals})


def link(spans):
    by_id = {span.span_id: span for span in spans}
    roots = []
    for span in spans:
        parent = by_id.get(span.parent_span_id) if span.parent_span_id else None
        if parent is None:
            roots.append(span)
        else:
            span.parent = parent
            parent.children.append(span)
    return TraceSet(spans=by_id, roots=roots, files=[], problems=[], attribute_names={})


class AssemblyTest(unittest.TestCase):
    def test_traceparent_correlation_and_metrics(self):
        journey = assemble(quote_journey(runs=2, products=4))
        self.assertEqual("completed", journey.status)
        self.assertEqual(2, len(journey.completed_runs))
        calls = journey.representative.calls
        self.assertEqual({"traceparent"}, {call.correlation for call in calls})
        self.assertEqual(4, journey.metrics["external_calls"])  # one create, three polls
        self.assertEqual(7, journey.metrics["internal_calls"])  # customer, 4 prices, 2 stock
        self.assertEqual(1.75, journey.metrics["fan_out"])
        self.assertEqual(0, journey.metrics["db_calls"])
        self.assertGreater(journey.metrics["wire_bytes"], journey.metrics["external_calls"])
        steps = journey.steps_report()
        self.assertEqual(["createQuote", "waitQuote"], [step["stepId"] for step in steps])
        self.assertEqual(3, steps[1]["attempts"])
        self.assertEqual("POST /devis", steps[0]["operation"])
        self.assertEqual("GET /tarifs/{productId}", steps[0]["internal_calls"][1]["operation"])

    def test_header_then_time_window_correlation(self):
        by_header = assemble(quote_journey(runs=1, propagate="baggage"))
        self.assertEqual({"header"}, {call.correlation for call in by_header.representative.calls})
        by_time = assemble(quote_journey(runs=1, propagate=False))
        self.assertEqual({"time-window"}, {call.correlation for call in by_time.representative.calls})
        self.assertEqual(by_header.metrics["internal_calls"], by_time.metrics["internal_calls"])

    def test_exclusive_time_subtracts_overlapping_calls(self):
        builder = JourneyBuilder()
        run = builder.run()
        step = run.step("createQuote")
        step.call("pricing", "GET", "/tarifs/P-001", response={"price": 1}, duration_s=0.020)
        step.call("pricing", "GET", "/tarifs/P-002", response={"price": 2}, duration_s=0.030)
        step.end(status=201, response={"ok": True})
        run.end()
        journey = assemble(builder)
        record = journey.representative.steps["createQuote"]
        waited = sum(call.latency_ms for call in record.calls)
        self.assertAlmostEqual(record.latency_ms - waited, record.exclusive_ms, places=2)

    def test_spans_merge_with_recorder_entries_and_add_database_calls(self):
        builder = JourneyBuilder()
        run = builder.run()
        step = run.step("createQuote")
        entry = step.call("pricing", "GET", "/tarifs/P-001", response={"price": 1}, duration_s=0.020)
        step.end(status=201, response={"ok": True})
        run.end()
        attempt = builder.runs[0]["attempts"][0]
        trace = builder.runs[0]["trace_id"]
        ingress = [e for e in builder.entries if e["_greenapi"]["direction"] == "ingress"][0]["_greenapi"]
        client_id = entry["_greenapi"]["parent_span_id"]
        start = int(ingress["start_ms"] * 1e6)
        end = int(ingress["end_ms"] * 1e6)
        server = Span(trace, "a" * 16, attempt["span_id"], "POST /devis", "server", start, end, "quote", None, "http_server")
        client = Span(trace, client_id, server.span_id, "GET", "client", int(entry["_greenapi"]["start_ms"] * 1e6), int(entry["_greenapi"]["end_ms"] * 1e6), "quote", None, "http_client")
        queries = [
            Span(trace, f"{index + 1:016x}"[::-1], server.span_id, "SELECT lines", "client", start + 100_000 * index, start + 100_000 * index + 50_000, "quote", None, "db", db_system="h2", query_identity="select * from lines where id = ?")
            for index in range(3)
        ]
        traces = link([server, client, *queries])
        journey = assemble(builder, traces=traces)
        record = journey.representative.steps["createQuote"]
        http = [call for call in record.calls if call.kind == "http"]
        self.assertEqual("recorder+traces", http[0].observed_by)
        self.assertEqual(3, journey.metrics["db_calls"])
        self.assertTrue(journey.has_database_spans)
        waited = (client.end_ns - client.start_ns) / 1e6 + 3 * 0.05
        self.assertAlmostEqual((end - start) / 1e6 - waited, record.exclusive_ms, places=2)
        components = journey.components
        self.assertAlmostEqual(record.exclusive_ms + 0.15, components.real_ms, places=2)
        self.assertEqual(1, components.mocked_calls)
        signals = detect_signals(journey)
        self.assertIn("sql_n_plus_one", kinds(signals))
        sql = next(s for s in signals if s["kind"] == "sql_n_plus_one")
        self.assertEqual("GCI72", sql["anchors"][0]["rule"])
        self.assertIsNone(sql["recommendation"]["adr_template"])
        self.assertNotIn("where id", json.dumps(sql["evidence"]).lower().replace("select * from lines where id = ?", ""))

    def test_failed_run_and_no_observation(self):
        builder = JourneyBuilder()
        run = builder.run()
        run.step("createQuote").end(status=500, outcome="failure")
        run.end(status="failed", reason="step createQuote failed its success criteria")
        journey = assemble(builder)
        self.assertEqual("failed", journey.status)
        self.assertIn("success criteria", journey.reason)
        self.assertEqual([], detect_signals(journey))

        silent = JourneyBuilder()
        silent.runs.append({"run": 0, "trace_id": "f" * 32, "status": "ok", "attempts": [
            {"step_id": "s1", "attempt": 1, "span_id": "1" * 16, "method": "GET", "url_template": "/x", "status": 200, "start_ms": 1.0, "end_ms": 2.0, "outcome": "success"}
        ]})
        nothing = assemble(silent)
        self.assertEqual(("failed", "no observation"), (nothing.status, nothing.reason))

        empty = assemble(JourneyBuilder())
        self.assertEqual(("failed", "no observation"), (empty.status, empty.reason))

    def test_no_internal_call_warns_about_egress_wiring(self):
        builder = JourneyBuilder()
        run = builder.run()
        run.step("createQuote").end(status=201, response={"ok": True})
        run.end()
        journey = assemble(builder)
        self.assertTrue(any("egress routes" in warning for warning in journey.warnings))

    def test_cross_check_outcomes(self):
        journey = assemble(quote_journey(runs=1))
        self.assertEqual(("skipped", {}), cross_check([journey], None))
        match = {"getQuote": {"customers": 1, "pricing": 4, "stock": 2}}
        status, details = cross_check([journey], match)
        self.assertEqual("match", status)
        self.assertEqual("match", details["getQuote"]["pricing"]["status"])
        status, details = cross_check([journey], {"getQuote": {"customers": 1, "pricing": 3, "stock": 2}})
        self.assertEqual("mismatch", status)
        self.assertEqual({"microcks": 3, "observed": 4, "status": "mismatch"}, details["getQuote"]["pricing"])
        self.assertEqual("unreliable", cross_check([journey], match, named_instance=True)[0])

    def test_report_holds_no_captured_value(self):
        journey = assemble(quote_journey(runs=1))
        text = json.dumps({"steps": journey.steps_report(), "signals": detect_signals(journey)})
        for value in ("Synthetic Customer", "Lille", "59000", "Q-000001", "C-0001"):
            self.assertNotIn(value, text)


class SignalTest(unittest.TestCase):
    def test_demo_shape_signals_and_negatives(self):
        signals = detect_signals(assemble(quote_journey(runs=2, products=4)))
        found = kinds(signals)
        for kind in ("n_plus_one", "duplicate_call", "over_fetching", "polling"):
            self.assertIn(kind, found)
        self.assertNotIn("uncompressed_exchange", found)  # bodies below the size threshold
        fixed = detect_signals(assemble(quote_journey(runs=2, products=4, batch=True)))
        self.assertNotIn("n_plus_one", kinds(fixed))
        self.assertNotIn("duplicate_call", kinds(fixed))
        lean = detect_signals(assemble(quote_journey(runs=2, products=4, fields=True)))
        self.assertNotIn("over_fetching", [s["kind"] for s in lean if s["evidence"].get("service") == "pricing"])

    def test_n_plus_one_recommendation(self):
        builder = JourneyBuilder(synthetic=[(f"P-{i:03d}", "inputs:/lines/*/sku") for i in range(1, 5)])
        signals = detect_signals(assemble(quote_journey(builder, runs=1, products=4)), contracts={
            "pricing": {"paths": {"/tarifs/batch": {"post": {"operationId": "getTarifsBatch"}}, "/tarifs/{productId}": {"get": {}}}}
        })
        signal = next(s for s in signals if s["kind"] == "n_plus_one")
        self.assertEqual("n_plus_one-1", signal["id"])
        self.assertEqual(3, signal["savings"]["calls"])
        parameters = signal["recommendation"]["parameters"]
        self.assertEqual("POST /tarifs/batch", parameters["batch_operation"])
        self.assertEqual("productId", parameters["parameter"])
        self.assertEqual(["P-001", "P-002", "P-003", "P-004"], parameters["ids"])
        self.assertEqual("templates/adr/0012-batch-calls-us05.md", signal["recommendation"]["adr_template"])
        self.assertTrue(signal["extension"])
        self.assertEqual("related", signal["anchors"][0]["relation"])
        without_dictionary = detect_signals(assemble(quote_journey(runs=1, products=4)))
        parameters = next(s for s in without_dictionary if s["kind"] == "n_plus_one")["recommendation"]["parameters"]
        self.assertNotIn("ids", parameters)
        self.assertIn("ids_withheld", parameters)

    def test_over_fetching_lists_used_fields(self):
        signals = detect_signals(assemble(quote_journey(runs=1, products=4)))
        signal = next(s for s in signals if s["kind"] == "over_fetching" and s["evidence"]["service"] == "pricing")
        self.assertEqual("medium", signal["confidence"])
        self.assertIn("price", signal["recommendation"]["parameters"]["fields"])
        self.assertNotIn("description", signal["recommendation"]["parameters"]["fields"])
        self.assertGreater(signal["savings"]["bytes"], 100)
        self.assertEqual(["US04", "DE08"], [anchor["rule"] for anchor in signal["anchors"]])

    def test_internal_polling_and_duplicates_are_distinguished(self):
        builder = JourneyBuilder()
        run = builder.run()
        step = run.step("createQuote")
        for state in ("PENDING", "PENDING", "READY"):
            step.call("pricing", "GET", "/statut/Q-1", response={"state": state}, gap_s=0.15)
        step.end(status=201, response={"ok": True})
        run.end()
        signals = detect_signals(assemble(builder))
        self.assertEqual(["polling"], kinds(signals))
        polling = signals[0]
        self.assertEqual("high", polling["confidence"])
        self.assertTrue(polling["evidence"]["state_change_observed"])
        self.assertEqual(2, polling["savings"]["calls"])
        self.assertEqual("templates/adr/0007-events-over-polling-ar01.md", polling["recommendation"]["adr_template"])

        quiet = JourneyBuilder()
        run = quiet.run()
        step = run.step("createQuote")
        step.call("pricing", "GET", "/statut/Q-1", response={"state": "READY"})
        step.end(status=201, response={"ok": True})
        run.end()
        self.assertEqual([], [s for s in detect_signals(assemble(quiet)) if s["kind"] == "polling"])

    def test_uncached_exchange_needs_a_validator_ignored_across_runs(self):
        def journey(conditional: bool):
            builder = JourneyBuilder()
            for _ in range(2):
                run = builder.run()
                step = run.step("createQuote")
                headers = [("If-None-Match", '"v1"')] if conditional and builder.runs else []
                step.call("pricing", "GET", "/tarifs/P-001", response={"price": 1}, response_headers=[("ETag", '"v1"')], request_headers=headers)
                step.end(status=201, response={"ok": True})
                run.end()
            return detect_signals(assemble(builder))

        signals = journey(False)
        signal = next(s for s in signals if s["kind"] == "uncached_exchange")
        self.assertEqual("client", signal["evidence"]["side"])
        self.assertEqual("If-None-Match", signal["recommendation"]["parameters"]["header"])
        self.assertEqual("DE03", signal["anchors"][0]["rule"])
        self.assertNotIn("uncached_exchange", kinds(journey(True)))

    def test_uncompressed_exchange_client_side_and_mock_server_side(self):
        big = {"items": [{"id": f"I-{i:04d}", "label": "synthetic item label"} for i in range(80)]}

        def journey(**options):
            builder = JourneyBuilder()
            run = builder.run()
            step = run.step("createQuote")
            step.call("pricing", "GET", "/tarifs/P-001", response=big, **options)
            step.end(status=201, response={"ok": True})
            run.end()
            return detect_signals(assemble(builder))

        signal = next(s for s in journey() if s["kind"] == "uncompressed_exchange")
        self.assertEqual("client", signal["evidence"]["side"])
        self.assertEqual("listed", signal["anchors"][0]["relation"])
        self.assertEqual("Compressed Payload", signal["anchors"][0]["title"])
        self.assertGreater(signal["savings"]["bytes"], 1000)
        self.assertNotIn("uncompressed_exchange", kinds(journey(request_headers=[("Accept-Encoding", "gzip")], compress=True)))
        # The client asked, the mock did not compress: server side is not assessable on a mock.
        self.assertNotIn("uncompressed_exchange", kinds(journey(request_headers=[("Accept-Encoding", "gzip")])))

    def test_parallelisable_sequential_needs_independent_calls(self):
        def journey(dependent: bool):
            builder = JourneyBuilder()
            run = builder.run()
            step = run.step("createQuote")
            step.call("customers", "GET", "/clients/C-0001", response={"segment": "S-RETAIL-01"}, duration_s=0.03)
            path = "/stock/S-RETAIL-01" if dependent else "/stock/P-001"
            step.call("stock", "GET", path, response={"available": 3}, duration_s=0.03)
            step.end(status=201, response={"ok": True})
            run.end()
            return detect_signals(assemble(builder))

        signal = next(s for s in journey(False) if s["kind"] == "parallelisable_sequential")
        self.assertEqual({"calls": 0, "bytes": 0}, {k: signal["savings"][k] for k in ("calls", "bytes")})
        self.assertGreater(signal["savings"]["ms"], 20)
        self.assertIsNone(signal["recommendation"]["adr_template"])
        self.assertIn("latency", signal["recommendation"]["adr_reason"])
        self.assertEqual([], signal["anchors"])
        self.assertNotIn("parallelisable_sequential", kinds(journey(True)))

    def test_sql_n_plus_one_not_assessable_without_database_spans(self):
        journey = assemble(quote_journey(runs=1))
        self.assertNotIn("sql_n_plus_one", kinds(detect_signals(journey)))
        notes = assessability(journey, MODES)
        self.assertFalse(notes["sql_n_plus_one"]["assessable"])
        self.assertIn("GCI72", notes["sql_n_plus_one"]["reason"])
        self.assertIn("not assessable on mocked", notes["uncompressed_exchange"]["reason"])

    def test_every_kind_maps_to_its_template_or_a_stated_none(self):
        self.assertEqual(set(SIGNAL_KINDS), set(ADR_TEMPLATES))
        self.assertEqual(set(SIGNAL_KINDS), {detector.name for detector in BUILT_IN_DETECTORS})
        for kind in SIGNAL_KINDS:
            signal = normalise_finding({"kind": kind, "confidence": "high", "evidence": {}, "savings": {}, "recommendation": {"action": "x"}}, 1)
            if ADR_TEMPLATES[kind] is None:
                self.assertIsNone(signal["recommendation"]["adr_template"])
                self.assertTrue(signal["recommendation"]["adr_reason"])
            else:
                self.assertEqual(ADR_TEMPLATES[kind], signal["recommendation"]["adr_template"])

    def test_anchor_titles_are_verbatim(self):
        expected = {
            "n_plus_one": [("US05", "Choose the correct API based on use case", "related")],
            "duplicate_call": [("DE02", "Use Cache", "covered")],
            "over_fetching": [
                ("US04", "Optimize queries to limit the information returned to - what is strictly necessary", "covered"),
                ("DE08", "Implemented filtering mechanism to limit payload size", "covered"),
            ],
            "uncached_exchange": [("DE03", "Use the cache efficiently to avoid useless resources consumption", "covered")],
            "polling": [("AR01", "Use Event Driven Architecture", "covered")],
            "sql_n_plus_one": [("GCI72", "Avoid SQL request in loop", "related")],
            "parallelisable_sequential": [],
            "uncompressed_exchange": [("USXX", "Compressed Payload", "listed")],
        }
        extensions = {"n_plus_one": True, "sql_n_plus_one": True, "parallelisable_sequential": True}
        for kind, rows in expected.items():
            anchors, extension = anchors_for(kind)
            self.assertEqual(rows, [(a["rule"], a["title"], a["relation"]) for a in anchors], kind)
            self.assertEqual(extensions.get(kind, False), extension, kind)

    def test_disabled_detector_and_plugin_detector(self):
        journey = assemble(quote_journey(runs=1))

        class Custom:
            name = "chatty_journey"

            def detect(self, journey):
                assembled = journey["assembled"]
                if assembled.metrics["internal_calls"] > 5:
                    return [{"kind": "chatty_journey", "confidence": "low", "evidence": {"calls": assembled.metrics["internal_calls"]}, "savings": {"calls": 0, "bytes": 0, "ms": 0}, "recommendation": {"action": "review", "parameters": {}, "priority": "low"}}]
                return []

        signals = detect_signals(journey, detectors=[*BUILT_IN_DETECTORS, Custom()], disabled=["polling"])
        self.assertNotIn("polling", kinds(signals))
        custom = next(s for s in signals if s["kind"] == "chatty_journey")
        self.assertTrue(custom["extension"])
        self.assertEqual([], custom["anchors"])


class FootprintTest(unittest.TestCase):
    def setUp(self):
        self.methodology = build_methodology({})

    def test_units_and_ranges(self):
        result = compute_footprint(Components(wire_bytes=DECIMAL_GB, real_ms=3_600_000), self.methodology)
        self.assertEqual(59.0, result["breakdown"]["network_wh"]["value"])
        self.assertEqual(810.0, result["breakdown"]["network_wh"]["high"])
        self.assertEqual(25.0, result["breakdown"]["server_wh"]["value"])
        self.assertEqual(84.0, result["energy_wh"]["value"])
        self.assertLessEqual(result["energy_wh"]["low"], result["energy_wh"]["value"])
        self.assertLessEqual(result["energy_wh"]["value"], result["energy_wh"]["high"])
        self.assertEqual({"value": None, "low": None, "high": None}, result["carbon_g"])
        self.assertTrue(result["notes"])

    def test_carbon_with_a_cited_intensity(self):
        methodology = build_methodology(
            {"carbon_intensity_g_per_kwh": {"value": 41.224, "low": 40.337, "high": 78.553, "source": "Ember", "year": 2025}}
        )
        result = compute_footprint(Components(wire_bytes=0, real_ms=3_600_000), methodology)
        self.assertAlmostEqual(25.0 / 1000 * 41.224, result["carbon_g"]["value"], places=3)
        self.assertLess(result["carbon_g"]["low"], result["carbon_g"]["high"])

    def test_mock_rule(self):
        no_energy = compute_footprint(Components(wire_bytes=0, real_ms=0, mocked_calls=10), self.methodology)
        self.assertEqual(0.0, no_energy["energy_wh"]["value"])
        configured = build_methodology({"mock_wh_per_call": 0.002})
        some = compute_footprint(Components(wire_bytes=0, real_ms=0, mocked_calls=10), configured)
        self.assertEqual(0.02, some["energy_wh"]["value"])

    def test_season1_convention_difference_is_about_seven_percent(self):
        decimal = compute_footprint(Components(wire_bytes=GIB, real_ms=0), self.methodology)["breakdown"]["network_wh"]["value"]
        season1 = season1_network_wh(GIB, 0.059)
        self.assertAlmostEqual(0.069, (decimal - season1) / decimal, places=2)

    def test_invalid_coefficients_are_refused(self):
        with self.assertRaises(InputError):
            build_methodology({"carbon_intensity_g_per_kwh": {"value": 50}})
        with self.assertRaises(InputError):
            build_methodology({"network_kwh_per_gb": {"value": 0.1, "low": 0.2, "high": 0.3, "source": "x"}})
        with self.assertRaises(InputError):
            build_methodology({"mock_wh_per_call": -1})
        custom = build_methodology({"server_power_w": {"value": 40, "source": "measured"}})
        self.assertEqual((40.0, 40.0, 40.0), tuple(custom["server_power_w"][k] for k in ("value", "low", "high")))

    def test_methodology_statement(self):
        self.assertEqual("completed journey", self.methodology["functional_unit"])
        self.assertIn("draft, not endorsed", self.methodology["statement"])
        self.assertIn("ISO/IEC 21031", self.methodology["embodied"])
        self.assertIn("decimal GB", self.methodology["network_kwh_per_gb"]["unit"])


if __name__ == "__main__":
    unittest.main()
