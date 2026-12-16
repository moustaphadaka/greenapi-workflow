from __future__ import annotations

import json
import unittest
from pathlib import Path
from urllib.request import urlopen

from tests.greenapi.fake_server import FakeHttpServer

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class OfflineFixtureTests(unittest.TestCase):
    def test_otlp_fixtures_cover_stable_legacy_and_orphan_spans(self) -> None:
        stable = json.loads((FIXTURES / "otlp-stable.json").read_text())
        legacy = json.loads((FIXTURES / "otlp-legacy.json").read_text())
        orphan = json.loads((FIXTURES / "otlp-orphan-root.json").read_text())
        stable_spans = stable["resourceSpans"][0]["scopeSpans"][0]["spans"]
        legacy_spans = legacy["resourceSpans"][0]["scopeSpans"][0]["spans"]
        orphan_span = orphan["resourceSpans"][0]["scopeSpans"][0]["spans"][0]

        self.assertIn(
            "http.request.method",
            {attribute["key"] for attribute in stable_spans[0]["attributes"]},
        )
        self.assertIn(
            "http.method",
            {attribute["key"] for attribute in legacy_spans[0]["attributes"]},
        )
        self.assertEqual(orphan_span["parentSpanId"], "0000000000000020")

    def test_fake_upstream_runs_in_process_and_offline(self) -> None:
        body = b'{"ready":true}'
        with FakeHttpServer(
            {"/health": (200, {"Content-Type": "application/json"}, body)}
        ) as server:
            with urlopen(f"{server.base_url}/health", timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), body)


if __name__ == "__main__":
    unittest.main()
