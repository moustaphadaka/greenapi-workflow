from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from greenapi.observers.traces import TraceImporter, normalise_sql, trace_files
from greenapi.safety import KeyedHasher, PathTemplater

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def span(span_id, parent=None, *, kind=2, start=0, end=10, attributes=(), trace="0" * 31 + "9"):
    raw = {
        "traceId": trace, "spanId": span_id, "name": f"span {span_id}", "kind": kind,
        "startTimeUnixNano": str(start), "endTimeUnixNano": str(end),
        "attributes": [{"key": k, "value": v} for k, v in attributes],
    }
    if parent:
        raw["parentSpanId"] = parent
    return raw


def traces_data(*spans, service="demo"):
    return {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
        "scopeSpans": [{"scope": {"name": "t"}, "spans": list(spans)}],
    }]}


class TraceImportTests(unittest.TestCase):
    def test_stable_attribute_names(self) -> None:
        traces = TraceImporter().load([FIXTURES / "otlp-stable.json"])
        self.assertEqual(len(traces.roots), 1)
        root = traces.roots[0]
        self.assertEqual((root.category, root.method, root.status_code), ("http_server", "GET", 200))
        categories = sorted(child.category for child in root.children)
        self.assertEqual(categories, ["db", "http_client"])
        client = [c for c in root.children if c.category == "http_client"][0]
        self.assertEqual((client.request_body_bytes, client.response_body_bytes), (0, 32))
        db = traces.database_spans()[0]
        self.assertEqual((db.db_system, db.query_identity), ("h2", "SELECT id, name FROM widgets"))
        self.assertAlmostEqual(root.duration_ms, 1.0)
        self.assertAlmostEqual(root.exclusive_ms(), 1.0 - 0.4)
        self.assertIn("http.request.method", traces.attribute_names["http"])
        self.assertIn("db.query.text", traces.attribute_names["db"])

    def test_legacy_attribute_names(self) -> None:
        traces = TraceImporter().load([FIXTURES / "otlp-legacy.json"])
        root = traces.roots[0]
        self.assertEqual((root.method, root.status_code), ("GET", 200))
        self.assertEqual(traces.database_spans()[0].query_identity, "SELECT id, name FROM widgets")

    def test_orphan_root_is_kept_for_runner_attachment(self) -> None:
        traces = TraceImporter().load([FIXTURES / "otlp-orphan-root.json"])
        [orphan] = traces.orphan_roots
        self.assertEqual(orphan.parent_span_id, "0000000000000020")
        self.assertEqual(orphan.category, "client")

    def test_json_lines_are_unordered_and_sizes_unknown_when_missing(self) -> None:
        hasher = KeyedHasher(b"k" * 32)
        server = span("00000000000000a1", "00000000000000f0", start=0, end=100, attributes=[
            ("http.request.method", {"stringValue": "POST"}),
            ("http.route", {"stringValue": "/devis"}),
            ("http.request.header.x-greenapi-step", {"arrayValue": {"values": [{"stringValue": "createQuote"}]}}),
        ])
        client = span("00000000000000a2", "00000000000000a1", kind=3, start=10, end=40, attributes=[
            ("http.request.method", {"stringValue": "GET"}),
            ("url.full", {"stringValue": "http://127.0.0.1:18081/tarifs/P-001?client=C-9"}),
            ("http.response.header.content-encoding", {"arrayValue": {"values": [{"stringValue": "gzip"}]}}),
            ("http.response.header.etag", {"arrayValue": {"values": [{"stringValue": '"v7"'}]}}),
        ])
        overlap = span("00000000000000a3", "00000000000000a1", kind=3, start=30, end=60, attributes=[
            ("http.method", {"stringValue": "GET"}),
            ("http.url", {"stringValue": "http://127.0.0.1:18081/tarifs/P-002"}),
        ])
        db = span("00000000000000a4", "00000000000000a1", kind=3, start=70, end=80, attributes=[
            ("db.system", {"stringValue": "h2"}),
            ("db.statement", {"stringValue": "select * from ligne where devis_id = 42 and code in ('A', 'B') -- x"}),
        ])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "traces.jsonl"
            path.write_text("\n".join(json.dumps(traces_data(item)) for item in (db, client, server, overlap)) + "\n")
            importer = TraceImporter(hasher=hasher, templaters={"127.0.0.1:18081": PathTemplater(("/tarifs/{productId}",))})
            traces = importer.load(trace_files(folder))
        [root] = traces.roots
        self.assertEqual(root.step, "createQuote")
        self.assertEqual(root.service, "demo")
        self.assertEqual([child.span_id for child in root.walk()][1:], ["00000000000000a2", "00000000000000a3", "00000000000000a4"])
        first = traces.spans["00000000000000a2"]
        self.assertEqual(first.url_template, "http://127.0.0.1:18081/tarifs/{productId}")
        self.assertEqual(first.peer, "127.0.0.1:18081")
        self.assertIsNone(first.response_body_bytes)
        self.assertEqual(first.content_encoding, "gzip")
        self.assertEqual(first.etag, hasher.hash('"v7"'))
        self.assertEqual(traces.spans["00000000000000a4"].query_identity,
                         "select * from ligne where devis_id = ? and code in (?)")
        # Children cover 10..60 and 70..80 of 0..100: exclusive time 40 ns.
        self.assertAlmostEqual(root.exclusive_ms(), 40 / 1e6)
        dumped = json.dumps(traces.to_json())
        for value in ("P-001", "C-9", '"v7"', "42", "'A'"):
            self.assertNotIn(value, dumped)

    def test_missing_files_are_reported(self) -> None:
        traces = TraceImporter().load([Path("does-not-exist.jsonl")])
        self.assertEqual(traces.spans, {})
        self.assertIn("not found", traces.problems[0])

    def test_normalise_sql(self) -> None:
        self.assertEqual(normalise_sql("SELECT a FROM t1 WHERE x = 'it''s' AND y > -3.5 /* c */"),
                         "SELECT a FROM t1 WHERE x = ? AND y > ?")


if __name__ == "__main__":
    unittest.main()
